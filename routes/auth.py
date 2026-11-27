"""Authentication endpoints with hashing, rate limiting and session rotation."""
from __future__ import annotations

import re
import threading
import time
from datetime import timedelta

from flask import Blueprint, current_app, session
from flask_login import current_user, login_user, logout_user
from werkzeug.security import generate_password_hash

from extensions import db
from models import User, utcnow
from routes.helpers import api_login_required, audit, fail, ok

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DUMMY_HASH = generate_password_hash("fraudshield-dummy-password", method="scrypt")

_attempts_lock = threading.Lock()
_attempts: dict[str, list[float]] = {}


def _client_key(email: str) -> str:
    from flask import request

    return f"{request.remote_addr}|{email.lower()}"


def _too_many_attempts(key: str) -> bool:
    window = current_app.config["RATELIMIT_LOGIN_WINDOW_SECONDS"]
    limit = current_app.config["RATELIMIT_LOGIN_ATTEMPTS"]
    now = time.time()
    with _attempts_lock:
        stamps = [stamp for stamp in _attempts.get(key, []) if now - stamp < window]
        _attempts[key] = stamps
        return len(stamps) >= limit


def _record_failure(key: str) -> None:
    with _attempts_lock:
        _attempts.setdefault(key, []).append(time.time())


def _clear_failures(key: str) -> None:
    with _attempts_lock:
        _attempts.pop(key, None)


def validate_password(password: str) -> str | None:
    if len(password) < 10:
        return "Use at least 10 characters."
    if not re.search(r"[A-Z]", password):
        return "Add at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return "Add at least one lowercase letter."
    if not re.search(r"\d", password):
        return "Add at least one number."
    if not re.search(r"[^A-Za-z0-9]", password):
        return "Add at least one symbol."
    return None


@auth_bp.post("/login")
def login():
    from flask import request

    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    if not email or not password:
        return fail("Email and password are required.", 422, "validation_error",
                    {"email": "Required." if not email else "", "password": "Required." if not password else ""})

    key = _client_key(email)
    if _too_many_attempts(key):
        return fail("Too many failed attempts. Try again in 15 minutes.", 429, "rate_limited")

    user = User.query.filter_by(email=email).first()
    if user and user.locked_until and user.locked_until > utcnow():
        return fail("Account temporarily locked. Try again later.", 423, "locked")

    password_ok = user.check_password(password) if user else generate_password_hash(password) != DUMMY_HASH
    # The dummy branch always evaluates false; the constant-time hash keeps timing consistent.
    if not user:
        from werkzeug.security import check_password_hash

        check_password_hash(DUMMY_HASH, password)
        password_ok = False

    if not user or not password_ok:
        _record_failure(key)
        if user:
            user.failed_login_count = (user.failed_login_count or 0) + 1
            if user.failed_login_count >= current_app.config["RATELIMIT_LOGIN_ATTEMPTS"]:
                user.locked_until = utcnow() + timedelta(
                    seconds=current_app.config["RATELIMIT_LOGIN_WINDOW_SECONDS"]
                )
            db.session.commit()
        return fail("Invalid email or password.", 401, "invalid_credentials")

    if not user.is_active:
        return fail("This account is disabled.", 403, "account_disabled")

    login_user(user, remember=False, fresh=True)
    session.permanent = True
    # Rotate the CSRF token on privilege change (session fixation defence).
    import secrets

    session["_csrf_token"] = secrets.token_urlsafe(32)
    user.last_login_at = utcnow()
    user.failed_login_count = 0
    user.locked_until = None
    audit("auth.login", "user", user.id, {"email": user.email}, user_id=user.id, commit=False)
    db.session.commit()
    _clear_failures(key)
    return ok({"user": user.to_dict(), "csrf_token": session["_csrf_token"]})


@auth_bp.post("/register")
def register():
    from flask import request

    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "").strip()
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    confirm = str(payload.get("confirm_password") or "")

    fields: dict[str, str] = {}
    if len(name) < 2 or len(name) > 80:
        fields["name"] = "Use 2-80 characters."
    if not EMAIL_RE.match(email) or len(email) > 255:
        fields["email"] = "Enter a valid email address."
    password_error = validate_password(password)
    if password_error:
        fields["password"] = password_error
    if password != confirm:
        fields["confirm_password"] = "Passwords do not match."
    if fields:
        return fail("Please correct the highlighted fields.", 422, "validation_error", fields)

    if User.query.filter_by(email=email).first():
        return fail("An account with this email already exists.", 409, "email_exists",
                    {"email": "Already registered."})

    user = User(name=name, email=email, role="analyst")
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    audit("auth.register", "user", user.id, {"email": email}, user_id=user.id, commit=False)
    db.session.commit()
    login_user(user, remember=False, fresh=True)
    session.permanent = True
    import secrets

    session["_csrf_token"] = secrets.token_urlsafe(32)
    return ok({"user": user.to_dict(), "csrf_token": session["_csrf_token"]}, status=201)


@auth_bp.post("/logout")
@api_login_required
def logout():
    audit("auth.logout", "user", current_user.id, {}, commit=False)
    db.session.commit()
    logout_user()
    session.clear()
    return ok({"message": "Signed out."})


@auth_bp.get("/me")
@api_login_required
def me():
    return ok({"user": current_user.to_dict(), "csrf_token": session.get("_csrf_token")})


@auth_bp.post("/change-password")
@api_login_required
def change_password():
    from flask import request

    payload = request.get_json(silent=True) or {}
    current = str(payload.get("current_password") or "")
    new_password = str(payload.get("new_password") or "")
    confirm = str(payload.get("confirm_password") or "")
    if not current_user.check_password(current):
        return fail("Current password is incorrect.", 422, "validation_error",
                    {"current_password": "Incorrect password."})
    error = validate_password(new_password)
    if error:
        return fail("Choose a stronger password.", 422, "validation_error", {"new_password": error})
    if new_password != confirm:
        return fail("Passwords do not match.", 422, "validation_error",
                    {"confirm_password": "Passwords do not match."})
    if current_user.check_password(new_password):
        return fail("New password must differ from the current password.", 422, "validation_error",
                    {"new_password": "Choose a different password."})
    current_user.set_password(new_password)
    audit("auth.password_changed", "user", current_user.id, {}, commit=False)
    db.session.commit()
    return ok({"message": "Password updated."})

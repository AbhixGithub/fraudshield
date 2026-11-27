"""Shared API helpers, authentication decorators and CSRF protection."""
from __future__ import annotations

import hmac
import secrets
from functools import wraps

from flask import jsonify, request, session
from flask_login import current_user

from extensions import db
from models import AuditLog


def ok(data=None, status: int = 200, **meta):
    payload = {"ok": True, "data": data}
    if meta:
        payload["meta"] = meta
    return jsonify(payload), status


def fail(message: str, status: int = 400, code: str = "bad_request", fields: dict | None = None):
    payload = {"ok": False, "error": {"code": code, "message": message}}
    if fields:
        payload["error"]["fields"] = fields
    return jsonify(payload), status


def api_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return fail("Authentication required.", 401, "unauthenticated")
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    @api_login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "admin":
            return fail("Administrator access required.", 403, "forbidden")
        return view(*args, **kwargs)

    return wrapped


def csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf() -> bool:
    expected = session.get("_csrf_token")
    supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
    if not expected or not supplied:
        return False
    return hmac.compare_digest(str(expected), str(supplied))


def audit(action: str, entity_type: str | None = None, entity_id: int | None = None,
          details: dict | None = None, user_id: int | None = None, commit: bool = True) -> None:
    db.session.add(
        AuditLog(
            user_id=user_id if user_id is not None else (current_user.id if current_user.is_authenticated else None),
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details or {},
            ip_address=request.remote_addr if request else None,
        )
    )
    if commit:
        db.session.commit()

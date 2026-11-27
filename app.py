"""FraudShield application factory and CLI commands."""
from __future__ import annotations

import logging
import secrets
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask_login import current_user

from config import BASE_DIR, get_config
from extensions import db, login_manager
from models import User, utcnow
from routes.api import api_bp
from routes.auth import auth_bp
from routes.helpers import csrf_token, fail, validate_csrf
from routes.pages import pages_bp
from services.currency import compact_inr, format_inr
from services.ml_service import MLService, ModelNotReady


def create_app(config_name: str | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(get_config(config_name)())
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    db.init_app(app)
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return fail("Authentication required.", 401, "unauthenticated")
        from flask import redirect, url_for

        return redirect(url_for("pages.login", next=request.path))

    app.extensions["ml_service"] = MLService.instance(
        app.config["MODEL_PATH"], app.config["METADATA_PATH"]
    )

    app.register_blueprint(auth_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(pages_bp)

    # ------------------------------------------------------------------ #
    # Security
    # ------------------------------------------------------------------ #
    @app.before_request
    def enforce_csrf():
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if request.endpoint == "static":
                return None
            if not validate_csrf():
                return fail(
                    "Your session token is missing or expired. Refresh the page and try again.",
                    403,
                    "csrf_failed",
                )
        return None

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        if request.path.startswith("/api/") or request.endpoint in {"pages.login", "pages.register"}:
            response.headers.setdefault("Cache-Control", "no-store")
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    # ------------------------------------------------------------------ #
    # Template helpers
    # ------------------------------------------------------------------ #
    @app.context_processor
    def inject_globals():
        return {
            "app_name": app.config["APP_NAME"],
            "csrf_token": csrf_token,
            "current_year": datetime.now().year,
            "demo_admin_email": app.config["DEMO_ADMIN_EMAIL"],
            "demo_admin_password": app.config["DEMO_ADMIN_PASSWORD"],
            "demo_analyst_email": app.config["DEMO_ANALYST_EMAIL"],
            "demo_analyst_password": app.config["DEMO_ANALYST_PASSWORD"],
        }

    @app.template_filter("money")
    def money_filter(value):
        return format_inr(value)

    @app.template_filter("compact_money")
    def compact_money(value):
        return compact_inr(value)

    @app.template_filter("pct")
    def pct_filter(value, digits: int = 1):
        try:
            return f"{float(value):.{digits}f}%"
        except (TypeError, ValueError):
            return "—"

    @app.template_filter("dt")
    def datetime_filter(value, fmt: str = "%b %d, %Y %H:%M"):
        if not value:
            return "—"
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
            except ValueError:
                return value
        return value.strftime(fmt)

    # ------------------------------------------------------------------ #
    # Errors
    # ------------------------------------------------------------------ #
    def wants_json() -> bool:
        return request.path.startswith("/api/") or request.is_json

    @app.errorhandler(400)
    def bad_request(error):
        if wants_json():
            return fail("Bad request.", 400, "bad_request")
        return render_template("404.html", code=400, message="Bad request"), 400

    @app.errorhandler(403)
    def forbidden(error):
        if wants_json():
            return fail("Access denied.", 403, "forbidden")
        return render_template("404.html", code=403, message="Access denied"), 403

    @app.errorhandler(404)
    def not_found(error):
        if wants_json():
            return fail("Resource not found.", 404, "not_found")
        return render_template("404.html", code=404, message="Page not found"), 404

    @app.errorhandler(413)
    def too_large(error):
        return fail("Request body is too large.", 413, "payload_too_large")

    @app.errorhandler(500)
    def server_error(error):
        db.session.rollback()
        app.logger.exception("Unhandled server error")
        if wants_json():
            return fail("An unexpected server error occurred.", 500, "server_error")
        return render_template("404.html", code=500, message="Something went wrong"), 500

    # ------------------------------------------------------------------ #
    # CLI
    # ------------------------------------------------------------------ #
    @app.cli.command("init-db")
    def init_db_command():
        """Create database tables."""
        db.create_all()
        print(f"Database ready at {app.config['SQLALCHEMY_DATABASE_URI']}")

    @app.cli.command("seed-demo")
    def seed_demo_command():
        """Create demo users, PaySim transactions, alerts and model records."""
        import click

        from services.demo import seed_demo

        reset = click.confirm("Reset existing transactions and evaluations?", default=False)
        try:
            result = seed_demo(reset=reset)
        except ModelNotReady as exc:
            print(f"Cannot seed: {exc}")
            return
        if result.get("skipped"):
            print(f"Skipped: {result['reason']}")
            return
        print("Demo data seeded:")
        for key, value in result.items():
            print(f"  {key}: {value}")

    @app.cli.command("create-admin")
    def create_admin_command():
        """Create an administrator account interactively."""
        import click

        name = click.prompt("Full name")
        email = click.prompt("Email").strip().lower()
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        from routes.auth import validate_password

        error = validate_password(password)
        if error:
            print(f"Password rejected: {error}")
            return
        if User.query.filter_by(email=email).first():
            print("A user with that email already exists.")
            return
        user = User(name=name, email=email, role="admin")
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        print(f"Admin {email} created.")

    @app.cli.command("sync-model-records")
    def sync_model_records_command():
        """Import model evaluation records from the training metadata."""
        from services.demo import _import_model_evaluations

        ml: MLService = app.extensions["ml_service"]
        try:
            ml.load(force=True)
        except ModelNotReady as exc:
            print(f"Cannot sync: {exc}")
            return
        admin = User.query.filter_by(role="admin").first()
        if not admin:
            print("Create an admin first.")
            return
        count = _import_model_evaluations(ml, admin)
        print(f"Imported {count} evaluation records.")

    with app.app_context():
        db.create_all()

    return app


app = create_app()

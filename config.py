"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    """Base configuration shared by development and tests."""

    APP_NAME = "FraudShield"
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'instance' / 'fraudshield.db').as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool(os.environ.get("SESSION_COOKIE_SECURE"), False)
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8  # 8 hours

    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB request cap
    JSON_SORT_KEYS = False

    ARTIFACT_DIR = BASE_DIR / "ml" / "artifacts"
    MODEL_PATH = ARTIFACT_DIR / "model.joblib"
    METADATA_PATH = ARTIFACT_DIR / "metadata.json"
    PLOTS_DIR = BASE_DIR / "static" / "plots"
    DATA_DIR = BASE_DIR / "data"

    # Demo credentials are only created by `flask seed-demo`, never automatically online.
    DEMO_ADMIN_EMAIL = os.environ.get("DEMO_ADMIN_EMAIL", "admin@fraudshield.io")
    DEMO_ADMIN_PASSWORD = os.environ.get("DEMO_ADMIN_PASSWORD", "Admin@12345")
    DEMO_ANALYST_EMAIL = os.environ.get("DEMO_ANALYST_EMAIL", "analyst@fraudshield.io")
    DEMO_ANALYST_PASSWORD = os.environ.get("DEMO_ANALYST_PASSWORD", "Analyst@12345")

    RATELIMIT_LOGIN_ATTEMPTS = int(os.environ.get("RATELIMIT_LOGIN_ATTEMPTS", "5"))
    RATELIMIT_LOGIN_WINDOW_SECONDS = int(os.environ.get("RATELIMIT_LOGIN_WINDOW_SECONDS", "900"))


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False

    def __init__(self) -> None:
        secret = os.environ.get("SECRET_KEY")
        if not secret or secret == "dev-only-change-me":
            raise RuntimeError(
                "SECRET_KEY must be set to a strong random value in production. "
                "Copy .env.example to .env and configure it."
            )


class TestingConfig(Config):
    TESTING = True
    DEBUG = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SESSION_COOKIE_SECURE = False


CONFIGS = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}


def get_config(name: str | None = None):
    env = (name or os.environ.get("FLASK_ENV") or "development").lower()
    return CONFIGS.get(env, DevelopmentConfig)

"""Shared pytest fixtures for the FraudShield test suite."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from extensions import db
from models import User


@pytest.fixture()
def app():
    from app import create_app

    application = create_app("testing")
    with application.app_context():
        db.drop_all()
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def get_csrf(client) -> str:
    """Load a page so the session gets a CSRF token, then return it."""
    client.get("/login")
    with client.session_transaction() as session:
        return session["_csrf_token"]


def make_user(app, *, role: str = "analyst", password: str = "StrongPass!123") -> dict:
    suffix = uuid.uuid4().hex[:8]
    email = f"{role}-{suffix}@example.test"
    with app.app_context():
        user = User(name=f"Test {role.title()}", email=email, role=role)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        return {"id": user.id, "email": email, "password": password}


def login(client, email: str, password: str) -> str:
    token = get_csrf(client)
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"]["csrf_token"]


@pytest.fixture()
def analyst(app):
    return make_user(app, role="analyst")


@pytest.fixture()
def admin(app):
    return make_user(app, role="admin")


@pytest.fixture()
def auth_client(client, analyst):
    token = login(client, analyst["email"], analyst["password"])
    return client, token


def transaction_payload(**overrides) -> dict:
    """A deliberately inconsistent payment that the model scores as fraud."""
    now = datetime.now(timezone.utc)
    occurred = now.replace(hour=2, minute=15, second=0, microsecond=0)
    if occurred > now:
        occurred -= timedelta(days=1)
    payload = {
        "txn_ref": "TEST-" + uuid.uuid4().hex[:10].upper(),
        "type": "TRANSFER",
        "amount": 85000,
        "sender_name": "Ravi Kumar",
        "sender_account": "ACC-SENDER-1001",
        "receiver_name": "Orion Holdings",
        "receiver_account": "ACC-RECEIVER-9001",
        "sender_balance_before": 85000,
        "sender_balance_after": 0,
        "receiver_balance_before": 0,
        "receiver_balance_after": 12000,
        "device": "unrecognised-device",
        "location": "Mumbai",
        "occurred_at": occurred.isoformat(),
    }
    payload.update(overrides)
    return payload


def create_fraud(client, token, **overrides) -> dict:
    response = client.post(
        "/api/transactions",
        json=transaction_payload(**overrides),
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]

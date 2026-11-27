"""Authentication, CSRF and password lifecycle tests."""
from __future__ import annotations

from conftest import get_csrf, login, make_user


def test_login_page_renders_and_issues_csrf(client):
    response = client.get("/login")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'name="csrf-token"' in html
    assert "Welcome back" in html


def test_state_changing_request_without_csrf_is_rejected(client):
    response = client.post(
        "/api/auth/login",
        json={"email": "someone@example.test", "password": "StrongPass!123"},
    )
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "csrf_failed"


def test_register_validates_fields(client):
    token = get_csrf(client)
    response = client.post(
        "/api/auth/register",
        json={
            "name": "A",
            "email": "not-an-email",
            "password": "weak",
            "confirm_password": "different",
        },
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 422
    fields = response.get_json()["error"]["fields"]
    assert "name" in fields
    assert "email" in fields
    assert "password" in fields
    assert "confirm_password" in fields


def test_register_creates_analyst_and_authenticates(client):
    token = get_csrf(client)
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Priya Sharma",
            "email": "priya@example.test",
            "password": "StrongPass!123",
            "confirm_password": "StrongPass!123",
        },
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201
    data = response.get_json()["data"]
    assert data["user"]["email"] == "priya@example.test"
    assert data["user"]["role"] == "analyst"
    assert data["csrf_token"]

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.get_json()["data"]["user"]["name"] == "Priya Sharma"


def test_duplicate_email_is_rejected(client, app):
    existing = make_user(app)
    token = get_csrf(client)
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Another Name",
            "email": existing["email"],
            "password": "StrongPass!123",
            "confirm_password": "StrongPass!123",
        },
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "email_exists"


def test_login_rejects_bad_password_then_succeeds(client, analyst):
    token = get_csrf(client)
    bad = client.post(
        "/api/auth/login",
        json={"email": analyst["email"], "password": "WrongPass!123"},
        headers={"X-CSRF-Token": token},
    )
    assert bad.status_code == 401
    assert bad.get_json()["error"]["code"] == "invalid_credentials"

    good = client.post(
        "/api/auth/login",
        json={"email": analyst["email"], "password": analyst["password"]},
        headers={"X-CSRF-Token": token},
    )
    assert good.status_code == 200
    assert good.get_json()["data"]["user"]["email"] == analyst["email"]


def test_change_password_and_sign_in_with_new_password(client, analyst):
    token = login(client, analyst["email"], analyst["password"])
    wrong = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "NotThePassword!1",
            "new_password": "NewStrong!456",
            "confirm_password": "NewStrong!456",
        },
        headers={"X-CSRF-Token": token},
    )
    assert wrong.status_code == 422
    assert "current_password" in wrong.get_json()["error"]["fields"]

    changed = client.post(
        "/api/auth/change-password",
        json={
            "current_password": analyst["password"],
            "new_password": "NewStrong!456",
            "confirm_password": "NewStrong!456",
        },
        headers={"X-CSRF-Token": token},
    )
    assert changed.status_code == 200

    logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": token})
    assert logout.status_code == 200
    assert client.get("/api/auth/me").status_code == 401

    token = get_csrf(client)
    old_login = client.post(
        "/api/auth/login",
        json={"email": analyst["email"], "password": analyst["password"]},
        headers={"X-CSRF-Token": token},
    )
    assert old_login.status_code == 401

    new_login = client.post(
        "/api/auth/login",
        json={"email": analyst["email"], "password": "NewStrong!456"},
        headers={"X-CSRF-Token": token},
    )
    assert new_login.status_code == 200


def test_logout_clears_session(client, analyst):
    token = login(client, analyst["email"], analyst["password"])
    response = client.post("/api/auth/logout", headers={"X-CSRF-Token": token})
    assert response.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_protected_api_requires_login(client):
    response = client.get("/api/transactions")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "unauthenticated"

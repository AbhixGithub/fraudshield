"""Profile and preference update tests."""
from __future__ import annotations

from conftest import login


def test_partial_profile_updates_do_not_clobber_each_other(client, analyst):
    token = login(client, analyst["email"], analyst["password"])

    name_update = client.patch(
        "/api/me",
        json={"name": "Updated Analyst"},
        headers={"X-CSRF-Token": token},
    )
    assert name_update.status_code == 200
    user = name_update.get_json()["data"]["user"]
    assert user["name"] == "Updated Analyst"
    assert user["preferences"]["alert_threshold"] == 0.5

    prefs_update = client.patch(
        "/api/me",
        json={"preferences": {"alert_threshold": 0.72, "email_alerts": False}},
        headers={"X-CSRF-Token": token},
    )
    assert prefs_update.status_code == 200
    user = prefs_update.get_json()["data"]["user"]
    assert user["name"] == "Updated Analyst"
    assert user["preferences"]["alert_threshold"] == 0.72
    assert user["preferences"]["email_alerts"] is False


def test_profile_validation(client, analyst):
    token = login(client, analyst["email"], analyst["password"])
    bad_name = client.patch(
        "/api/me",
        json={"name": "A"},
        headers={"X-CSRF-Token": token},
    )
    assert bad_name.status_code == 422
    assert "name" in bad_name.get_json()["error"]["fields"]

    bad_threshold = client.patch(
        "/api/me",
        json={"preferences": {"alert_threshold": 1.5}},
        headers={"X-CSRF-Token": token},
    )
    assert bad_threshold.status_code == 422
    assert "alert_threshold" in bad_threshold.get_json()["error"]["fields"]


def test_timezone_is_persisted(client, analyst):
    token = login(client, analyst["email"], analyst["password"])
    response = client.patch(
        "/api/me",
        json={"preferences": {"timezone": "Asia/Kolkata"}},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["user"]["preferences"]["timezone"] == "Asia/Kolkata"

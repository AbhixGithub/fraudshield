"""Alert queue lifecycle and filtering tests."""
from __future__ import annotations

from conftest import create_fraud, login


def _auth(client, analyst):
    return login(client, analyst["email"], analyst["password"])


def test_alert_acknowledge_then_resolve(client, analyst):
    token = _auth(client, analyst)
    data = create_fraud(client, token, txn_ref="TEST-ALERT-001")
    alert_id = data["transaction"]["alert"]["id"]

    listed = client.get("/api/alerts?status=open")
    assert listed.status_code == 200
    assert any(item["id"] == alert_id for item in listed.get_json()["data"])

    ack = client.post(f"/api/alerts/{alert_id}/acknowledge", headers={"X-CSRF-Token": token})
    assert ack.status_code == 200
    assert ack.get_json()["data"]["alert"]["status"] == "acknowledged"
    assert ack.get_json()["data"]["alert"]["acknowledged_at"]

    resolve = client.post(f"/api/alerts/{alert_id}/resolve", headers={"X-CSRF-Token": token})
    assert resolve.status_code == 200
    assert resolve.get_json()["data"]["alert"]["status"] == "resolved"
    assert resolve.get_json()["data"]["alert"]["resolved_at"]

    again = client.post(f"/api/alerts/{alert_id}/resolve", headers={"X-CSRF-Token": token})
    assert again.status_code == 409
    assert again.get_json()["error"]["code"] == "already_resolved"


def test_alert_filters(client, analyst):
    token = _auth(client, analyst)
    data = create_fraud(client, token, txn_ref="TEST-ALERT-002")
    alert_id = data["transaction"]["alert"]["id"]
    severity = data["transaction"]["alert"]["severity"]

    by_severity = client.get(f"/api/alerts?severity={severity}")
    assert by_severity.status_code == 200
    assert any(item["id"] == alert_id for item in by_severity.get_json()["data"])

    client.post(f"/api/alerts/{alert_id}/acknowledge", headers={"X-CSRF-Token": token})
    acknowledged = client.get("/api/alerts?status=acknowledged")
    assert any(item["id"] == alert_id for item in acknowledged.get_json()["data"])

    open_only = client.get("/api/alerts?status=open")
    assert all(item["id"] != alert_id for item in open_only.get_json()["data"])


def test_missing_alert_returns_404(client, analyst):
    token = _auth(client, analyst)
    response = client.post("/api/alerts/999999/acknowledge", headers={"X-CSRF-Token": token})
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "not_found"


def test_alert_list_requires_login(client):
    response = client.get("/api/alerts")
    assert response.status_code == 401

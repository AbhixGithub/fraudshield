"""Transaction scoring, validation, filtering, export and review tests."""
from __future__ import annotations

from conftest import create_fraud, login, transaction_payload

from extensions import db
from models import AuditLog, FraudAlert, Transaction


def _auth(client, analyst):
    return login(client, analyst["email"], analyst["password"])


def test_score_fraud_transaction_persists_prediction_and_alert(client, analyst):
    token = _auth(client, analyst)
    response = client.post(
        "/api/transactions",
        json=transaction_payload(txn_ref="TEST-SCORE-001"),
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201
    payload = response.get_json()["data"]
    tx = payload["transaction"]
    assert tx["prediction"]["label"] == "fraud"
    assert tx["prediction"]["fraud_probability"] >= tx["prediction"]["threshold"]
    assert tx["prediction"]["reasons"]
    assert tx["alert"]["severity"] in {"critical", "high", "medium"}
    assert tx["sender_account"].startswith("•")
    assert tx["sender_account"].endswith("1001")
    assert "confirmed fraud" in payload["disclaimer"]


def test_genuine_transaction_has_no_alert_or_reasons(client, analyst):
    token = _auth(client, analyst)
    response = client.post(
        "/api/transactions",
        json=transaction_payload(
            txn_ref="TEST-GENUINE-001",
            type="PAYMENT",
            amount=1500,
            sender_account="ACC-SENDER-2001",
            receiver_account="ACC-RECEIVER-8001",
            sender_balance_before=50000,
            sender_balance_after=48500,
            receiver_balance_before=10000,
            receiver_balance_after=11500,
            receiver_is_merchant=True,
            device="known-device",
            occurred_at="2026-11-25T11:30:00+00:00",
        ),
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201
    tx = response.get_json()["data"]["transaction"]
    assert tx["prediction"]["label"] == "genuine"
    assert tx["prediction"]["reasons"] == []
    assert tx["alert"] is None


def test_fraud_explanation_and_primary_signal_are_consistent(client, analyst):
    token = _auth(client, analyst)
    data = create_fraud(client, token, txn_ref="TEST-EXPLAIN-001")
    prediction = data["transaction"]["prediction"]
    reconcile = [item for item in prediction["reasons"] if item["feature"] == "orig_balance_error"]
    assert reconcile
    assert "reconcile exactly" in reconcile[0]["explanation"]
    assert "gap ₹0.00" not in reconcile[0]["explanation"]
    assert "Primary signal: Sender account emptied" in data["transaction"]["alert"]["message"]


def test_duplicate_transaction_reference_is_rejected(client, analyst):
    token = _auth(client, analyst)
    payload = transaction_payload(txn_ref="TEST-DUPLICATE-001")
    first = client.post("/api/transactions", json=payload, headers={"X-CSRF-Token": token})
    assert first.status_code == 201
    second = client.post("/api/transactions", json=payload, headers={"X-CSRF-Token": token})
    assert second.status_code == 409
    assert "already exists" in second.get_json()["error"]["message"]


def test_transaction_validation_reports_every_bad_field(client, analyst):
    token = _auth(client, analyst)
    payload = transaction_payload(
        txn_ref="bad ref!",
        type="WIRE",
        amount=-10,
        sender_name="",
        sender_account="ACC-SAME",
        receiver_account="ACC-SAME",
        occurred_at="not-a-date",
    )
    response = client.post("/api/transactions", json=payload, headers={"X-CSRF-Token": token})
    assert response.status_code == 422
    fields = response.get_json()["error"]["fields"]
    for field in ("txn_ref", "type", "amount", "sender_name", "receiver_account", "occurred_at"):
        assert field in fields


def test_future_transaction_time_is_rejected(client, analyst):
    token = _auth(client, analyst)
    response = client.post(
        "/api/transactions",
        json=transaction_payload(occurred_at="2999-01-01T00:00:00+00:00"),
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 422
    assert "occurred_at" in response.get_json()["error"]["fields"]


def test_transaction_filters_and_masking(client, analyst):
    token = _auth(client, analyst)
    create_fraud(
        client,
        token,
        txn_ref="TEST-FILTER-AAA",
        amount=120_000,
        sender_balance_before=120_000,
        sender_balance_after=0,
        receiver_balance_after=120_000,
    )
    create_fraud(client, token, txn_ref="TEST-FILTER-BBB", amount=95_000)

    by_ref = client.get("/api/transactions?q=TEST-FILTER-AAA")
    assert by_ref.status_code == 200
    rows = by_ref.get_json()["data"]
    assert len(rows) == 1
    assert rows[0]["txn_ref"] == "TEST-FILTER-AAA"
    assert rows[0]["sender_account"].startswith("•")

    by_amount = client.get("/api/transactions?status=fraud&min_amount=100000&sort=amount_desc")
    assert by_amount.status_code == 200
    rows = by_amount.get_json()["data"]
    assert rows
    assert all(row["amount"] >= 100_000 for row in rows)
    assert all(row["prediction"]["label"] == "fraud" for row in rows)

    bad_type = client.get("/api/transactions?type=WIRE")
    assert bad_type.status_code == 422


def test_csv_export_is_masked_and_uses_inr_header(client, analyst):
    token = _auth(client, analyst)
    create_fraud(client, token, txn_ref="TEST-CSV-001")
    response = client.get("/api/transactions/export?q=TEST-CSV-001")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert "attachment" in response.headers["Content-Disposition"]
    text = response.get_data(as_text=True)
    assert "Amount (INR)" in text
    assert "TEST-CSV-001" in text
    assert "ACC-SENDER-1001" not in text
    assert "•••• 1001" in text


def test_review_confirms_fraud_and_resolves_alert(client, app, analyst):
    token = _auth(client, analyst)
    data = create_fraud(client, token, txn_ref="TEST-REVIEW-001")
    tx_id = data["transaction"]["id"]
    alert_id = data["transaction"]["alert"]["id"]

    response = client.post(
        f"/api/transactions/{tx_id}/review",
        json={"review_status": "confirmed_fraud", "note": "Customer confirmed the charge."},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    reviewed = response.get_json()["data"]["transaction"]
    assert reviewed["review_status"] == "confirmed_fraud"
    assert reviewed["review_note"] == "Customer confirmed the charge."
    assert reviewed["reviewed_by"] == "Test Analyst"

    with app.app_context():
        alert = db.session.get(FraudAlert, alert_id)
        assert alert.status == "resolved"
        actions = [row.action for row in AuditLog.query.all()]
        assert "transaction.confirmed_fraud" in actions

    # Repeating the same review is idempotent.
    again = client.post(
        f"/api/transactions/{tx_id}/review",
        json={"review_status": "confirmed_fraud"},
        headers={"X-CSRF-Token": token},
    )
    assert again.status_code == 200


def test_review_rejects_invalid_status(client, analyst):
    token = _auth(client, analyst)
    data = create_fraud(client, token, txn_ref="TEST-REVIEW-002")
    response = client.post(
        f"/api/transactions/{data['transaction']['id']}/review",
        json={"review_status": "maybe"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 422
    assert "review_status" in response.get_json()["error"]["fields"]


def test_transaction_not_found_and_auth_required(client, analyst):
    token = _auth(client, analyst)
    missing = client.get("/api/transactions/999999")
    assert missing.status_code == 404

    client.post("/api/auth/logout", headers={"X-CSRF-Token": token})
    unauth = client.get("/api/transactions")
    assert unauth.status_code == 401


def test_full_transaction_detail_never_exposes_raw_accounts(client, app, analyst):
    token = _auth(client, analyst)
    data = create_fraud(client, token, txn_ref="TEST-MASK-001")
    tx_id = data["transaction"]["id"]
    response = client.get(f"/api/transactions/{tx_id}")
    assert response.status_code == 200
    tx = response.get_json()["data"]
    assert tx["sender_account"].startswith("•")
    assert tx["receiver_account"].startswith("•")
    with app.app_context():
        stored = db.session.get(Transaction, tx_id)
        assert stored.sender_account == "ACC-SENDER-1001"

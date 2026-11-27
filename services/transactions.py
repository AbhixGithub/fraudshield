"""Transaction validation, scoring and persistence."""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from flask import current_app
from sqlalchemy.exc import IntegrityError

from extensions import db
from ml.features import TRANSACTION_TYPES, build_features, payload_to_raw_frame
from models import AuditLog, FraudAlert, FraudPrediction, Transaction, utcnow
from services.currency import format_inr
from services.ml_service import ModelNotReady
from services.rules import composite_risk, evaluate_rules, severity_for

TXN_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{5,63}$")
ACCOUNT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{2,63}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ValidationError(Exception):
    def __init__(self, fields: dict[str, str], message: str = "Validation failed"):
        super().__init__(message)
        self.fields = fields
        self.message = message


def _decimal(value: Any, field: str, *, minimum: float | None = 0, maximum: float = 1e12) -> Decimal:
    if value is None or value == "":
        raise ValidationError({field: "This field is required."})
    try:
        parsed = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, AttributeError):
        raise ValidationError({field: "Enter a valid number."})
    if not parsed.is_finite():
        raise ValidationError({field: "Enter a finite number."})
    if minimum is not None and parsed < Decimal(str(minimum)):
        raise ValidationError({field: f"Must be at least {minimum}."})
    if parsed > Decimal(str(maximum)):
        raise ValidationError({field: "Value is outside the supported range."})
    if abs(parsed.as_tuple().exponent) > 2:  # type: ignore[arg-type]
        raise ValidationError({field: "Use at most 2 decimal places."})
    return parsed.quantize(Decimal("0.01"))


def _text(value: Any, field: str, min_len: int = 2, max_len: int = 120) -> str:
    text = str(value or "").strip()
    if len(text) < min_len:
        raise ValidationError({field: f"Must be at least {min_len} characters."})
    if len(text) > max_len:
        raise ValidationError({field: f"Must be at most {max_len} characters."})
    return text


def parse_occurred_at(value: Any) -> datetime:
    if not value:
        return utcnow()
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError({"occurred_at": "Use an ISO-8601 date/time."})
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    now = utcnow()
    if parsed > now + timedelta(minutes=5):
        raise ValidationError({"occurred_at": "Transaction time cannot be in the future."})
    if parsed < now - timedelta(days=365):
        raise ValidationError({"occurred_at": "Transaction time is too far in the past."})
    return parsed


def validate_transaction(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError({"body": "Expected a JSON object."})
    errors: dict[str, str] = {}
    clean: dict[str, Any] = {}

    txn_ref = str(payload.get("txn_ref") or "").strip()
    if txn_ref:
        if not TXN_REF_RE.match(txn_ref):
            errors["txn_ref"] = "Use 6-64 letters, numbers, dots, dashes or underscores."
        clean["txn_ref"] = txn_ref
    else:
        clean["txn_ref"] = f"TX-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(4).upper()}"

    txn_type = str(payload.get("type") or "").strip().upper()
    if txn_type not in TRANSACTION_TYPES:
        errors["type"] = f"Choose one of: {', '.join(TRANSACTION_TYPES)}."
    clean["type"] = txn_type

    for field, label, max_value in [
        ("amount", "Amount", 1_000_000_000),
        ("sender_balance_before", "Sender opening balance", 1_000_000_000_000),
        ("sender_balance_after", "Sender closing balance", 1_000_000_000_000),
        ("receiver_balance_before", "Receiver opening balance", 1_000_000_000_000),
        ("receiver_balance_after", "Receiver closing balance", 1_000_000_000_000),
    ]:
        try:
            clean[field] = _decimal(payload.get(field), field, maximum=max_value)
        except ValidationError as exc:
            errors.update(exc.fields)

    if "amount" in clean and clean["amount"] <= 0:
        errors["amount"] = "Amount must be greater than zero."

    for field, label in [
        ("sender_name", "Sender name"),
        ("receiver_name", "Receiver name"),
    ]:
        try:
            clean[field] = _text(payload.get(field), field, 2, 120)
        except ValidationError as exc:
            errors.update(exc.fields)

    for field, label in [
        ("sender_account", "Sender account"),
        ("receiver_account", "Receiver account"),
    ]:
        try:
            account = _text(payload.get(field), field, 3, 64)
            if not ACCOUNT_RE.match(account):
                raise ValidationError({field: "Use letters, numbers, dots, dashes or @"})
            clean[field] = account
        except ValidationError as exc:
            errors.update(exc.fields)

    if (
        clean.get("sender_account")
        and clean.get("receiver_account")
        and clean["sender_account"].lower() == clean["receiver_account"].lower()
    ):
        errors["receiver_account"] = "Sender and receiver accounts must differ."

    try:
        clean["occurred_at"] = parse_occurred_at(payload.get("occurred_at"))
    except ValidationError as exc:
        errors.update(exc.fields)

    device = str(payload.get("device") or "").strip()
    location = str(payload.get("location") or "").strip()
    if len(device) > 80:
        errors["device"] = "Must be at most 80 characters."
    if len(location) > 120:
        errors["location"] = "Must be at most 120 characters."
    clean["device"] = device or None
    clean["location"] = location or None
    clean["receiver_is_merchant"] = bool(payload.get("receiver_is_merchant"))

    if errors:
        raise ValidationError(errors)
    return clean


def transaction_history(clean: dict) -> dict:
    since = clean["occurred_at"] - timedelta(minutes=10)
    base = Transaction.query.filter(
        Transaction.sender_account == clean["sender_account"],
        Transaction.occurred_at >= since,
    )
    sender_count = base.count()
    repeated = base.filter(
        Transaction.receiver_account == clean["receiver_account"],
        Transaction.amount == clean["amount"],
    ).count()
    prior_device = (
        Transaction.query.filter(
            Transaction.sender_account == clean["sender_account"],
            Transaction.device == clean["device"],
            Transaction.occurred_at < clean["occurred_at"],
        ).count()
        if clean.get("device")
        else 0
    )
    prior_sender = (
        Transaction.query.filter(Transaction.sender_account == clean["sender_account"]).count()
    )
    return {
        "sender_tx_10m": sender_count,
        "repeated_amount_10m": repeated,
        "new_device": bool(clean.get("device")) and prior_sender > 0 and prior_device == 0,
    }


def create_transaction(user, payload: dict, *, is_demo: bool = False, dataset_step: int | None = None,
                       actual_label: int | None = None, occurred_at: datetime | None = None,
                       explain: bool = True, commit: bool = True) -> Transaction:
    clean = validate_transaction(payload)
    if occurred_at is not None:
        clean["occurred_at"] = occurred_at

    if Transaction.query.filter_by(txn_ref=clean["txn_ref"]).first():
        raise ValidationError({"txn_ref": "This transaction ID already exists."}, "This transaction ID already exists.")

    ml = current_app.extensions["ml_service"]
    try:
        features = build_features(payload_to_raw_frame(clean, clean["occurred_at"]))
        scored = ml.predict_one(features)
    except ModelNotReady:
        raise
    except Exception as exc:
        current_app.logger.exception("Scoring failed")
        raise RuntimeError("The model could not score this transaction.") from exc

    history = transaction_history(clean)
    flags = evaluate_rules({**clean, "hour": clean["occurred_at"].hour}, history)
    risk = composite_risk(scored["fraud_probability"], flags)
    reasons = (
        ml.explain(features, scored["fraud_probability"])
        if explain and scored["label"] == "fraud"
        else []
    )

    transaction = Transaction(
        txn_ref=clean["txn_ref"],
        user_id=user.id,
        txn_type=clean["type"],
        amount=clean["amount"],
        sender_name=clean["sender_name"],
        sender_account=clean["sender_account"],
        receiver_name=clean["receiver_name"],
        receiver_account=clean["receiver_account"],
        sender_balance_before=clean["sender_balance_before"],
        sender_balance_after=clean["sender_balance_after"],
        receiver_balance_before=clean["receiver_balance_before"],
        receiver_balance_after=clean["receiver_balance_after"],
        device=clean["device"],
        location=clean["location"],
        occurred_at=clean["occurred_at"],
        is_demo=is_demo,
        dataset_step=dataset_step,
        actual_label=actual_label,
    )
    transaction.prediction = FraudPrediction(
        fraud_probability=scored["fraud_probability"],
        risk_score=risk,
        threshold=scored["threshold"],
        label=scored["label"],
        model_name=scored["model_name"],
        model_version=scored["model_version"],
        reasons=reasons,
        rule_flags=flags,
        latency_ms=scored["latency_ms"],
    )

    if scored["label"] == "fraud":
        top_rule = max(flags, key=lambda flag: flag["weight"])["label"] if flags else "Model risk score"
        transaction.alert = FraudAlert(
            severity=severity_for(risk),
            title=f"Predicted fraud: {clean['type']} of {format_inr(clean['amount'])}",
            message=(
                f"The model assigned a {scored['fraud_probability']:.1%} fraud probability "
                f"(threshold {scored['threshold']:.1%}). Primary signal: {top_rule}. "
                "This is a model prediction and requires analyst review."
            ),
        )

    db.session.add(transaction)
    try:
        if commit:
            db.session.commit()
        else:
            db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValidationError({"txn_ref": "This transaction ID already exists."}, "Duplicate transaction ID") from exc

    if commit:
        db.session.add(
            AuditLog(
                user_id=user.id,
                action="transaction.scored",
                entity_type="transaction",
                entity_id=transaction.id,
                details={
                    "label": scored["label"],
                    "fraud_probability": round(scored["fraud_probability"], 4),
                    "is_demo": is_demo,
                },
            )
        )
        db.session.commit()
    return transaction


def review_transaction(user, transaction: Transaction, review_status: str, note: str | None) -> Transaction:
    if review_status not in {"confirmed_fraud", "cleared"}:
        raise ValidationError({"review_status": "Choose confirmed_fraud or cleared."})
    if transaction.review_status == review_status:
        return transaction
    note = (note or "").strip()
    if len(note) > 2000:
        raise ValidationError({"note": "Keep the note under 2,000 characters."})
    transaction.review_status = review_status
    transaction.review_note = note or None
    transaction.reviewed_by = user.id
    transaction.reviewed_at = utcnow()
    if transaction.alert:
        transaction.alert.status = "resolved"
        transaction.alert.resolved_at = utcnow()
        if not transaction.alert.acknowledged_at:
            transaction.alert.acknowledged_at = utcnow()
            transaction.alert.acknowledged_by = user.id
    db.session.add(
        AuditLog(
            user_id=user.id,
            action=f"transaction.{review_status}",
            entity_type="transaction",
            entity_id=transaction.id,
            details={"note": note, "txn_ref": transaction.txn_ref},
        )
    )
    db.session.commit()
    return transaction

"""Database models for users, transactions, predictions, alerts and model records."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db


def utcnow() -> datetime:
    """Return a naive UTC timestamp (SQLite stores naive datetimes)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def mask_account(value: str | None) -> str:
    """Mask an account identifier so APIs never expose the full value."""
    if not value:
        return "—"
    text = str(value)
    if len(text) <= 4:
        return "••••" + text
    return f"{'•' * min(8, len(text) - 4)} {text[-4:]}"


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="analyst")
    is_active_flag = db.Column(db.Boolean, nullable=False, default=True)
    avatar_color = db.Column(db.String(20), nullable=False, default="#4F46E5")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)
    failed_login_count = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)

    # Preferences
    email_alerts = db.Column(db.Boolean, nullable=False, default=True)
    alert_threshold = db.Column(db.Float, nullable=False, default=0.5)
    timezone = db.Column(db.String(64), nullable=False, default="UTC")

    transactions = db.relationship(
        "Transaction",
        back_populates="created_by",
        foreign_keys="Transaction.user_id",
        lazy="dynamic",
    )
    audit_logs = db.relationship("AuditLog", back_populates="user", lazy="dynamic")

    @property
    def is_active(self) -> bool:  # Flask-Login hook
        return bool(self.is_active_flag)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password, method="scrypt")

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def initials(self) -> str:
        parts = [p for p in self.name.strip().split() if p]
        return "".join(p[0].upper() for p in parts[:2]) or "U"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role,
            "initials": self.initials,
            "avatar_color": self.avatar_color,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
            "preferences": {
                "email_alerts": self.email_alerts,
                "alert_threshold": self.alert_threshold,
                "timezone": self.timezone,
            },
        }


class Transaction(db.Model):
    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    txn_ref = db.Column(db.String(64), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    txn_type = db.Column(db.String(20), nullable=False, index=True)
    amount = db.Column(db.Numeric(16, 2), nullable=False)
    sender_name = db.Column(db.String(120), nullable=False)
    sender_account = db.Column(db.String(64), nullable=False)
    receiver_name = db.Column(db.String(120), nullable=False)
    receiver_account = db.Column(db.String(64), nullable=False)
    sender_balance_before = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    sender_balance_after = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    receiver_balance_before = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    receiver_balance_after = db.Column(db.Numeric(16, 2), nullable=False, default=0)

    device = db.Column(db.String(80), nullable=True)
    location = db.Column(db.String(120), nullable=True)
    occurred_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    is_demo = db.Column(db.Boolean, nullable=False, default=False)
    dataset_step = db.Column(db.Integer, nullable=True)
    actual_label = db.Column(db.Integer, nullable=True)  # PaySim ground truth for holdout rows
    review_status = db.Column(db.String(24), nullable=False, default="unreviewed", index=True)
    review_note = db.Column(db.Text, nullable=True)
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)

    created_by = db.relationship("User", back_populates="transactions", foreign_keys=[user_id])
    reviewer = db.relationship("User", foreign_keys=[reviewed_by])
    prediction = db.relationship(
        "FraudPrediction", back_populates="transaction", uselist=False, cascade="all, delete-orphan"
    )
    alert = db.relationship(
        "FraudAlert", back_populates="transaction", uselist=False, cascade="all, delete-orphan"
    )

    @property
    def label(self) -> str | None:
        return self.prediction.label if self.prediction else None

    def to_dict(self, include_prediction: bool = True) -> dict:
        data = {
            "id": self.id,
            "txn_ref": self.txn_ref,
            "type": self.txn_type,
            "amount": float(self.amount or 0),
            "sender_name": self.sender_name,
            "sender_account": mask_account(self.sender_account),
            "receiver_name": self.receiver_name,
            "receiver_account": mask_account(self.receiver_account),
            "sender_balance_before": float(self.sender_balance_before or 0),
            "sender_balance_after": float(self.sender_balance_after or 0),
            "receiver_balance_before": float(self.receiver_balance_before or 0),
            "receiver_balance_after": float(self.receiver_balance_after or 0),
            "device": self.device,
            "location": self.location,
            "occurred_at": self.occurred_at.isoformat() if self.occurred_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "is_demo": self.is_demo,
            "actual_label": self.actual_label,
            "review_status": self.review_status,
            "review_note": self.review_note,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "reviewed_by": self.reviewer.name if self.reviewer else None,
        }
        if include_prediction:
            data["prediction"] = self.prediction.to_dict() if self.prediction else None
            data["alert"] = self.alert.to_dict() if self.alert else None
        return data


class FraudPrediction(db.Model):
    __tablename__ = "fraud_predictions"

    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(
        db.Integer, db.ForeignKey("transactions.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    fraud_probability = db.Column(db.Float, nullable=False)
    risk_score = db.Column(db.Float, nullable=False)
    threshold = db.Column(db.Float, nullable=False)
    label = db.Column(db.String(20), nullable=False, index=True)  # genuine | fraud (predicted)
    model_name = db.Column(db.String(80), nullable=False)
    model_version = db.Column(db.String(40), nullable=False)
    reasons = db.Column(db.JSON, nullable=False, default=list)
    rule_flags = db.Column(db.JSON, nullable=False, default=list)
    latency_ms = db.Column(db.Float, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    transaction = db.relationship("Transaction", back_populates="prediction")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "fraud_probability": round(float(self.fraud_probability), 6),
            "risk_score": round(float(self.risk_score), 4),
            "threshold": float(self.threshold),
            "label": self.label,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "reasons": self.reasons or [],
            "rule_flags": self.rule_flags or [],
            "latency_ms": round(float(self.latency_ms), 2),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class FraudAlert(db.Model):
    __tablename__ = "fraud_alerts"

    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(
        db.Integer, db.ForeignKey("transactions.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    severity = db.Column(db.String(16), nullable=False, index=True)  # critical | high | medium
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="open", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    acknowledged_at = db.Column(db.DateTime, nullable=True)
    acknowledged_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)

    transaction = db.relationship("Transaction", back_populates="alert")
    acknowledger = db.relationship("User", foreign_keys=[acknowledged_by])

    def to_dict(self) -> dict:
        tx = self.transaction
        return {
            "id": self.id,
            "transaction_id": self.transaction_id,
            "txn_ref": tx.txn_ref if tx else None,
            "severity": self.severity,
            "title": self.title,
            "message": self.message,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "acknowledged_at": self.acknowledged_at.isoformat() if self.acknowledged_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "amount": float(tx.amount) if tx else None,
            "type": tx.txn_type if tx else None,
            "fraud_probability": float(tx.prediction.fraud_probability)
            if tx and tx.prediction
            else None,
        }


class ModelEvaluation(db.Model):
    __tablename__ = "model_evaluations"

    id = db.Column(db.Integer, primary_key=True)
    model_name = db.Column(db.String(80), nullable=False)
    version = db.Column(db.String(40), nullable=False)
    trained_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    dataset_rows = db.Column(db.Integer, nullable=False, default=0)
    fraud_rows = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=False)
    metrics = db.Column(db.JSON, nullable=False, default=dict)
    params = db.Column(db.JSON, nullable=False, default=dict)
    notes = db.Column(db.Text, nullable=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "model_name": self.model_name,
            "version": self.version,
            "trained_at": self.trained_at.isoformat() if self.trained_at else None,
            "dataset_rows": self.dataset_rows,
            "fraud_rows": self.fraud_rows,
            "is_active": self.is_active,
            "metrics": self.metrics or {},
            "params": self.params or {},
            "notes": self.notes,
        }


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    action = db.Column(db.String(80), nullable=False, index=True)
    entity_type = db.Column(db.String(40), nullable=True)
    entity_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.JSON, nullable=False, default=dict)
    ip_address = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", back_populates="audit_logs")


def money(value) -> Decimal:
    """Safely convert a numeric input into a two-decimal Decimal."""
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"))
    return Decimal(str(value)).quantize(Decimal("0.01"))

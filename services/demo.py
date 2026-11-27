"""Demo data seeding and PaySim holdout replay.

Seeded rows are real records from the public PaySim holdout split. They are
marked ``is_demo=True`` and the dashboard shows a demo banner. Fraud cases are
intentionally oversampled so the UI has alerts to display.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from flask import current_app

from extensions import db
from ml.features import build_features
from services.currency import format_inr
from models import (
    AuditLog,
    FraudAlert,
    FraudPrediction,
    ModelEvaluation,
    Transaction,
    User,
    utcnow,
)
from services.ml_service import MLService
from services.rules import composite_risk, evaluate_rules, severity_for
from services.transactions import create_transaction


@lru_cache(maxsize=1)
def load_sample() -> pd.DataFrame:
    path = Path(current_app.config["DATA_DIR"]) / "paysim_sample.csv.gz"
    if not path.exists():
        raise RuntimeError("PaySim sample not found. Run `python -m ml.prepare_data`.")
    return pd.read_csv(path)


def _meta() -> dict:
    path = Path(current_app.config["DATA_DIR"]) / "dataset_metadata.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def holdout_rows() -> pd.DataFrame:
    frame = load_sample()
    cutoff = int(_meta().get("split_steps", {}).get("val_max", frame["step"].quantile(0.9)))
    return frame[frame["step"] > cutoff].reset_index(drop=True)


def ensure_users() -> tuple[User, User]:
    cfg = current_app.config
    admin = User.query.filter_by(email=cfg["DEMO_ADMIN_EMAIL"]).first()
    if not admin:
        admin = User(name="Alex Morgan", email=cfg["DEMO_ADMIN_EMAIL"], role="admin", avatar_color="#4F46E5")
        admin.set_password(cfg["DEMO_ADMIN_PASSWORD"])
        db.session.add(admin)
    analyst = User.query.filter_by(email=cfg["DEMO_ANALYST_EMAIL"]).first()
    if not analyst:
        analyst = User(name="Priya Shah", email=cfg["DEMO_ANALYST_EMAIL"], role="analyst", avatar_color="#0EA5E9")
        analyst.set_password(cfg["DEMO_ANALYST_PASSWORD"])
        db.session.add(analyst)
    db.session.commit()
    return admin, analyst


def _import_model_evaluations(ml: MLService, admin: User, reset: bool = False) -> int:
    if reset:
        ModelEvaluation.query.delete()
    if ModelEvaluation.query.count():
        return 0
    meta = ml.metadata
    trained_at = datetime.fromisoformat(meta["trained_at"].replace("Z", "+00:00")).replace(tzinfo=None)
    dataset = meta.get("dataset", {})
    count = 0
    for item in meta.get("comparison", []):
        db.session.add(
            ModelEvaluation(
                model_name=item["name"],
                version=meta["version"],
                trained_at=trained_at,
                dataset_rows=int(dataset.get("sample_rows", 0)),
                fraud_rows=int(dataset.get("sample_frauds", 0)),
                is_active=item["key"] == meta.get("model_key"),
                metrics=item.get("test", {}),
                params=item.get("params", {}),
                notes=(
                    "Evaluated on the held-out PaySim test split. "
                    f"Decision threshold {item.get('threshold', 0):.4f} selected on validation F2."
                ),
            )
        )
        count += 1
    db.session.commit()
    return count


def seed_demo(reset: bool = False, count: int = 1200, fraud_count: int = 30) -> dict:
    ml: MLService = current_app.extensions["ml_service"]
    ml.load()
    admin, analyst = ensure_users()

    if reset:
        FraudAlert.query.delete()
        FraudPrediction.query.delete()
        Transaction.query.delete()
        db.session.commit()
    elif Transaction.query.count() > 0:
        return {"skipped": True, "reason": "Transactions already exist. Use --reset to reseed."}

    holdout = holdout_rows()
    fraud_rows = holdout[holdout["isFraud"] == 1]
    genuine_rows = holdout[holdout["isFraud"] == 0]
    take_fraud = min(fraud_count, len(fraud_rows))
    take_genuine = max(1, count - take_fraud)
    selected = pd.concat(
        [
            fraud_rows.sample(n=take_fraud, random_state=42),
            genuine_rows.sample(n=min(take_genuine, len(genuine_rows)), random_state=42),
        ]
    ).sample(frac=1, random_state=7).reset_index(drop=True)

    features = build_features(selected)
    probabilities, latency = ml.predict_frame(features)
    threshold = float(ml.bundle.get("threshold", 0.5))
    now = utcnow()
    rng = np.random.default_rng(11)

    confirmed_budget = min(12, take_fraud)
    cleared_budget = 30
    fraud_seen = 0
    genuine_seen = 0
    seeded_fraud = 0
    alerts = 0
    confirmed = 0
    cleared = 0

    for index, row in selected.iterrows():
        probability = float(probabilities[index])
        label = "fraud" if probability >= threshold else "genuine"
        step = int(row["step"])
        day_index = min(29, int(step / 743 * 29))
        occurred_at = now - timedelta(
            days=29 - day_index,
            hours=int(step % 24),
            minutes=int(rng.integers(0, 60)),
        )
        is_merchant = str(row["nameDest"]).startswith("M")
        tx = Transaction(
            txn_ref=f"PAY-{index:05d}-{step}-{secrets.token_hex(2).upper()}",
            user_id=admin.id,
            txn_type=str(row["type"]),
            amount=round(float(row["amount"]), 2),
            sender_name="PaySim customer",
            sender_account=str(row["nameOrig"]),
            receiver_name="PaySim merchant" if is_merchant else "PaySim customer",
            receiver_account=str(row["nameDest"]),
            sender_balance_before=round(float(row["oldbalanceOrg"]), 2),
            sender_balance_after=round(float(row["newbalanceOrig"]), 2),
            receiver_balance_before=round(float(row["oldbalanceDest"]), 2),
            receiver_balance_after=round(float(row["newbalanceDest"]), 2),
            device=None,
            location=None,
            occurred_at=occurred_at,
            is_demo=True,
            dataset_step=step,
            actual_label=int(row["isFraud"]),
        )
        flags = evaluate_rules(
            {
                "amount": float(row["amount"]),
                "sender_balance_before": float(row["oldbalanceOrg"]),
                "sender_balance_after": float(row["newbalanceOrig"]),
                "receiver_balance_before": float(row["oldbalanceDest"]),
                "type": str(row["type"]),
                "hour": occurred_at.hour,
                "receiver_is_merchant": is_merchant,
            }
        )
        risk = composite_risk(probability, flags)
        reasons = ml.explain(features.iloc[[index]], probability) if label == "fraud" else []
        tx.prediction = FraudPrediction(
            fraud_probability=probability,
            risk_score=risk,
            threshold=threshold,
            label=label,
            model_name=ml.bundle.get("model_name", "Unknown"),
            model_version=ml.bundle.get("version", "unknown"),
            reasons=reasons,
            rule_flags=flags,
            latency_ms=latency,
        )

        # Demo review states: use PaySim's ground-truth label, clearly marked as demo.
        if int(row["isFraud"]) == 1 and fraud_seen < confirmed_budget:
            tx.review_status = "confirmed_fraud"
            tx.review_note = "Confirmed using the PaySim ground-truth label (demo only)."
            tx.reviewed_by = admin.id
            tx.reviewed_at = now
            confirmed += 1
            fraud_seen += 1
        elif int(row["isFraud"]) == 0 and genuine_seen < cleared_budget:
            tx.review_status = "cleared"
            tx.review_note = "Cleared using the PaySim ground-truth label (demo only)."
            tx.reviewed_by = analyst.id
            tx.reviewed_at = now
            cleared += 1
            genuine_seen += 1

        if label == "fraud":
            seeded_fraud += 1
            alert = FraudAlert(
                severity=severity_for(risk),
                title=f"Predicted fraud: {tx.txn_type} of {format_inr(tx.amount)}",
                message=(
                    f"Model probability {probability:.1%} (threshold {threshold:.1%}). "
                    "Demo replay of a PaySim holdout transaction. Requires analyst review."
                ),
            )
            if tx.review_status == "confirmed_fraud":
                alert.status = "resolved"
                alert.acknowledged_at = now
                alert.acknowledged_by = admin.id
                alert.resolved_at = now
            tx.alert = alert
            alerts += 1

        db.session.add(tx)
        if index % 100 == 0:
            db.session.flush()

    db.session.add(
        AuditLog(
            user_id=admin.id,
            action="demo.seeded",
            entity_type="transaction",
            details={
                "rows": int(len(selected)),
                "fraud_rows": int(selected["isFraud"].sum()),
                "predicted_fraud": seeded_fraud,
                "source": "PaySim holdout (fraud-enriched demo sample)",
            },
        )
    )
    db.session.commit()
    evaluations = _import_model_evaluations(ml, admin, reset=reset)

    return {
        "skipped": False,
        "transactions": int(len(selected)),
        "actual_fraud_rows": int(selected["isFraud"].sum()),
        "predicted_fraud": seeded_fraud,
        "alerts": alerts,
        "confirmed": confirmed,
        "cleared": cleared,
        "evaluations": evaluations,
        "users": {"admin": admin.email, "analyst": analyst.email},
    }


def replay_transaction(user: User) -> Transaction:
    """Insert one random PaySim holdout transaction as a live demo event."""
    holdout = holdout_rows()
    row = holdout.sample(n=1, random_state=int(secrets.randbelow(2**31))).iloc[0]
    is_merchant = str(row["nameDest"]).startswith("M")
    payload = {
        "txn_ref": f"REPLAY-{secrets.token_hex(4).upper()}",
        "type": str(row["type"]),
        "amount": float(row["amount"]),
        "sender_name": "PaySim customer",
        "sender_account": str(row["nameOrig"]),
        "receiver_name": "PaySim merchant" if is_merchant else "PaySim customer",
        "receiver_account": str(row["nameDest"]),
        "sender_balance_before": float(row["oldbalanceOrg"]),
        "sender_balance_after": float(row["newbalanceOrig"]),
        "receiver_balance_before": float(row["oldbalanceDest"]),
        "receiver_balance_after": float(row["newbalanceDest"]),
        "receiver_is_merchant": is_merchant,
        "occurred_at": utcnow().isoformat(),
        "device": None,
        "location": None,
    }
    return create_transaction(
        user,
        payload,
        is_demo=True,
        dataset_step=int(row["step"]),
        actual_label=int(row["isFraud"]),
        explain=True,
    )

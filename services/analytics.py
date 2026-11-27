"""Aggregations powering the dashboard and analytics pages."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import case, func

from extensions import db
from models import FraudAlert, FraudPrediction, ModelEvaluation, Transaction, utcnow


def _scalar(query, default=0):
    value = query.scalar()
    return default if value is None else value


def summary() -> dict:
    total = Transaction.query.count()
    fraud = (
        Transaction.query.join(FraudPrediction)
        .filter(FraudPrediction.label == "fraud")
        .count()
    )
    genuine = total - fraud
    total_amount = float(_scalar(db.session.query(func.sum(Transaction.amount)), 0))
    fraud_amount = float(
        _scalar(
            db.session.query(func.sum(Transaction.amount))
            .join(FraudPrediction)
            .filter(FraudPrediction.label == "fraud"),
            0,
        )
    )
    confirmed = Transaction.query.filter_by(review_status="confirmed_fraud").count()
    cleared = Transaction.query.filter_by(review_status="cleared").count()
    pending_review = (
        Transaction.query.join(FraudPrediction)
        .filter(FraudPrediction.label == "fraud", Transaction.review_status == "unreviewed")
        .count()
    )
    open_alerts = FraudAlert.query.filter(FraudAlert.status != "resolved").count()
    critical_alerts = FraudAlert.query.filter_by(severity="critical", status="open").count()
    avg_risk = _scalar(db.session.query(func.avg(FraudPrediction.risk_score)), 0)
    last_24h = Transaction.query.filter(
        Transaction.occurred_at >= utcnow() - timedelta(hours=24)
    ).count()
    last_24h_fraud = (
        Transaction.query.join(FraudPrediction)
        .filter(
            Transaction.occurred_at >= utcnow() - timedelta(hours=24),
            FraudPrediction.label == "fraud",
        )
        .count()
    )
    last_7d = Transaction.query.filter(Transaction.occurred_at >= utcnow() - timedelta(days=7)).count()
    prev_7d = Transaction.query.filter(
        Transaction.occurred_at >= utcnow() - timedelta(days=14),
        Transaction.occurred_at < utcnow() - timedelta(days=7),
    ).count()
    growth = ((last_7d - prev_7d) / prev_7d * 100) if prev_7d else 0.0

    return {
        "total_transactions": total,
        "genuine_transactions": genuine,
        "fraud_transactions": fraud,
        "fraud_rate": round((fraud / total * 100) if total else 0.0, 2),
        "total_amount": round(total_amount, 2),
        "fraud_amount": round(fraud_amount, 2),
        "confirmed_frauds": confirmed,
        "cleared_transactions": cleared,
        "pending_review": pending_review,
        "open_alerts": open_alerts,
        "critical_alerts": critical_alerts,
        "avg_risk_score": round(float(avg_risk) * 100, 1),
        "last_24h": last_24h,
        "last_24h_fraud": last_24h_fraud,
        "last_7d": last_7d,
        "growth_7d": round(growth, 1),
        "currency": "INR",
    }


def daily_trends(days: int = 30) -> dict:
    days = max(7, min(int(days), 365))
    end = utcnow().date()
    start = end - timedelta(days=days - 1)
    start_dt = datetime.combine(start, datetime.min.time())

    rows = (
        db.session.query(
            func.date(Transaction.occurred_at).label("day"),
            func.count(Transaction.id).label("total"),
            func.sum(Transaction.amount).label("amount"),
            func.sum(case((FraudPrediction.label == "fraud", 1), else_=0)).label("fraud"),
            func.sum(
                case(
                    (
                        FraudPrediction.label == "fraud",
                        Transaction.amount,
                    ),
                    else_=0,
                )
            ).label("fraud_amount"),
        )
        .outerjoin(FraudPrediction, FraudPrediction.transaction_id == Transaction.id)
        .filter(Transaction.occurred_at >= start_dt)
        .group_by(func.date(Transaction.occurred_at))
        .all()
    )
    by_day = {str(row.day): row for row in rows}

    labels, total_series, fraud_series, amount_series, fraud_amount_series = [], [], [], [], []
    for offset in range(days):
        day = start + timedelta(days=offset)
        key = day.isoformat()
        row = by_day.get(key)
        labels.append(day.strftime("%b %d"))
        total_series.append(int(row.total) if row else 0)
        fraud_series.append(int(row.fraud or 0) if row else 0)
        amount_series.append(round(float(row.amount or 0), 2) if row else 0)
        fraud_amount_series.append(round(float(row.fraud_amount or 0), 2) if row else 0)
    return {
        "labels": labels,
        "total": total_series,
        "fraud": fraud_series,
        "genuine": [max(0, t - f) for t, f in zip(total_series, fraud_series)],
        "amount": amount_series,
        "fraud_amount": fraud_amount_series,
    }


def monthly_trends(months: int = 12) -> dict:
    months = max(3, min(int(months), 24))
    now = utcnow()
    start_year, start_month = now.year, now.month
    keys: list[tuple[int, int]] = []
    for offset in range(months - 1, -1, -1):
        month = start_month - offset
        year = start_year
        while month <= 0:
            month += 12
            year -= 1
        keys.append((year, month))
    start_dt = datetime(keys[0][0], keys[0][1], 1)

    rows = (
        db.session.query(
            func.strftime("%Y-%m", Transaction.occurred_at).label("month"),
            func.count(Transaction.id).label("total"),
            func.sum(case((FraudPrediction.label == "fraud", 1), else_=0)).label("fraud"),
            func.sum(Transaction.amount).label("amount"),
        )
        .outerjoin(FraudPrediction, FraudPrediction.transaction_id == Transaction.id)
        .filter(Transaction.occurred_at >= start_dt)
        .group_by(func.strftime("%Y-%m", Transaction.occurred_at))
        .all()
    )
    by_month = {row.month: row for row in rows}
    labels, total_series, fraud_series, amount_series = [], [], [], []
    for year, month in keys:
        key = f"{year:04d}-{month:02d}"
        row = by_month.get(key)
        labels.append(datetime(year, month, 1).strftime("%b %Y"))
        total_series.append(int(row.total) if row else 0)
        fraud_series.append(int(row.fraud or 0) if row else 0)
        amount_series.append(round(float(row.amount or 0), 2) if row else 0)
    return {
        "labels": labels,
        "total": total_series,
        "fraud": fraud_series,
        "amount": amount_series,
    }


def type_distribution() -> list[dict]:
    rows = (
        db.session.query(
            Transaction.txn_type,
            func.count(Transaction.id).label("total"),
            func.sum(Transaction.amount).label("amount"),
            func.sum(case((FraudPrediction.label == "fraud", 1), else_=0)).label("fraud"),
            func.sum(
                case((FraudPrediction.label == "fraud", Transaction.amount), else_=0)
            ).label("fraud_amount"),
        )
        .outerjoin(FraudPrediction, FraudPrediction.transaction_id == Transaction.id)
        .group_by(Transaction.txn_type)
        .order_by(func.count(Transaction.id).desc())
        .all()
    )
    return [
        {
            "type": row.txn_type,
            "total": int(row.total),
            "fraud": int(row.fraud or 0),
            "amount": round(float(row.amount or 0), 2),
            "fraud_amount": round(float(row.fraud_amount or 0), 2),
            "fraud_rate": round((int(row.fraud or 0) / int(row.total) * 100) if row.total else 0, 2),
        }
        for row in rows
    ]


def risk_distribution() -> dict:
    rows = db.session.query(FraudPrediction.risk_score).all()
    buckets = [0, 0, 0, 0, 0]
    for (score,) in rows:
        value = float(score) * 100
        index = min(4, int(value // 20))
        buckets[index] += 1
    return {
        "labels": ["0-20", "20-40", "40-60", "60-80", "80-100"],
        "counts": buckets,
    }


def recent_transactions(limit: int = 8) -> list[dict]:
    from sqlalchemy.orm import joinedload

    rows = (
        Transaction.query.options(
            joinedload(Transaction.prediction), joinedload(Transaction.alert)
        )
        .order_by(Transaction.occurred_at.desc())
        .limit(limit)
        .all()
    )
    return [tx.to_dict() for tx in rows]


def open_alerts(limit: int = 5) -> list[dict]:
    rows = (
        FraudAlert.query.filter(FraudAlert.status != "resolved")
        .order_by(FraudAlert.created_at.desc())
        .limit(limit)
        .all()
    )
    return [alert.to_dict() for alert in rows]


def model_performance() -> dict:
    evaluations = ModelEvaluation.query.order_by(ModelEvaluation.trained_at.desc()).all()
    return {
        "evaluations": [record.to_dict() for record in evaluations],
        "active": next((record.to_dict() for record in evaluations if record.is_active), None),
    }


def dashboard_payload() -> dict:
    return {
        "summary": summary(),
        "trends": daily_trends(30),
        "monthly": monthly_trends(6),
        "types": type_distribution(),
        "risk": risk_distribution(),
        "recent": recent_transactions(8),
        "alerts": open_alerts(5),
        "generated_at": utcnow().isoformat(),
    }

"""JSON API endpoints for transactions, analytics, alerts and model records."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, current_app, request
from flask_login import current_user
from sqlalchemy import or_, text
from sqlalchemy.orm import joinedload

from extensions import db
from ml.features import TRANSACTION_TYPES
from models import FraudAlert, FraudPrediction, ModelEvaluation, Transaction, utcnow
from routes.helpers import api_login_required, audit, fail, ok
from services import analytics
from services.demo import replay_transaction
from services.ml_service import ModelNotReady
from services.transactions import ValidationError, create_transaction, review_transaction

api_bp = Blueprint("api", __name__, url_prefix="/api")


# --------------------------------------------------------------------------- #
# Transactions
# --------------------------------------------------------------------------- #
def _parse_date(value: str | None, end_of_day: bool = False) -> datetime | None:
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValidationError({"date": "Use YYYY-MM-DD format."})
    return datetime.combine(parsed, datetime.max.time() if end_of_day else datetime.min.time())


def _transaction_query(args):
    query = Transaction.query.outerjoin(
        FraudPrediction, FraudPrediction.transaction_id == Transaction.id
    )
    status = (args.get("status") or "all").lower()
    if status == "fraud":
        query = query.filter(FraudPrediction.label == "fraud")
    elif status == "genuine":
        query = query.filter(FraudPrediction.label == "genuine")
    elif status == "confirmed":
        query = query.filter(Transaction.review_status == "confirmed_fraud")
    elif status == "cleared":
        query = query.filter(Transaction.review_status == "cleared")
    elif status == "pending":
        query = query.filter(
            FraudPrediction.label == "fraud", Transaction.review_status == "unreviewed"
        )

    txn_type = (args.get("type") or "").upper()
    if txn_type and txn_type != "ALL":
        if txn_type not in TRANSACTION_TYPES:
            raise ValidationError({"type": "Unknown transaction type."})
        query = query.filter(Transaction.txn_type == txn_type)

    review_status = args.get("review_status")
    if review_status in {"unreviewed", "confirmed_fraud", "cleared"}:
        query = query.filter(Transaction.review_status == review_status)

    try:
        date_from = _parse_date(args.get("date_from"))
        date_to = _parse_date(args.get("date_to"), end_of_day=True)
    except ValidationError:
        raise
    if date_from:
        query = query.filter(Transaction.occurred_at >= date_from)
    if date_to:
        query = query.filter(Transaction.occurred_at <= date_to)

    try:
        min_amount = float(args["min_amount"]) if args.get("min_amount") else None
        max_amount = float(args["max_amount"]) if args.get("max_amount") else None
        risk_min = float(args["risk_min"]) / 100 if args.get("risk_min") else None
    except ValueError:
        raise ValidationError({"amount": "Amount filters must be numeric."})
    if min_amount is not None:
        query = query.filter(Transaction.amount >= min_amount)
    if max_amount is not None:
        query = query.filter(Transaction.amount <= max_amount)
    if risk_min is not None:
        query = query.filter(FraudPrediction.risk_score >= risk_min)

    search = (args.get("q") or "").strip()
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(
                Transaction.txn_ref.ilike(like),
                Transaction.sender_name.ilike(like),
                Transaction.receiver_name.ilike(like),
                Transaction.sender_account.ilike(like),
                Transaction.receiver_account.ilike(like),
            )
        )

    sort = args.get("sort", "newest")
    if sort == "oldest":
        query = query.order_by(Transaction.occurred_at.asc())
    elif sort == "amount_desc":
        query = query.order_by(Transaction.amount.desc())
    elif sort == "amount_asc":
        query = query.order_by(Transaction.amount.asc())
    elif sort == "risk_desc":
        query = query.order_by(FraudPrediction.risk_score.desc())
    else:
        query = query.order_by(Transaction.occurred_at.desc())
    return query


@api_bp.get("/transactions")
@api_login_required
def list_transactions():
    try:
        query = _transaction_query(request.args)
    except ValidationError as exc:
        return fail(exc.message, 422, "validation_error", exc.fields)
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(100, max(5, int(request.args.get("per_page", 15))))
    except ValueError:
        return fail("Invalid pagination parameters.", 422, "validation_error")
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    return ok(
        [tx.to_dict() for tx in pagination.items],
        page=page,
        per_page=per_page,
        total=pagination.total,
        pages=pagination.pages,
    )


@api_bp.get("/transactions/export")
@api_login_required
def export_transactions():
    try:
        query = _transaction_query(request.args).limit(5000)
    except ValidationError as exc:
        return fail(exc.message, 422, "validation_error", exc.fields)
    rows = query.all()
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Transaction ID",
            "Occurred at (UTC)",
            "Type",
            "Amount (INR)",
            "Sender",
            "Sender account",
            "Receiver",
            "Receiver account",
            "Prediction",
            "Fraud probability",
            "Risk score",
            "Review status",
            "Dataset label",
            "Model",
        ]
    )
    for tx in rows:
        prediction = tx.prediction
        writer.writerow(
            [
                tx.txn_ref,
                tx.occurred_at.strftime("%Y-%m-%d %H:%M:%S"),
                tx.txn_type,
                f"{float(tx.amount):.2f}",
                tx.sender_name,
                tx.to_dict()["sender_account"],
                tx.receiver_name,
                tx.to_dict()["receiver_account"],
                prediction.label if prediction else "",
                f"{prediction.fraud_probability:.6f}" if prediction else "",
                f"{prediction.risk_score:.4f}" if prediction else "",
                tx.review_status,
                "fraud" if tx.actual_label == 1 else ("genuine" if tx.actual_label == 0 else ""),
                prediction.model_name if prediction else "",
            ]
        )
    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=fraudshield-transactions.csv"},
    )


@api_bp.get("/transactions/<int:transaction_id>")
@api_login_required
def get_transaction(transaction_id: int):
    tx = (
        Transaction.query.options(
            joinedload(Transaction.prediction), joinedload(Transaction.alert)
        )
        .filter_by(id=transaction_id)
        .first()
    )
    if not tx:
        return fail("Transaction not found.", 404, "not_found")
    data = tx.to_dict()
    data["dataset_ground_truth"] = (
        "fraud" if tx.actual_label == 1 else ("genuine" if tx.actual_label == 0 else None)
    )
    return ok(data)


@api_bp.post("/transactions")
@api_login_required
def score_transaction():
    payload = request.get_json(silent=True)
    if not payload:
        return fail("Send a JSON transaction payload.", 422, "validation_error")
    try:
        tx = create_transaction(current_user, payload)
    except ValidationError as exc:
        status = 409 if "already exists" in exc.message else 422
        return fail(exc.message, status, "validation_error", exc.fields)
    except ModelNotReady as exc:
        return fail(str(exc), 503, "model_unavailable")
    except RuntimeError as exc:
        return fail(str(exc), 500, "scoring_failed")
    ml = current_app.extensions["ml_service"]
    return ok(
        {
            "transaction": tx.to_dict(),
            "model": {
                "name": ml.bundle.get("model_name"),
                "version": ml.bundle.get("version"),
                "threshold": ml.bundle.get("threshold"),
            },
            "disclaimer": (
                "This label is a statistical model prediction, not a confirmed fraud. "
                "A human analyst must review it."
            ),
        },
        status=201,
    )


@api_bp.post("/transactions/<int:transaction_id>/review")
@api_login_required
def review(transaction_id: int):
    tx = db.session.get(Transaction, transaction_id)
    if not tx:
        return fail("Transaction not found.", 404, "not_found")
    payload = request.get_json(silent=True) or {}
    try:
        review_transaction(
            current_user,
            tx,
            str(payload.get("review_status") or ""),
            payload.get("note"),
        )
    except ValidationError as exc:
        return fail(exc.message, 422, "validation_error", exc.fields)
    return ok({"transaction": tx.to_dict()})


# --------------------------------------------------------------------------- #
# Dashboard / analytics
# --------------------------------------------------------------------------- #
@api_bp.get("/dashboard")
@api_login_required
def dashboard():
    payload = analytics.dashboard_payload()
    demo_rows = Transaction.query.filter_by(is_demo=True).count()
    payload["demo"] = {
        "enabled": demo_rows > 0,
        "rows": demo_rows,
        "note": (
            "Dashboard includes a fraud-enriched sample of PaySim holdout transactions "
            "for demonstration. Metrics are not production fraud rates."
        ),
    }
    try:
        info = current_app.extensions["ml_service"].info()
        payload["model"] = {
            "name": info["name"],
            "version": info["version"],
            "threshold": info["threshold"],
            "metrics": info["metrics"],
            "trained_at": info["trained_at"],
        }
    except ModelNotReady:
        payload["model"] = None
    return ok(payload)


@api_bp.get("/analytics")
@api_login_required
def analytics_data():
    try:
        days = int(request.args.get("days", 30))
    except ValueError:
        days = 30
    payload = {
        "summary": analytics.summary(),
        "daily": analytics.daily_trends(days),
        "monthly": analytics.monthly_trends(12),
        "types": analytics.type_distribution(),
        "risk": analytics.risk_distribution(),
        "alerts": analytics.open_alerts(6),
        "recent": analytics.recent_transactions(10),
        "generated_at": utcnow().isoformat(),
    }
    return ok(payload)


@api_bp.get("/monitoring/live")
@api_login_required
def live_feed():
    try:
        since_id = int(request.args.get("since_id", 0))
    except ValueError:
        since_id = 0
    base = Transaction.query.options(
        joinedload(Transaction.prediction), joinedload(Transaction.alert)
    )
    if since_id > 0:
        rows = base.filter(Transaction.id > since_id).order_by(Transaction.id.asc()).limit(25).all()
    else:
        rows = base.order_by(Transaction.id.desc()).limit(25).all()[::-1]
    latest_id = max((tx.id for tx in rows), default=since_id)
    return ok(
        [tx.to_dict() for tx in rows],
        latest_id=latest_id,
        server_time=utcnow().isoformat(),
    )


# --------------------------------------------------------------------------- #
# Alerts
# --------------------------------------------------------------------------- #
@api_bp.get("/alerts")
@api_login_required
def list_alerts():
    query = FraudAlert.query.options(
        joinedload(FraudAlert.transaction).joinedload(Transaction.prediction)
    )
    status = request.args.get("status", "all")
    if status in {"open", "acknowledged", "resolved"}:
        query = query.filter(FraudAlert.status == status)
    severity = request.args.get("severity")
    if severity in {"critical", "high", "medium"}:
        query = query.filter(FraudAlert.severity == severity)
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(100, max(5, int(request.args.get("per_page", 20))))
    except ValueError:
        return fail("Invalid pagination parameters.", 422, "validation_error")
    pagination = query.order_by(FraudAlert.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    return ok(
        [alert.to_dict() for alert in pagination.items],
        page=page,
        per_page=per_page,
        total=pagination.total,
        pages=pagination.pages,
    )


def _alert_action(alert_id: int, new_status: str):
    alert = db.session.get(FraudAlert, alert_id)
    if not alert:
        return fail("Alert not found.", 404, "not_found")
    if alert.status == "resolved":
        return fail("This alert is already resolved.", 409, "already_resolved")
    alert.status = new_status
    if new_status == "acknowledged":
        alert.acknowledged_at = utcnow()
        alert.acknowledged_by = current_user.id
    else:
        alert.resolved_at = utcnow()
        if not alert.acknowledged_at:
            alert.acknowledged_at = utcnow()
            alert.acknowledged_by = current_user.id
    audit(
        f"alert.{new_status}",
        "fraud_alert",
        alert.id,
        {"transaction_id": alert.transaction_id},
        commit=False,
    )
    db.session.commit()
    return ok({"alert": alert.to_dict()})


@api_bp.post("/alerts/<int:alert_id>/acknowledge")
@api_login_required
def acknowledge_alert(alert_id: int):
    return _alert_action(alert_id, "acknowledged")


@api_bp.post("/alerts/<int:alert_id>/resolve")
@api_login_required
def resolve_alert(alert_id: int):
    return _alert_action(alert_id, "resolved")


# --------------------------------------------------------------------------- #
# Model & profile
# --------------------------------------------------------------------------- #
@api_bp.get("/model/performance")
@api_login_required
def model_performance():
    ml = current_app.extensions["ml_service"]
    try:
        info = ml.info()
    except ModelNotReady as exc:
        return fail(str(exc), 503, "model_unavailable")
    plots = {}
    plot_dir = current_app.config["PLOTS_DIR"]
    for name in [
        "model_comparison",
        "confusion_matrices",
        "roc_pr_curves",
        "threshold_analysis",
        "feature_importance",
        "calibration",
    ]:
        path = plot_dir / f"{name}.png"
        plots[name] = (
            f"/static/plots/{name}.png?v={info['version']}" if path.exists() else None
        )
    db_records = analytics.model_performance()
    return ok({"model": info, "plots": plots, "history": db_records})


@api_bp.patch("/me")
@api_login_required
def update_profile():
    payload = request.get_json(silent=True) or {}
    fields: dict[str, str] = {}
    name = payload.get("name", current_user.name)
    name = str(name).strip()
    if len(name) < 2 or len(name) > 80:
        fields["name"] = "Use 2-80 characters."

    prefs = payload.get("preferences") or {}
    threshold = prefs.get("alert_threshold", current_user.alert_threshold)
    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        fields["alert_threshold"] = "Enter a number between 0 and 1."
        threshold = current_user.alert_threshold
    if not 0 <= threshold <= 1:
        fields["alert_threshold"] = "Enter a number between 0 and 1."

    timezone = str(prefs.get("timezone", current_user.timezone)).strip()[:64]
    if fields:
        return fail("Please correct the highlighted fields.", 422, "validation_error", fields)

    current_user.name = name
    current_user.email_alerts = bool(prefs.get("email_alerts", current_user.email_alerts))
    current_user.alert_threshold = threshold
    current_user.timezone = timezone or "UTC"
    audit("profile.updated", "user", current_user.id, {"fields": sorted(payload.keys())}, commit=False)
    db.session.commit()
    return ok({"user": current_user.to_dict()})


@api_bp.post("/demo/replay")
@api_login_required
def demo_replay():
    payload = request.get_json(silent=True) or {}
    try:
        count = max(1, min(5, int(payload.get("count", 1))))
    except (TypeError, ValueError):
        count = 1
    try:
        transactions = [replay_transaction(current_user) for _ in range(count)]
    except ModelNotReady as exc:
        return fail(str(exc), 503, "model_unavailable")
    except ValidationError as exc:
        return fail(exc.message, 422, "validation_error", exc.fields)
    return ok([tx.to_dict() for tx in transactions], status=201)


@api_bp.get("/health")
def health():
    try:
        db.session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    ml = current_app.extensions["ml_service"]
    try:
        ml.load()
        model_ok = True
        version = ml.bundle.get("version")
    except ModelNotReady:
        model_ok = False
        version = None
    status = 200 if db_ok and model_ok else 503
    return (
        ok(
            {
                "status": "healthy" if status == 200 else "degraded",
                "database": db_ok,
                "model": model_ok,
                "model_version": version,
                "time": utcnow().isoformat(),
            }
        )[0],
        status,
    )

"""Server-rendered page shells. Data is loaded through the JSON API."""
from __future__ import annotations

from flask import Blueprint, redirect, render_template, url_for
from flask_login import current_user, login_required

pages_bp = Blueprint("pages", __name__)


@pages_bp.get("/")
def index():
    return redirect(url_for("pages.dashboard" if current_user.is_authenticated else "pages.login"))


@pages_bp.get("/login")
def login():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard"))
    return render_template("login.html", page_title="Sign in", auth_page=True)


@pages_bp.get("/register")
def register():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard"))
    return render_template("register.html", page_title="Create account", auth_page=True)


@pages_bp.get("/dashboard")
@login_required
def dashboard():
    return render_template(
        "dashboard.html",
        active_page="dashboard",
        page_title="Risk overview",
        page_subtitle="Real-time payment monitoring and fraud intelligence",
    )


@pages_bp.get("/detect")
@login_required
def detect():
    return render_template(
        "detect.html",
        active_page="detect",
        page_title="Fraud detection",
        page_subtitle="Score a payment with the live model before authorisation",
    )


@pages_bp.get("/transactions")
@login_required
def transactions():
    return render_template(
        "transactions.html",
        active_page="transactions",
        page_title="Transaction history",
        page_subtitle="Search, filter and review every scored payment",
    )


@pages_bp.get("/monitoring")
@login_required
def monitoring():
    return render_template(
        "monitoring.html",
        active_page="monitoring",
        page_title="Live monitoring",
        page_subtitle="Watch payments stream in and triage emerging risk",
    )


@pages_bp.get("/alerts")
@login_required
def alerts():
    return render_template(
        "alerts.html",
        active_page="alerts",
        page_title="Fraud alerts",
        page_subtitle="Prioritised model alerts awaiting analyst review",
    )


@pages_bp.get("/analytics")
@login_required
def analytics():
    return render_template(
        "analytics.html",
        active_page="analytics",
        page_title="Fraud analytics",
        page_subtitle="Trends, typologies and portfolio risk distribution",
    )


@pages_bp.get("/model-performance")
@login_required
def model_performance():
    return render_template(
        "model.html",
        active_page="model",
        page_title="Model performance",
        page_subtitle="Offline evaluation, comparison and deployment metadata",
    )


@pages_bp.get("/settings")
@login_required
def settings():
    return render_template(
        "settings.html",
        active_page="settings",
        page_title="Profile & settings",
        page_subtitle="Account details, security and alert preferences",
    )

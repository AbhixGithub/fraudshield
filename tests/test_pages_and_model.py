"""Page routing, security headers and model metadata tests."""
from __future__ import annotations

import pytest

from conftest import login

PAGES = {
    "/dashboard": "Risk overview",
    "/detect": "Fraud detection",
    "/transactions": "Transaction history",
    "/monitoring": "Live monitoring",
    "/alerts": "Fraud alerts",
    "/analytics": "Fraud analytics",
    "/model-performance": "Model performance",
    "/settings": "Account details",
}


@pytest.mark.parametrize("path", list(PAGES))
def test_pages_require_login(client, path):
    response = client.get(path)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


@pytest.mark.parametrize("path,marker", list(PAGES.items()))
def test_pages_render_for_analyst(client, analyst, path, marker):
    login(client, analyst["email"], analyst["password"])
    response = client.get(path)
    assert response.status_code == 200
    assert marker in response.get_data(as_text=True)


def test_security_headers(client):
    response = client.get("/login")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["database"] is True
    assert data["model"] is True
    assert data["status"] == "healthy"


def test_model_performance_exposes_metadata_and_inr_context(client, analyst):
    login(client, analyst["email"], analyst["password"])
    response = client.get("/api/model/performance")
    assert response.status_code == 200
    data = response.get_json()["data"]
    model = data["model"]
    assert model["model_key"] == "xgboost"
    assert model["dataset"]["split_counts"]["test"]["fraud"] > 0
    assert model["split"]["test_rows"] > 0
    assert model["confusion_matrix"]["tp"] > 0
    assert data["plots"]["roc_pr_curves"].startswith("/static/plots/")
    assert isinstance(data["history"]["evaluations"], list)


def test_analytics_reports_inr_currency(client, analyst):
    login(client, analyst["email"], analyst["password"])
    response = client.get("/api/analytics?days=30")
    assert response.status_code == 200
    summary = response.get_json()["data"]["summary"]
    assert summary["currency"] == "INR"
    assert set(("daily", "monthly", "types", "risk")).issubset(response.get_json()["data"])


def test_api_404_returns_json(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "not_found"


def test_page_404_returns_html(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert "Page not found" in response.get_data(as_text=True)

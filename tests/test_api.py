"""
Unit and integration tests for FastAPI endpoints in src/api/main.py.
"""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app


@pytest.fixture(scope="module")
def client():
    """Create a re-usable FastAPI TestClient instance."""
    with TestClient(app) as test_client:
        yield test_client


def test_health_check(client):
    """Test /health endpoint returns 200 and expected status fields."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database_status"] in ("connected", "offline_fallback")
    assert data["model_service_ready"] is True
    assert data["version"] == "1.0.0"
    assert "timestamp" in data


def test_get_daily_kpis_default(client):
    """Test /kpis/daily endpoint returns daily taxi metrics."""
    response = client.get("/kpis/daily?limit=10")
    assert response.status_code == 200
    payload = response.json()
    assert "total_records" in payload
    assert "data" in payload
    assert payload["total_records"] <= 10
    assert len(payload["data"]) > 0

    first_item = payload["data"][0]
    assert "trip_date" in first_item
    assert "total_trips" in first_item
    assert first_item["total_trips"] > 0
    assert "total_revenue" in first_item
    assert "avg_fare_per_trip" in first_item


def test_get_daily_kpis_date_filter(client):
    """Test /kpis/daily filtering by date range."""
    response = client.get("/kpis/daily?start_date=2024-01-01&end_date=2024-01-10&limit=50")
    assert response.status_code == 200
    payload = response.json()
    for row in payload["data"]:
        assert "2024-01-01" <= row["trip_date"] <= "2024-01-10"


def test_get_demand_forecast_baseline(client):
    """Test /forecast endpoint with baseline model."""
    response = client.get("/forecast?model_type=baseline&days_ahead=7")
    assert response.status_code == 200
    payload = response.json()
    assert payload["model_name"] == "baseline"
    assert payload["total_days"] == 7
    assert len(payload["forecast"]) == 7

    for item in payload["forecast"]:
        assert "trip_date" in item
        assert item["predicted_trips"] > 0
        assert item["lower_bound"] <= item["predicted_trips"] <= item["upper_bound"]


def test_get_demand_forecast_invalid_params(client):
    """Test /forecast endpoint validation on out-of-range days_ahead."""
    response = client.get("/forecast?days_ahead=100")
    assert response.status_code == 422  # Validation error (le=60)


def test_get_detected_anomalies(client):
    """Test /anomalies endpoint returns flagged anomalous dates."""
    response = client.get("/anomalies?min_severity=0.1&limit=20")
    assert response.status_code == 200
    payload = response.json()
    assert "total_anomalies" in payload
    assert "anomalies" in payload
    assert isinstance(payload["anomalies"], list)

    if payload["anomalies"]:
        first = payload["anomalies"][0]
        assert "trip_date" in first
        assert "actual_trips" in first
        assert "expected_trips" in first
        assert "severity_score" in first
        assert first["severity_score"] >= 0.1


def test_get_rca_analysis_valid_date(client):
    """Test /rca/{incident_date} with a known anomaly date."""
    response = client.get("/rca/2024-09-19?baseline_type=rolling_4w")
    assert response.status_code == 200
    payload = response.json()

    assert payload["incident_date"] == "2024-09-19"
    assert payload["baseline_type"] == "rolling_4w"
    assert "city_metrics" in payload
    assert "dimension_concentration" in payload
    assert len(payload["dimension_concentration"]) > 0
    assert "top_drivers_by_dimension" in payload
    assert "operational_recommendations" in payload
    assert isinstance(payload["operational_recommendations"], list)
    assert len(payload["operational_recommendations"]) > 0


def test_get_rca_markdown_report(client):
    """Test /rca/{incident_date}/markdown returns valid Markdown content."""
    response = client.get("/rca/2024-09-19/markdown?baseline_type=rolling_4w")
    assert response.status_code == 200
    assert "text/markdown" in response.headers.get("content-type", "")
    content = response.text
    assert "# NYC Taxi Demand Anomaly - Root-Cause Incident Report" in content
    assert "2024-09-19" in content
    assert "Executive Summary" in content


def test_get_rca_invalid_date(client):
    """Test /rca/{incident_date} returns 404 on out-of-range date."""
    response = client.get("/rca/1990-01-01")
    assert response.status_code == 404
    payload = response.json()
    assert "detail" in payload

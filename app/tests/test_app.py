"""
Automated Pytest suite for the Flask Health Dashboard application.

Covers:
  1. Homepage availability (GET /)
  2. Health endpoint JSON payload (GET /health)
  3. Prometheus metrics exposition (GET /metrics)
  4. Simulated HTTP 500 error endpoint (GET /simulate-error)
"""

import pytest

from app import create_app


@pytest.fixture()
def client(tmp_path):
    """Provide an isolated Flask test client with testing mode enabled."""
    test_app = create_app(
        {
            "TESTING": True,
            "DATA_DIR": str(tmp_path),
            "PROMETHEUS_URL": "http://127.0.0.1:1",
        }
    )
    with test_app.test_client() as test_client:
        yield test_client


def test_homepage_availability(client):
    """Homepage should return HTTP 200 and render key dashboard details."""
    response = client.get("/")
    assert response.status_code == 200

    html = response.get_data(as_text=True)
    assert "InfraPulse" in html
    assert "Infrastructure" in html
    assert "Containers" in html
    assert 'data-page="application"' in html


def test_health_endpoint_response(client):
    """Health endpoint should return HTTP 200 JSON with status and uptime."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.is_json

    payload = response.get_json()
    assert payload["status"] == "Online"
    assert payload["health_status"] == "healthy"
    assert "uptime_seconds" in payload
    assert isinstance(payload["uptime_seconds"], (int, float))
    assert payload["uptime_seconds"] >= 0
    assert "uptime_formatted" in payload
    assert "server_timestamp" in payload
    assert payload["total_requests"] >= 1


def test_prometheus_metrics_availability(client):
    """Metrics endpoint should expose Prometheus metrics after requests."""
    # Trigger a request first so request counters/histograms have samples
    client.get("/health")

    response = client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.content_type

    body = response.get_data(as_text=True)
    assert "app_requests_total" in body
    assert "app_request_latency_seconds" in body
    assert "app_uptime_seconds" in body
    assert "app_health_status" in body


def test_simulated_error_endpoint(client):
    """Simulated error endpoint should return HTTP 500 JSON payload."""
    response = client.get("/simulate-error")
    assert response.status_code == 500
    assert response.is_json

    payload = response.get_json()
    assert payload["status"] == "error"
    assert payload["http_status"] == 500
    assert "Simulated Internal Server Error" in payload["message"]

    # Verify the error is also reflected in Prometheus error metrics
    metrics_response = client.get("/metrics")
    metrics_body = metrics_response.get_data(as_text=True)
    assert "app_errors_total" in metrics_body
    assert 'http_status="500"' in metrics_body

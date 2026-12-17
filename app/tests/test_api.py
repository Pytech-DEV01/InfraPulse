import base64
import json
import time
from unittest.mock import patch

import pytest

from app import create_app
from app.routes.api import (
    WINDOWS_CPU,
    WINDOWS_DISK,
    WINDOWS_MEMORY,
    WINDOWS_UPTIME,
)
from app.services.jenkins import JenkinsClient


@pytest.fixture()
def client(tmp_path):
    test_app = create_app(
        {
            "TESTING": True,
            "DATA_DIR": str(tmp_path),
            "PROMETHEUS_URL": "http://127.0.0.1:1",
        }
    )
    with test_app.test_client() as test_client:
        yield test_client


def _vector(value, labels=None):
    return [{"metric": labels or {}, "value": [time.time(), str(value)]}]


class OverviewPrometheus:
    def query(self, expression):
        fixed_values = {
            WINDOWS_CPU: 42.5,
            WINDOWS_MEMORY: 61.0,
            WINDOWS_DISK: 73.0,
            "sum(rate(windows_net_bytes_received_total[5m]))": 2048,
            "sum(rate(windows_net_bytes_sent_total[5m]))": 1024,
            WINDOWS_UPTIME: 86400,
            "sum(rate(app_requests_total[5m]))": 2.0,
            "sum(rate(app_errors_total[5m]))": 0.1,
            "sum(rate(app_request_latency_seconds_sum[5m]))": 0.08,
            "sum(rate(app_request_latency_seconds_count[5m]))": 2.0,
            "sum(app_requests_total)": 120,
        }
        if expression in fixed_values:
            return _vector(fixed_values[expression])
        if expression.startswith("up{job="):
            job = expression.split('"')[1]
            return _vector(0 if job == "windows-exporter" else 1, {"job": job})
        return []

    def query_range(self, _expression, _start, _end, _step):
        del _expression, _start, _end, _step
        return []


def test_settings_are_validated_and_persisted(client):
    initial = client.get("/api/settings").get_json()["settings"]
    assert initial["cpu_threshold"] == 85

    invalid = client.post(
        "/api/settings", json={"cpu_threshold": 101}
    )
    assert invalid.status_code == 400

    saved = client.post(
        "/api/settings", json={"cpu_threshold": 72, "refresh_seconds": 45}
    )
    assert saved.status_code == 200
    assert saved.get_json()["settings"]["cpu_threshold"] == 72
    assert saved.get_json()["settings"]["refresh_seconds"] == 45


def test_monitoring_api_reports_unavailable_sources_without_fabricating_values(client):
    response = client.get("/api/infrastructure")
    assert response.status_code == 503
    assert response.get_json()["status"] == "unavailable"

    invalid_range = client.get("/api/infrastructure?range=7d")
    assert invalid_range.status_code == 400
    assert "range must be one of" in invalid_range.get_json()["error"]


def test_infrastructure_uses_windows_exporter_cpu_and_boot_time_metrics(client):
    class WindowsExporterPrometheus:
        def __init__(self):
            self.expressions = []

        def query(self, expression):
            self.expressions.append(expression)
            if "windows_cpu_time_seconds_total" in expression:
                return _vector(37.5)
            if expression == WINDOWS_UPTIME:
                return _vector(7200)
            return []

        def query_range(self, _expression, _start, _end, _step):
            del _expression, _start, _end, _step
            return []

    prometheus = WindowsExporterPrometheus()
    with patch("app.routes.api._prometheus", return_value=prometheus):
        response = client.get("/api/infrastructure?range=15m")

    assert response.status_code == 200
    summary = response.get_json()["summary"]
    assert summary["cpu_percent"] == 37.5
    assert summary["uptime_seconds"] == 7200
    assert any("windows_cpu_time_seconds_total" in query for query in prometheus.expressions)
    assert WINDOWS_UPTIME in prometheus.expressions


def test_range_api_omits_prometheus_nan_and_infinite_samples(client):
    class NonFinitePrometheus:
        def query(self, _expression):
            del _expression
            return []

        def query_range(self, _expression, _start, _end, _step):
            del _expression, _start, _end, _step
            return [
                {
                    "metric": {},
                    "values": [
                        [time.time(), "NaN"],
                        [time.time(), "+Inf"],
                        [time.time(), "12.5"],
                    ],
                }
            ]

    with patch("app.routes.api._prometheus", return_value=NonFinitePrometheus()):
        response = client.get("/api/infrastructure?range=15m")

    assert response.status_code == 200
    points = response.get_json()["series"]["cpu"][0]["points"]
    assert len(points) == 1
    assert points[0]["value"] == 12.5


def test_overview_returns_real_source_values_and_explicit_target_status(client):
    with patch("app.routes.api._prometheus", return_value=OverviewPrometheus()):
        response = client.get("/api/overview?range=1h")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["infrastructure"]["cpu_percent"] == 42.5
    assert payload["infrastructure"]["memory_percent"] == 61.0
    assert payload["sources"]["windows_exporter"] == "down"
    assert payload["sources"]["jenkins"] == "unconfigured"


def test_threshold_alerts_can_be_acknowledged_and_persisted(client):
    client.post("/api/settings", json={"cpu_threshold": 40})
    with patch("app.routes.api._prometheus", return_value=OverviewPrometheus()):
        alerts = client.get("/api/alerts").get_json()["items"]
        cpu_alert = next(item for item in alerts if item["title"] == "High CPU utilization")
        acknowledgement = client.post(
            f"/api/alerts/{cpu_alert['id']}/acknowledge"
        )
        history = client.get("/api/alerts").get_json()["history"]

    assert acknowledgement.status_code == 200
    persisted = next(item for item in history if item["id"] == cpu_alert["id"])
    assert persisted["status"] == "active"
    assert persisted["acknowledged"] is True
    assert persisted["acknowledged_at"] is not None


def test_jenkins_without_credentials_is_explicitly_unconfigured(client):
    response = client.get("/api/cicd")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["configured"] is False
    assert payload["status"] == "unconfigured"
    assert payload["builds"] == []


def test_jenkins_uses_server_side_token_and_returns_build_and_stage_data():
    class JenkinsResponse:
        def __init__(self, payload):
            self.payload = json.dumps(payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc_value, _traceback):
            del _exc_type, _exc_value, _traceback
            return False

        def read(self):
            return self.payload

    requests = []

    def fake_urlopen(request, timeout):
        assert timeout == 2
        requests.append(request)
        if "wfapi/describe" in request.full_url:
            return JenkinsResponse(
                {"stages": [{"name": "Deploy", "status": "SUCCESS", "durationMillis": 1200}]}
            )
        return JenkinsResponse(
            {
                "jobs": [
                    {
                        "name": "deploy",
                        "color": "blue",
                        "builds": [
                            {
                                "number": 12,
                                "result": "SUCCESS",
                                "timestamp": 1797480000000,
                                "duration": 2500,
                                "url": "https://jenkins.example/job/deploy/12/",
                            }
                        ],
                    }
                ]
            }
        )

    client = JenkinsClient(
        "https://jenkins.example", "infra-user", "secret-api-token", timeout=2
    )
    with patch("app.services.jenkins.urlopen", side_effect=fake_urlopen):
        result = client.dashboard()

    expected_auth = "Basic " + base64.b64encode(
        b"infra-user:secret-api-token"
    ).decode("ascii")
    assert result["status"] == "available"
    assert result["builds"][0]["result"] == "SUCCESS"
    assert result["stages"][0]["name"] == "Deploy"
    assert all(request.get_header("Authorization") == expected_auth for request in requests)
    assert "secret-api-token" not in json.dumps(result)


def test_log_filters_validate_severity_and_return_real_request_events(client):
    client.get("/health")
    response = client.get("/api/logs?severity=INFO&limit=10")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["source"] == "flask-app request events"
    assert any("/health" in item["message"] for item in payload["items"])

    invalid = client.get("/api/logs?severity=DEBUG")
    assert invalid.status_code == 400


def test_container_metrics_are_read_only_and_include_only_observed_fields(client):
    class ContainerPrometheus:
        def query(self, expression):
            now = time.time()
            if expression == 'up{job="cadvisor"}':
                return _vector(1, {"job": "cadvisor"})
            if expression == 'container_last_seen{id!=""}':
                return _vector(now, {"name": "sample-container", "id": "abc123"})
            if expression == 'container_memory_working_set_bytes{id!=""}':
                return _vector(2048, {"name": "sample-container", "id": "abc123"})
            if expression.startswith("sum by (id) (rate(container_cpu_usage_seconds_total"):
                return _vector(0.25, {"name": "sample-container", "id": "abc123"})
            if expression == 'container_start_time_seconds{id!=""}':
                return _vector(now - 120, {"name": "sample-container", "id": "abc123"})
            return []

        def query_range(self, _expression, _start, _end, _step):
            del _expression, _start, _end, _step
            return []

    with patch("app.routes.api._prometheus", return_value=ContainerPrometheus()):
        response = client.get("/api/containers")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["items"][0]["name"] == "sample-container"
    assert payload["items"][0]["status"] == "running"
    assert payload["items"][0]["memory_bytes"] == 2048.0
    assert payload["items"][0]["restart_count_available"] is False
    assert payload["capabilities"]["management"] is False
    assert payload["capabilities"]["logs"] is False


def test_report_format_and_kind_are_allowlisted(client):
    response = client.get("/api/reports?kind=unrestricted&format=csv")
    assert response.status_code == 400

    response = client.get("/api/reports?kind=application&format=xml")
    assert response.status_code == 400

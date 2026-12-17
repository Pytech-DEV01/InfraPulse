import csv
import hashlib
import io
import json
import math
import re
import time
from datetime import datetime, timezone
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request

from ..services.jenkins import JenkinsClient, JenkinsError
from ..services.logs import search_logs
from ..services.prometheus import MonitoringError, PrometheusClient
from ..services.state import (
    acknowledge_alert,
    get_acknowledgements,
    get_incident_history,
    get_settings,
    save_settings,
    sync_incidents,
)


api = Blueprint("api", __name__, url_prefix="/api")
TIME_RANGES = {
    "15m": (900, 15),
    "1h": (3600, 60),
    "6h": (21600, 300),
    "24h": (86400, 600),
}
WINDOWS_CPU = (
    '100 * (1 - avg(rate(windows_cpu_time_seconds_total{mode="idle"}[1m])))'
)
WINDOWS_UPTIME = "time() - windows_system_boot_time_timestamp"
WINDOWS_MEMORY = (
    "100 * (1 - windows_memory_available_bytes / "
    "(windows_memory_physical_total_bytes or windows_cs_physical_memory_bytes))"
)
WINDOWS_DISK = (
    'max(100 * (1 - windows_logical_disk_free_bytes{volume!=""} / '
    'windows_logical_disk_size_bytes{volume!=""}))'
)
WINDOWS_RX = "sum(rate(windows_net_bytes_received_total[5m]))"
WINDOWS_TX = "sum(rate(windows_net_bytes_sent_total[5m]))"
APP_REQUEST_RATE = "sum(rate(app_requests_total[5m]))"
APP_ERROR_RATE = "sum(rate(app_errors_total[5m]))"


def _prometheus() -> PrometheusClient:
    return PrometheusClient(
        current_app.config["PROMETHEUS_URL"],
        current_app.config["PROMETHEUS_TIMEOUT"],
    )


def _jenkins() -> JenkinsClient:
    return JenkinsClient(
        current_app.config["JENKINS_URL"],
        current_app.config["JENKINS_USER"],
        current_app.config["JENKINS_API_TOKEN"],
        current_app.config["JENKINS_TIMEOUT"],
    )


def _jenkins_data() -> dict[str, Any]:
    try:
        return _jenkins().dashboard()
    except JenkinsError as exc:
        return {
            "status": "unavailable",
            "configured": True,
            "message": str(exc),
            "jobs": [],
            "builds": [],
            "stages": [],
            "counts": {"success": 0, "failure": 0, "other": 0},
            "latest_deployment": None,
        }


def _sample_value(result: list[dict[str, Any]]) -> float | None:
    if not result:
        return None
    try:
        value = float(result[0]["value"][1])
        return value if math.isfinite(value) else None
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _instant(client: PrometheusClient, expression: str) -> float | None:
    return _sample_value(client.query(expression))


def _target(client: PrometheusClient, job: str) -> dict[str, Any]:
    result = client.query(f'up{{job="{job}"}}')
    value = _sample_value(result)
    if value is None:
        state = "unknown"
    else:
        state = "up" if value == 1 else "down"
    return {"job": job, "state": state, "available": value == 1}


def _range_series(
    client: PrometheusClient, expression: str, selected_range: str
) -> list[dict[str, Any]]:
    duration, step = TIME_RANGES[selected_range]
    results = client.query_range(
        expression, time.time() - duration, time.time(), step
    )
    series = []
    for result in results:
        labels = {
            key: value
            for key, value in result.get("metric", {}).items()
            if key != "__name__"
        }
        points = []
        for timestamp, raw_value in result.get("values", []):
            try:
                point = {"timestamp": float(timestamp), "value": float(raw_value)}
            except (TypeError, ValueError):
                continue
            if math.isfinite(point["timestamp"]) and math.isfinite(point["value"]):
                points.append(point)
        series.append({"labels": labels, "points": points})
    return series


def _infrastructure_summary(client: PrometheusClient) -> dict[str, Any]:
    return {
        "cpu_percent": _instant(client, WINDOWS_CPU),
        "memory_percent": _instant(client, WINDOWS_MEMORY),
        "disk_percent": _instant(client, WINDOWS_DISK),
        "network_received_bytes_per_second": _instant(client, WINDOWS_RX),
        "network_sent_bytes_per_second": _instant(client, WINDOWS_TX),
        "uptime_seconds": _instant(client, WINDOWS_UPTIME),
        "source": "windows-exporter",
    }


def _application_summary(client: PrometheusClient) -> dict[str, Any]:
    request_rate = _instant(client, APP_REQUEST_RATE)
    error_rate = _instant(client, APP_ERROR_RATE)
    error_percent = (
        100 * error_rate / request_rate
        if error_rate is not None and request_rate not in (None, 0)
        else None
    )
    latency_sum = _instant(
        client, "sum(rate(app_request_latency_seconds_sum[5m]))"
    )
    latency_count = _instant(
        client, "sum(rate(app_request_latency_seconds_count[5m]))"
    )
    average_latency = (
        latency_sum / latency_count
        if latency_sum is not None and latency_count not in (None, 0)
        else None
    )
    return {
        "total_requests": _instant(client, "sum(app_requests_total)"),
        "requests_per_second": request_rate,
        "average_latency_seconds": average_latency,
        "error_rate_percent": error_percent,
        "availability": _target(client, "flask-app"),
        "status_codes": client.query(
            "sum by (http_status) (rate(app_requests_total[5m]))"
        ),
        "source": "flask-app",
    }


def _container_summary(client: PrometheusClient) -> list[dict[str, Any]]:
    expressions = {
        "seen": 'container_last_seen{id!=""}',
        "memory": 'container_memory_working_set_bytes{id!=""}',
        "cpu": (
            'sum by (id) (rate(container_cpu_usage_seconds_total{id!=""}[5m]))'
        ),
        "start": 'container_start_time_seconds{id!=""}',
    }
    results = {key: client.query(expr) for key, expr in expressions.items()}
    containers: dict[str, dict[str, Any]] = {}

    def item_for(labels: dict[str, str]) -> dict[str, Any] | None:
        resource_id = labels.get("id")
        if not resource_id or resource_id == "/":
            return None
        return containers.setdefault(
            resource_id,
            {
                "id": resource_id,
                "name": (
                    labels.get("name")
                    or labels.get("container")
                    or resource_id.rstrip("/").rsplit("/", 1)[-1]
                ),
                "resource_kind": (
                    "container"
                    if labels.get("name") or labels.get("container")
                    else "cgroup"
                ),
                "status": "unknown",
                "cpu_cores": None,
                "memory_bytes": None,
                "uptime_seconds": None,
                "restart_count": None,
                "restart_count_available": False,
            },
        )

    for result in results["seen"]:
        container = item_for(result.get("metric", {}))
        value = _sample_value([result])
        if container is not None and value is not None:
            container["status"] = (
                "running" if time.time() - value <= 120 else "stale"
            )
    for result in results["memory"]:
        container = item_for(result.get("metric", {}))
        value = _sample_value([result])
        if container is not None:
            container["memory_bytes"] = value
    for result in results["cpu"]:
        container = item_for(result.get("metric", {}))
        value = _sample_value([result])
        if container is not None:
            container["cpu_cores"] = value
    for result in results["start"]:
        container = item_for(result.get("metric", {}))
        value = _sample_value([result])
        if container is not None and value is not None:
            container["uptime_seconds"] = max(0.0, time.time() - value)

    resource_ids = list(containers)
    leaf_ids = {
        resource_id
        for resource_id in resource_ids
        if not any(
            candidate.startswith(f"{resource_id.rstrip('/')}/")
            for candidate in resource_ids
            if candidate != resource_id
        )
    }
    return sorted(
        (containers[resource_id] for resource_id in leaf_ids),
        key=lambda item: item["name"].lower(),
    )


def _validated_range() -> str:
    selected_range = request.args.get("range", "1h")
    if selected_range not in TIME_RANGES:
        raise ValueError("range must be one of: 15m, 1h, 6h, 24h")
    return selected_range


def _alert_id(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def _active_alerts(
    infrastructure: dict[str, Any],
    application: dict[str, Any],
    containers: list[dict[str, Any]],
    targets: list[dict[str, Any]],
    thresholds: dict[str, int | float],
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []

    def add(
        key: str, title: str, severity: str, description: str, source: str
    ) -> None:
        alerts.append(
            {
                "id": _alert_id(key),
                "title": title,
                "severity": severity,
                "description": description,
                "source": source,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "acknowledged": False,
                "acknowledged_at": None,
                "status": "active",
            }
        )

    threshold_metrics = (
        ("cpu_percent", "cpu_threshold", "CPU", "windows-exporter"),
        ("memory_percent", "memory_threshold", "Memory", "windows-exporter"),
        ("disk_percent", "disk_threshold", "Disk", "windows-exporter"),
    )
    for metric, threshold_key, label, source in threshold_metrics:
        value = infrastructure.get(metric)
        threshold = thresholds[threshold_key]
        if value is not None and value >= threshold:
            add(
                f"host-{label.lower()}",
                f"High {label} utilization",
                "critical" if value >= min(100, threshold + 10) else "warning",
                f"{label} utilization is {value:.1f}% (threshold {threshold:.1f}%).",
                source,
            )

    error_rate = application.get("error_rate_percent")
    error_threshold = thresholds["error_rate_threshold"]
    if error_rate is not None and error_rate >= error_threshold:
        add(
            "application-error-rate",
            "Application error rate is high",
            "critical" if error_rate >= min(100, error_threshold * 2) else "warning",
            (
                f"HTTP 5xx error rate is {error_rate:.1f}% "
                f"(threshold {error_threshold:.1f}%)."
            ),
            "flask-app",
        )

    app_target = next((target for target in targets if target["job"] == "flask-app"), None)
    if app_target and app_target["state"] == "down":
        add(
            "application-unavailable",
            "Application target is unavailable",
            "critical",
            "Prometheus cannot scrape the Flask application target.",
            "flask-app",
        )

    cadvisor = next((target for target in targets if target["job"] == "cadvisor"), None)
    if cadvisor and cadvisor["state"] == "down":
        add(
            "container-monitoring-unavailable",
            "Container monitoring is unavailable",
            "critical",
            "Prometheus cannot scrape cAdvisor; container state is unknown.",
            "cadvisor",
        )
    elif cadvisor and cadvisor["available"]:
        for container in containers:
            if container["status"] == "stale":
                resource_label = (
                    "Container"
                    if container["resource_kind"] == "container"
                    else "Resource group"
                )
                add(
                    f"container-stale:{container['id']}",
                    f"{resource_label} {container['name']} is stale",
                    "warning",
                    f"cAdvisor has not reported this {resource_label.lower()} in the last two minutes.",
                    "cadvisor",
                )
    return alerts


def _current_alerts() -> list[dict[str, Any]]:
    client = _prometheus()
    infrastructure = _infrastructure_summary(client)
    application = _application_summary(client)
    containers = _container_summary(client)
    targets = [
        _target(client, job)
        for job in ("flask-app", "cadvisor", "windows-exporter", "prometheus")
    ]
    settings = get_settings(
        current_app.config["DATABASE_PATH"], current_app.config["DEFAULT_SETTINGS"]
    )
    alerts = _active_alerts(
        infrastructure, application, containers, targets, settings
    )
    acknowledgements = get_acknowledgements(current_app.config["DATABASE_PATH"])
    for alert in alerts:
        acknowledged_at = acknowledgements.get(alert["id"])
        alert["acknowledged"] = acknowledged_at is not None
        alert["acknowledged_at"] = acknowledged_at
    sync_incidents(current_app.config["DATABASE_PATH"], alerts)
    return alerts


@api.get("/overview")
def overview():
    selected_range = _validated_range()
    client = _prometheus()
    infrastructure = _infrastructure_summary(client)
    application = _application_summary(client)
    containers = _container_summary(client)
    targets = [
        _target(client, job)
        for job in ("flask-app", "cadvisor", "windows-exporter", "prometheus")
    ]
    settings = get_settings(
        current_app.config["DATABASE_PATH"], current_app.config["DEFAULT_SETTINGS"]
    )
    alerts = _active_alerts(
        infrastructure, application, containers, targets, settings
    )
    acknowledgements = get_acknowledgements(current_app.config["DATABASE_PATH"])
    for alert in alerts:
        acknowledged_at = acknowledgements.get(alert["id"])
        alert["acknowledged"] = acknowledged_at is not None
        alert["acknowledged_at"] = acknowledged_at
    sync_incidents(current_app.config["DATABASE_PATH"], alerts)
    jenkins = _jenkins_data()
    return jsonify(
        {
            "status": "ok",
            "range": selected_range,
            "infrastructure": infrastructure,
            "application": application,
            "containers": {
                "active_count": sum(
                    item["status"] == "running" for item in containers
                ),
                "inventory_kind": (
                    "container"
                    if any(item["resource_kind"] == "container" for item in containers)
                    else "cgroup"
                ),
                "items": containers,
            },
            "services": targets,
            "alerts": alerts[:5],
            "active_alert_count": len(alerts),
            "unacknowledged_alert_count": sum(
                not alert["acknowledged"] for alert in alerts
            ),
            "deployments": jenkins.get("builds", [])[:5],
            "sources": {
                "windows_exporter": next(
                    target["state"]
                    for target in targets
                    if target["job"] == "windows-exporter"
                ),
                "jenkins": jenkins["status"],
            },
        }
    )


@api.get("/infrastructure")
def infrastructure():
    selected_range = _validated_range()
    client = _prometheus()
    return jsonify(
        {
            "status": "ok",
            "range": selected_range,
            "summary": _infrastructure_summary(client),
            "series": {
                "cpu": _range_series(client, WINDOWS_CPU, selected_range),
                "memory": _range_series(client, WINDOWS_MEMORY, selected_range),
                "network_received": _range_series(
                    client, WINDOWS_RX, selected_range
                ),
                "network_sent": _range_series(client, WINDOWS_TX, selected_range),
            },
        }
    )


@api.get("/containers")
def containers():
    client = _prometheus()
    items = _container_summary(client)
    names_available = any(item["resource_kind"] == "container" for item in items)
    return jsonify(
        {
            "status": "ok",
            "monitoring": _target(client, "cadvisor"),
            "items": items,
            "capabilities": {
                "metrics": True,
                "management": False,
                "logs": False,
                "inventory_kind": "container" if names_available else "cgroup",
                "names_available": names_available,
                "logs_message": (
                    "This cAdvisor target exposes cgroup identifiers without Docker "
                    "container-name labels. It provides resource metrics, not logs. "
                    "No Docker management socket is exposed to this application."
                ),
            },
        }
    )


@api.get("/application")
def application():
    selected_range = _validated_range()
    client = _prometheus()
    return jsonify(
        {
            "status": "ok",
            "range": selected_range,
            "summary": _application_summary(client),
            "series": {
                "requests": _range_series(
                    client, "sum(rate(app_requests_total[5m]))", selected_range
                ),
                "latency": _range_series(
                    client,
                    (
                        "sum(rate(app_request_latency_seconds_sum[5m])) / "
                        "sum(rate(app_request_latency_seconds_count[5m]))"
                    ),
                    selected_range,
                ),
                "errors": _range_series(
                    client, APP_ERROR_RATE, selected_range
                ),
                "status_codes": _range_series(
                    client,
                    "sum by (http_status) (rate(app_requests_total[5m]))",
                    selected_range,
                ),
            },
        }
    )


@api.get("/cicd")
def cicd():
    data = _jenkins_data()
    if data["status"] == "unavailable":
        return jsonify(data), 503
    return jsonify(data)


@api.get("/alerts")
def alerts():
    items = _current_alerts()
    database_path = current_app.config["DATABASE_PATH"]
    return jsonify(
        {
            "status": "ok",
            "items": items,
            "history": get_incident_history(database_path),
        }
    )


@api.post("/alerts/<alert_id>/acknowledge")
def acknowledge(alert_id: str):
    if not re.fullmatch(r"[a-f0-9]{20}", alert_id):
        return jsonify({"error": "Invalid alert identifier"}), 400
    active = {item["id"] for item in _current_alerts()}
    if alert_id not in active:
        return jsonify({"error": "Alert is no longer active"}), 404
    timestamp = acknowledge_alert(current_app.config["DATABASE_PATH"], alert_id)
    return jsonify(
        {"status": "acknowledged", "alert_id": alert_id, "acknowledged_at": timestamp}
    )


@api.get("/logs")
def logs():
    severity = request.args.get("severity", "").upper()
    if severity and severity not in {"INFO", "WARNING", "ERROR"}:
        return jsonify({"error": "severity must be INFO, WARNING, or ERROR"}), 400
    try:
        limit = int(request.args.get("limit", "200"))
    except ValueError:
        return jsonify({"error": "limit must be an integer"}), 400
    if not 1 <= limit <= 500:
        return jsonify({"error": "limit must be between 1 and 500"}), 400
    try:
        start = _parse_datetime(request.args.get("start"))
        end = _parse_datetime(request.args.get("end"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if start and end and start > end:
        return jsonify({"error": "start must be earlier than or equal to end"}), 400
    items = search_logs(
        request.args.get("q", "")[:200],
        severity,
        start,
        end,
        limit,
    )
    return jsonify(
        {
            "status": "ok",
            "source": "flask-app request events",
            "retention_limit": 1000,
            "items": items,
        }
    )


@api.get("/logs/export.csv")
def export_logs():
    response = logs()
    if not isinstance(response, tuple):
        payload = response.get_json()
        if not payload or "items" not in payload:
            return response
        items = payload["items"]
    else:
        return response
    stream = io.StringIO()
    columns = ("timestamp", "level", "source", "message", "method", "path", "status_code", "duration_ms")
    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for item in items:
        safe_item = {
            key: _csv_safe(item.get(key, ""))
            for key in columns
        }
        writer.writerow(safe_item)
    return Response(
        stream.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="infrapulse-logs.csv"'},
    )


@api.route("/settings", methods=["GET", "POST"])
def settings():
    database_path = current_app.config["DATABASE_PATH"]
    defaults = current_app.config["DEFAULT_SETTINGS"]
    if request.method == "GET":
        return jsonify({"status": "ok", "settings": get_settings(database_path, defaults)})

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return jsonify({"error": "Provide a non-empty JSON object of settings"}), 400
    allowed = set(defaults)
    unknown = set(payload) - allowed
    if unknown:
        return jsonify({"error": f"Unknown settings: {', '.join(sorted(unknown))}"}), 400
    updated: dict[str, int | float] = {}
    for key, value in payload.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return jsonify({"error": f"{key} must be numeric"}), 400
        if key == "refresh_seconds":
            if not isinstance(value, int) or not 5 <= value <= 300:
                return jsonify({"error": "refresh_seconds must be an integer from 5 to 300"}), 400
            updated[key] = value
        else:
            if not 0 <= value <= 100:
                return jsonify({"error": f"{key} must be from 0 to 100"}), 400
            updated[key] = float(value)
    save_settings(database_path, updated)
    return jsonify({"status": "saved", "settings": get_settings(database_path, defaults)})


@api.get("/reports")
def reports():
    kind = request.args.get("kind", "infrastructure")
    output_format = request.args.get("format", "csv")
    report_types = {"infrastructure", "application", "alerts", "cicd"}
    if kind not in report_types:
        return jsonify({"error": f"kind must be one of: {', '.join(sorted(report_types))}"}), 400
    if output_format not in {"csv", "json"}:
        return jsonify({"error": "format must be csv or json"}), 400

    if kind == "infrastructure":
        data = _infrastructure_summary(_prometheus())
    elif kind == "application":
        data = _application_summary(_prometheus())
    elif kind == "alerts":
        _current_alerts()
        data = get_incident_history(current_app.config["DATABASE_PATH"])
    else:
        data = _jenkins_data()
        if data["status"] == "unavailable":
            return jsonify(data), 503

    if output_format == "json":
        return Response(
            json.dumps(data, indent=2, default=str),
            mimetype="application/json",
            headers={"Content-Disposition": f'attachment; filename="infrapulse-{kind}.json"'},
        )
    if isinstance(data, list):
        rows = [(index, item) for index, item in enumerate(data)]
    elif isinstance(data, dict):
        rows = list(data.items())
    else:
        rows = [("value", data)]
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(("metric", "value"))
    for key, value in rows:
        writer.writerow((_csv_safe(key), _csv_safe(json.dumps(value, default=str))))
    return Response(
        stream.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="infrapulse-{kind}.csv"'},
    )


@api.errorhandler(MonitoringError)
def monitoring_error(error: MonitoringError):
    current_app.logger.warning("Monitoring source unavailable: %s", error)
    return jsonify({"status": "unavailable", "error": str(error)}), 503


@api.errorhandler(ValueError)
def invalid_request(error: ValueError):
    return jsonify({"error": str(error)}), 400


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamps must use ISO 8601 format") from exc
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


def _csv_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value

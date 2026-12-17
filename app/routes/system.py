from flask import Blueprint, Response, current_app, jsonify
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from ..services.metrics import APP_HEALTH, APP_UPTIME
from ..services.runtime import health_snapshot, uptime_seconds


system = Blueprint("system", __name__)


@system.get("/health")
def health():
    return jsonify(
        health_snapshot(
            current_app.config["APP_NAME"],
            current_app.config["APP_VERSION"],
        )
    )


@system.get("/metrics")
def metrics():
    APP_UPTIME.set(uptime_seconds())
    APP_HEALTH.set(1)
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


@system.get("/simulate-error")
def simulate_error():
    current_app.logger.error("Simulated HTTP 500 requested")
    return (
        jsonify(
            {
                "app_name": current_app.config["APP_NAME"],
                "status": "error",
                "health_status": "degraded",
                "http_status": 500,
                "message": "Simulated Internal Server Error for monitoring verification",
                "server_timestamp": health_snapshot(
                    current_app.config["APP_NAME"],
                    current_app.config["APP_VERSION"],
                )["server_timestamp"],
            }
        ),
        500,
    )

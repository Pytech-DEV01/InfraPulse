import time
from typing import Any

from flask import Flask, Response, g, request

from .config import Config
from .routes.api import api
from .routes.pages import pages
from .routes.system import system
from .services import logs
from .services.metrics import (
    APP_HEALTH,
    APP_UPTIME,
    ERROR_COUNT,
    REQUEST_COUNT,
    REQUEST_LATENCY,
)
from .services.runtime import record_error, record_request, uptime_seconds
from .services.state import initialize_state


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    application = Flask(__name__)
    application.config.from_object(Config)
    if test_config:
        application.config.update(test_config)
    application.config["DATABASE_PATH"] = initialize_state(
        application.config["DATA_DIR"]
    )
    application.register_blueprint(pages)
    application.register_blueprint(system)
    application.register_blueprint(api)

    @application.before_request
    def record_request_start() -> None:
        g.request_start_time = time.perf_counter()
        if request.endpoint != "static":
            record_request()

    @application.after_request
    def record_request_metrics(response: Response) -> Response:
        if request.endpoint == "static":
            return response

        started = getattr(g, "request_start_time", time.perf_counter())
        elapsed = time.perf_counter() - started
        endpoint = request.path
        REQUEST_COUNT.labels(
            method=request.method,
            endpoint=endpoint,
            http_status=str(response.status_code),
        ).inc()
        REQUEST_LATENCY.labels(method=request.method, endpoint=endpoint).observe(
            elapsed
        )
        if response.status_code >= 500:
            ERROR_COUNT.labels(
                endpoint=endpoint, http_status=str(response.status_code)
            ).inc()
            record_error()
        APP_UPTIME.set(uptime_seconds())
        APP_HEALTH.set(1)
        logs.record_request(
            request.method,
            request.path,
            response.status_code,
            elapsed * 1000,
        )
        return response

    return application


app = create_app()

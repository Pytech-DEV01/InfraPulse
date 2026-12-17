import os
import tempfile


def _bounded_float(name: str, default: float, minimum: float, maximum: float) -> float:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    try:
        value = float(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc

    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


class Config:
    APP_NAME = os.getenv("APP_NAME", "InfraPulse Observability Platform")
    APP_VERSION = os.getenv("APP_VERSION", "2.0.0")
    PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
    PROMETHEUS_TIMEOUT = _bounded_float(
        "PROMETHEUS_TIMEOUT_SECONDS", 3.0, 0.1, 30.0
    )
    JENKINS_URL = os.getenv("JENKINS_URL", "").rstrip("/")
    JENKINS_USER = os.getenv("JENKINS_USER", "")
    JENKINS_API_TOKEN = os.getenv("JENKINS_API_TOKEN", "")
    JENKINS_TIMEOUT = _bounded_float("JENKINS_TIMEOUT_SECONDS", 5.0, 0.1, 30.0)
    DATA_DIR = os.getenv(
        "DATA_DIR", os.path.join(tempfile.gettempdir(), "infrapulse-data")
    )
    DEFAULT_SETTINGS = {
        "cpu_threshold": _bounded_float("CPU_ALERT_THRESHOLD", 85.0, 0.0, 100.0),
        "memory_threshold": _bounded_float(
            "MEMORY_ALERT_THRESHOLD", 85.0, 0.0, 100.0
        ),
        "disk_threshold": _bounded_float("DISK_ALERT_THRESHOLD", 90.0, 0.0, 100.0),
        "error_rate_threshold": _bounded_float(
            "ERROR_RATE_ALERT_THRESHOLD", 5.0, 0.0, 100.0
        ),
        "refresh_seconds": 30,
    }

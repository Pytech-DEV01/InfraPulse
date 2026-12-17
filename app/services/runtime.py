import threading
import time
from datetime import datetime, timezone
from typing import Any


_START_TIME = time.time()
_COUNTER_LOCK = threading.Lock()
_REQUEST_STATS = {"total_requests": 0, "error_requests": 0}


def record_request() -> None:
    with _COUNTER_LOCK:
        _REQUEST_STATS["total_requests"] += 1


def record_error() -> None:
    with _COUNTER_LOCK:
        _REQUEST_STATS["error_requests"] += 1


def uptime_seconds() -> float:
    return max(0.0, time.time() - _START_TIME)


def health_snapshot(app_name: str, version: str) -> dict[str, Any]:
    with _COUNTER_LOCK:
        total_requests = _REQUEST_STATS["total_requests"]
        error_requests = _REQUEST_STATS["error_requests"]
    uptime = uptime_seconds()
    return {
        "app_name": app_name,
        "version": version,
        "status": "Online",
        "health_status": "healthy",
        "uptime_seconds": round(uptime, 2),
        "uptime_formatted": _format_uptime(uptime),
        "server_timestamp": datetime.now(timezone.utc).isoformat(),
        "total_requests": total_requests,
        "error_requests": error_requests,
        "metrics_endpoint": "/metrics",
        "health_endpoint": "/health",
    }


def _format_uptime(seconds: float) -> str:
    total_seconds = int(seconds)
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds_left = divmod(remainder, 60)
    return f"{days}d {hours:02d}h {minutes:02d}m {seconds_left:02d}s"

from collections import deque
from datetime import datetime, timezone
from threading import Lock
from typing import Any
from uuid import uuid4


_LOG_LIMIT = 1000
_events: deque[dict[str, Any]] = deque(maxlen=_LOG_LIMIT)
_lock = Lock()


def record_request(method: str, path: str, status_code: int, duration_ms: float) -> None:
    level = "ERROR" if status_code >= 500 else "WARNING" if status_code >= 400 else "INFO"
    event = {
        "id": uuid4().hex,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level,
        "source": "flask-app",
        "message": f"{method} {path} returned HTTP {status_code}",
        "method": method,
        "path": path,
        "status_code": status_code,
        "duration_ms": round(duration_ms, 2),
    }
    with _lock:
        _events.appendleft(event)


def search_logs(
    query: str = "",
    severity: str = "",
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    normalized_query = query.casefold()
    with _lock:
        events = list(_events)
    matching: list[dict[str, Any]] = []

    for event in events:
        timestamp = datetime.fromisoformat(event["timestamp"])
        if normalized_query and normalized_query not in event["message"].casefold():
            continue
        if severity and event["level"] != severity:
            continue
        if start and timestamp < start:
            continue
        if end and timestamp > end:
            continue
        matching.append(event)
        if len(matching) >= limit:
            break
    return matching

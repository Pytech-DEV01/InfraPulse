import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class MonitoringError(Exception):
    """Raised when a configured monitoring source cannot be queried."""


class PrometheusClient:
    def __init__(self, base_url: str, timeout: float = 3.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def query(self, expression: str) -> list[dict[str, Any]]:
        payload = self._get_json("/api/v1/query", {"query": expression})
        return payload.get("data", {}).get("result", [])

    def query_range(
        self, expression: str, start: float, end: float, step: int
    ) -> list[dict[str, Any]]:
        payload = self._get_json(
            "/api/v1/query_range",
            {
                "query": expression,
                "start": start,
                "end": end,
                "step": step,
            },
        )
        return payload.get("data", {}).get("result", [])

    def _get_json(self, path: str, parameters: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}?{urlencode(parameters)}"
        request = Request(url, headers={"Accept": "application/json"})

        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise MonitoringError(
                f"Prometheus returned HTTP {exc.code}"
            ) from exc
        except (URLError, TimeoutError, ValueError) as exc:
            reason = getattr(exc, "reason", exc)
            raise MonitoringError(f"Prometheus request failed: {reason}") from exc

        if payload.get("status") != "success":
            error = payload.get("error", "unknown Prometheus API error")
            raise MonitoringError(f"Prometheus query failed: {error}")
        return payload

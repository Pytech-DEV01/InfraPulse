import base64
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class JenkinsError(Exception):
    """Raised when the configured Jenkins API cannot be read."""


class JenkinsClient:
    def __init__(
        self, base_url: str, username: str, api_token: str, timeout: float = 5.0
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.api_token = api_token
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        parsed = urlparse(self.base_url)
        return bool(
            parsed.scheme in {"http", "https"}
            and parsed.netloc
            and parsed.username is None
            and parsed.password is None
            and self.username
            and self.api_token
        )

    def dashboard(self) -> dict[str, Any]:
        if not self.configured:
            return {
                "status": "unconfigured",
                "configured": False,
                "message": (
                    "Configure JENKINS_URL, JENKINS_USER, and JENKINS_API_TOKEN "
                    "to enable authenticated build monitoring."
                ),
                "jobs": [],
                "builds": [],
                "stages": [],
                "counts": {"success": 0, "failure": 0, "other": 0},
            }

        payload = self._get_json(
            "/api/json",
            "tree=jobs[name,color,builds[number,result,timestamp,duration,url]{0,20}]",
        )
        jobs: list[dict[str, Any]] = []
        builds: list[dict[str, Any]] = []
        stage_build_url: str | None = None

        for job in payload.get("jobs", []):
            job_builds = job.get("builds", [])
            latest = job_builds[0] if job_builds else None
            jobs.append(
                {
                    "name": job.get("name", "Unknown job"),
                    "status": self._job_status(job.get("color", "")),
                    "last_build": self._format_build(latest) if latest else None,
                }
            )
            for build in job_builds:
                builds.append(
                    {
                        "job": job.get("name", "Unknown job"),
                        **self._format_build(build),
                    }
                )
            if latest and stage_build_url is None:
                candidate = latest.get("url")
                if candidate and self._same_origin(candidate):
                    stage_build_url = candidate.rstrip("/")

        builds.sort(key=lambda build: build.get("timestamp") or 0, reverse=True)
        builds = builds[:50]
        counts = {
            "success": sum(build["result"] == "SUCCESS" for build in builds),
            "failure": sum(build["result"] in {"FAILURE", "ABORTED"} for build in builds),
            "other": sum(
                build["result"] not in {"SUCCESS", "FAILURE", "ABORTED"}
                for build in builds
            ),
        }

        stages: list[dict[str, Any]] = []
        if stage_build_url:
            try:
                stage_data = self._get_absolute_json(
                    f"{stage_build_url}/wfapi/describe"
                )
                stages = [
                    {
                        "name": stage.get("name", "Unnamed stage"),
                        "status": stage.get("status", "UNKNOWN"),
                        "duration_ms": stage.get("durationMillis"),
                    }
                    for stage in stage_data.get("stages", [])
                ]
            except JenkinsError:
                stages = []

        return {
            "status": "available",
            "configured": True,
            "message": None,
            "jobs": jobs,
            "builds": builds,
            "stages": stages,
            "counts": counts,
            "latest_deployment": next(
                (
                    build
                    for build in builds
                    if build["result"] == "SUCCESS"
                ),
                None,
            ),
        }

    @staticmethod
    def _job_status(color: str) -> str:
        if color.startswith("blue"):
            return "success"
        if color.startswith("red"):
            return "failure"
        if color.startswith("yellow"):
            return "unstable"
        if color.startswith("disabled"):
            return "disabled"
        return "unknown"

    @staticmethod
    def _format_build(build: dict[str, Any]) -> dict[str, Any]:
        return {
            "number": build.get("number"),
            "result": build.get("result") or "RUNNING",
            "timestamp": build.get("timestamp"),
            "duration_ms": build.get("duration"),
        }

    def _get_json(self, path: str, query: str = "") -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if query:
            url = f"{url}?{query}"
        return self._get_absolute_json(url)

    def _get_absolute_json(self, url: str) -> dict[str, Any]:
        if not self._same_origin(url):
            raise JenkinsError("Jenkins API returned a URL outside its configured origin")

        token = base64.b64encode(
            f"{self.username}:{self.api_token}".encode("utf-8")
        ).decode("ascii")
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "Authorization": f"Basic {token}",
            },
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise JenkinsError(f"Jenkins returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError, ValueError) as exc:
            reason = getattr(exc, "reason", exc)
            raise JenkinsError(f"Jenkins request failed: {reason}") from exc
        if not isinstance(payload, dict):
            raise JenkinsError("Jenkins returned an invalid JSON object")
        return payload

    def _same_origin(self, url: str) -> bool:
        configured = urlparse(self.base_url)
        requested = urlparse(url)
        return (
            configured.scheme in {"http", "https"}
            and requested.scheme == configured.scheme
            and requested.netloc == configured.netloc
        )

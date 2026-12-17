# InfraPulse

InfraPulse is a local-first DevOps observability dashboard for Windows hosts, Docker containers, Flask application traffic, Prometheus targets, and Jenkins builds. It uses real Prometheus samples; missing or unreachable sources are labelled unavailable instead of being replaced with demo values.

## Architecture

```text
app/
  __init__.py                 Flask application factory and app metrics
  app.py                      Backward-compatible development entry point
  __main__.py                 python -m app entry point
  config.py                   Environment-based configuration
  routes/
    api.py                    JSON APIs, settings, incidents, reports, logs
    pages.py                  Dashboard page route
    system.py                 Health, metrics, and controlled error endpoints
  services/
    jenkins.py                Authenticated, read-only Jenkins API
    logs.py                   Bounded Flask request-event buffer
    metrics.py                Prometheus Client metrics
    prometheus.py             Timed Prometheus HTTP API client
    runtime.py                Request counters and process health snapshot
    state.py                  SQLite settings and incident history
  static/
    css/app.css               Responsive dark/light dashboard styling
    js/app.js                 Navigation, filters, charts, controls
  templates/index.html        Dashboard shell and navigation
  tests/                      Unit and API tests
prometheus/prometheus.yml     Flask, cAdvisor, host exporter scrape jobs
grafana/                      Provisioned Grafana datasource and dashboard
Dockerfile
docker-compose.yml
Jenkinsfile
```

### Dashboard modules

1. **Overview** — derived host health score (only when all host samples exist), CPU/RAM/disk, app uptime/traffic, containers, services, alerts, and recent Jenkins builds.
2. **Infrastructure** — Windows Exporter CPU, memory, logical disk, network and uptime queries with 15m/1h/6h/24h range selection.
3. **Containers** — cAdvisor CPU, working-set memory, last-seen status, and start-time-derived uptime. This Docker Desktop cAdvisor currently exports cgroup IDs without container-name labels, so the dashboard shows real resource-group IDs rather than guessing container names. It does not mount the Docker socket or provide container control.
4. **Application performance** — Prometheus request counters, request rate, histogram latency, HTTP status rates, errors, availability, and a controlled HTTP 500 test.
5. **CI/CD** — Jenkins jobs, build history, duration and Workflow API stages when configured and available.
6. **Alerts & incidents** — CPU, memory, disk, app availability/error-rate and cAdvisor availability thresholds; acknowledgements and incident history persist in SQLite.
7. **Logs explorer** — filter/search/export the Flask process's recent request events. It is not a Docker or Jenkins log collector.
8. **Reports** — CSV/JSON downloads for infrastructure, application performance, incidents, and Jenkins.
9. **Settings** — persistent alert thresholds and refresh interval, plus browser-local theme preference.

## Requirements

- Windows 10/11 with Docker Desktop using the WSL 2 backend
- Python 3.10+ for local tests
- Optional: native `windows_exporter` for Windows CPU/RAM/disk/network metrics
- Optional: Jenkins URL, username, and API token for CI/CD data

## Configure optional data sources

### Windows Exporter

Install the official `windows_exporter` MSI from [prometheus-community/windows_exporter releases](https://github.com/prometheus-community/windows_exporter/releases) in an Administrator PowerShell session. Enable at least the `cpu`, `memory`, `logical_disk`, `net`, `os`, and `system` collectors. Then verify:

```powershell
Get-Service -Name windows_exporter
(Invoke-WebRequest -Uri http://localhost:9182/metrics -UseBasicParsing).StatusCode
```

Prometheus scrapes `host.docker.internal:9182`. If the service is running but the Prometheus target remains down, allow inbound TCP 9182 in Administrator PowerShell only if required by your firewall:

```powershell
New-NetFirewallRule -DisplayName "Prometheus Windows Exporter 9182" -Direction Inbound -LocalPort 9182 -Protocol TCP -Action Allow
```

### Jenkins

Copy `.env.example` to `.env` and set `JENKINS_URL`, `JENKINS_USER`, and `JENKINS_API_TOKEN`. Use a Jenkins API token, not an account password. For Jenkins running on the Windows host, the default example URL uses `host.docker.internal`. `.env` is ignored by Git and excluded from the Docker build context. Credentials are only sent from the backend to the configured same-origin Jenkins server; they are never returned to the browser.

The Jenkins integration is read-only. Workflow stage details require the Pipeline Stage View API (`wfapi`) to be available. If Jenkins is not configured or cannot be reached, the UI says so and does not invent build records.

## Run with Docker Compose (PowerShell)

From the existing project directory:

```powershell
Set-Location 'C:\Users\Vinay V\Downloads\InfraPulse\DevOps-Health-Dashboard'
Copy-Item .env.example .env
notepad .env
docker compose config -q
docker compose up -d --build
docker compose ps
```

InfraPulse publishes Flask on host port **5001** and cAdvisor on **8082** to avoid conflicting with existing local services; the container ports remain 5000 and 8080. Prometheus continues to scrape the services on the Compose network.

### Run tests

```powershell
python -m pip install -r app\requirements.txt
python -m pytest app\tests -v
docker run --rm devops-health-dashboard:latest pytest -v
```

### Run Flask locally (without Compose)

```powershell
python -m pip install -r app\requirements.txt
$env:PORT = '5001'
$env:PROMETHEUS_URL = 'http://localhost:9090'
python -m app
```

This local mode needs Prometheus available at the configured URL to populate monitoring pages.

## URLs

| Service | URL | Notes |
|---|---|---|
| InfraPulse dashboard | http://localhost:5001 | Main application |
| Application health | http://localhost:5001/health | Flask process health JSON |
| Application metrics | http://localhost:5001/metrics | Prometheus exposition |
| Controlled error test | http://localhost:5001/simulate-error | Intentionally returns HTTP 500 |
| Prometheus | http://localhost:9090 | Targets at `/targets` |
| Grafana | http://localhost:3000 | Local default credentials `admin` / `admin` |
| cAdvisor | http://localhost:8082 | Container metrics UI |
| Windows Exporter | http://localhost:9182/metrics | Native host metrics |

## API reference

All dashboard APIs return JSON except the report and log CSV downloads.

| Endpoint | Purpose |
|---|---|
| `GET /api/overview?range=1h` | Host/app/container summaries, target state, alerts, deployments |
| `GET /api/infrastructure?range=15m` | Windows metrics and chart series |
| `GET /api/containers` | Read-only cAdvisor metrics and capability status |
| `GET /api/application?range=6h` | Request, error, latency, HTTP-status series |
| `GET /api/cicd` | Jenkins job/build/stage data or explicit configuration status |
| `GET /api/alerts` | Current alerts and persisted incident history |
| `POST /api/alerts/<id>/acknowledge` | Acknowledge a currently active incident |
| `GET /api/logs?q=health&severity=INFO&limit=100` | Search recent Flask request events |
| `GET /api/logs/export.csv` | Download filtered request events |
| `GET /api/settings` / `POST /api/settings` | Read/update validated thresholds and refresh interval |
| `GET /api/reports?kind=infrastructure&format=csv` | Download `infrastructure`, `application`, `alerts`, or `cicd` as CSV/JSON |

Supported range values are `15m`, `1h`, `6h`, and `24h`. API requests have bounded source timeouts. Invalid settings, filters, range values, and report types receive a 400 response. Unavailable Prometheus data sources return 503 with an explicit error.

## Verify the platform

```powershell
Invoke-RestMethod -Uri http://localhost:5001/health
(Invoke-WebRequest -Uri http://localhost:5001/metrics -UseBasicParsing).Content | Select-String 'app_requests_total'
Invoke-RestMethod -Uri http://localhost:9090/api/v1/targets
Invoke-RestMethod -Uri http://localhost:5001/api/overview
Invoke-RestMethod -Uri http://localhost:5001/api/containers
Invoke-RestMethod -Uri http://localhost:5001/api/cicd
```

Then open the dashboard and use each navigation item. Verify that:

- The Windows Exporter target is `UP` before expecting Windows charts to have samples.
- cAdvisor, Flask, and Prometheus targets are `UP` for container/application data.
- Charts remain empty with an explanatory state when a metric is unavailable.
- The CI/CD page reports `unconfigured` until Jenkins environment values are set.
- The Application page's **Test HTTP 500** action asks for confirmation, triggers the retained test endpoint, and records the error metric.
- Alert threshold changes survive container restarts; acknowledging a live alert adds it to incident history.
- Logs can be searched, filtered by severity/time, and downloaded as CSV.
- Reports can be downloaded in CSV or JSON, and the theme switch persists in the browser.

## Security and source boundaries

- The Flask container has no Docker socket mount and exposes no start/stop/restart API.
- Container metrics come from cAdvisor; this target does not expose Docker container-name labels, container logs, or restart counts.
- The Logs Explorer intentionally reports only bounded, in-process Flask request events. It does not claim to include Docker daemon, container stdout, or Jenkins logs.
- Jenkins credentials are supplied through environment configuration and are not embedded in JavaScript, HTML, or API responses.
- Use this local dashboard on a trusted network; the dashboard APIs do not implement user authentication.

## Jenkins pipeline

The existing `Jenkinsfile` validates Compose, installs the Python dependencies, runs the same tests locally and in the built image, deploys the stack, then checks `http://localhost:5001/health`. It sets `COMPOSE_PROJECT_NAME=devops-health-dashboard` so Jenkins reuses the existing local InfraPulse Compose project and its named volumes instead of creating a second stack with conflicting fixed container names and host ports. This assumes Jenkins deploys to the same Docker Desktop engine as the running dashboard. Configure the Jenkins Windows service to access Docker Desktop. Jenkins monitoring credentials for the dashboard are a separate `.env` configuration.

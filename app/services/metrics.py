from prometheus_client import Counter, Gauge, Histogram


REQUEST_COUNT = Counter(
    "app_requests_total",
    "Total number of HTTP requests handled by the Flask application",
    ["method", "endpoint", "http_status"],
)
REQUEST_LATENCY = Histogram(
    "app_request_latency_seconds",
    "HTTP request latency in seconds",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
ERROR_COUNT = Counter(
    "app_errors_total",
    "Total number of HTTP 5xx error responses",
    ["endpoint", "http_status"],
)
APP_UPTIME = Gauge("app_uptime_seconds", "Application uptime in seconds")
APP_HEALTH = Gauge(
    "app_health_status",
    "Application health status (1 = Online/Healthy, 0 = Offline/Unhealthy)",
)
APP_HEALTH.set(1)

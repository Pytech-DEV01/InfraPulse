(() => {
    "use strict";

    const titles = {
        overview: ["COMMAND CENTER", "Overview"],
        infrastructure: ["HOST TELEMETRY", "Infrastructure"],
        containers: ["RUNTIME VISIBILITY", "Containers"],
        application: ["SERVICE INSIGHTS", "Application performance"],
        cicd: ["DELIVERY OPERATIONS", "CI / CD pipeline"],
        alerts: ["INCIDENT RESPONSE", "Alerts & incidents"],
        logs: ["EVENT STREAM", "Logs explorer"],
        reports: ["ANALYTICS", "Reports"],
        settings: ["PREFERENCES", "Settings"],
    };
    const state = {
        page: "overview",
        range: "1h",
        settings: null,
        overview: null,
        alerts: [],
        chartInstances: [],
        refreshTimer: null,
        cadence: validCadence(localStorage.getItem("infrapulse-refresh-seconds")),
    };
    const content = document.getElementById("page-content");

    function validCadence(value) {
        if (value === null) return 30;
        const parsed = Number(value);
        return Number.isInteger(parsed) && parsed >= 0 && parsed <= 300 ? parsed : 30;
    }

    function escapeHTML(value) {
        return String(value ?? "").replace(/[&<>"']/g, (character) => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;",
        })[character]);
    }

    function number(value, digits = 1) {
        return value === null || value === undefined || value === "" || !Number.isFinite(Number(value))
            ? "—"
            : Number(value).toLocaleString(undefined, {
            maximumFractionDigits: digits,
            minimumFractionDigits: 0,
        });
    }

    function percent(value) {
        return value === null || value === undefined ? "—" : `${number(value)}%`;
    }

    function bytes(value) {
        if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
        const units = ["B", "KB", "MB", "GB", "TB"];
        let current = Number(value);
        let index = 0;
        while (current >= 1024 && index < units.length - 1) {
            current /= 1024;
            index += 1;
        }
        return `${number(current)} ${units[index]}`;
    }

    function duration(value) {
        if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
        let seconds = Math.max(0, Math.floor(Number(value)));
        const days = Math.floor(seconds / 86400);
        seconds %= 86400;
        const hours = Math.floor(seconds / 3600);
        seconds %= 3600;
        const minutes = Math.floor(seconds / 60);
        if (days) return `${days}d ${hours}h`;
        if (hours) return `${hours}h ${minutes}m`;
        if (minutes) return `${minutes}m`;
        return `${seconds}s`;
    }

    function dateTime(value) {
        if (value === null || value === undefined || value === "") return "—";
        const numeric = Number(value);
        const date = Number.isFinite(numeric)
            ? new Date(numeric > 100000000000 ? numeric : numeric * 1000)
            : new Date(value);
        return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
    }

    function toast(message, kind = "") {
        const region = document.getElementById("toast-region");
        const item = document.createElement("div");
        item.className = `toast ${kind}`;
        item.textContent = message;
        region.appendChild(item);
        window.setTimeout(() => item.remove(), 4200);
    }

    async function api(path, options = {}) {
        const response = await fetch(path, {
            cache: "no-store",
            headers: { "Content-Type": "application/json", ...(options.headers || {}) },
            ...options,
        });
        const type = response.headers.get("content-type") || "";
        const data = type.includes("application/json") ? await response.json() : null;
        if (!response.ok) {
            throw new Error(data?.error || data?.message || `Request failed with HTTP ${response.status}`);
        }
        return data;
    }

    function icon(name, extraClass = "") {
        return `<span class="kpi-icon ${extraClass}"><i data-lucide="${escapeHTML(name)}"></i></span>`;
    }

    function kpi(label, value, unit, iconName, color, meta) {
        return `<article class="kpi-card accent-${color}">
            <div class="kpi-top"><span class="kpi-label">${escapeHTML(label)}</span>${icon(iconName)}</div>
            <div class="kpi-value">${escapeHTML(value)}${unit ? `<small>${escapeHTML(unit)}</small>` : ""}</div>
            <div class="kpi-meta">${escapeHTML(meta)}</div>
        </article>`;
    }

    function panel(title, subtitle, body, actions = "") {
        return `<section class="panel">
            <header class="panel-header"><div><h3 class="panel-title">${escapeHTML(title)}</h3>
            ${subtitle ? `<p class="panel-subtitle">${escapeHTML(subtitle)}</p>` : ""}</div>
            ${actions ? `<div class="panel-actions">${actions}</div>` : ""}</header>${body}
        </section>`;
    }

    function emptyState(title, message, iconName = "circle-check") {
        return `<div class="empty-state"><i data-lucide="${escapeHTML(iconName)}"></i><strong>${escapeHTML(title)}</strong><p>${escapeHTML(message)}</p></div>`;
    }

    function statusPill(status) {
        const normalized = String(status || "unknown").toLowerCase();
        return `<span class="status-pill ${escapeHTML(normalized)}">${escapeHTML(normalized)}</span>`;
    }

    function serviceRows(services) {
        const labels = {
            prometheus: ["Prometheus", "chart-no-axes-combined"],
            "flask-app": ["Flask application", "activity"],
            cadvisor: ["cAdvisor", "boxes"],
            "windows-exporter": ["Windows Exporter", "monitor"],
        };
        if (!services?.length) return emptyState("No targets found", "Prometheus has not returned any scrape targets.");
        return `<div class="service-list">${services.map((service) => {
            const [label, iconName] = labels[service.job] || [service.job, "server"];
            return `<div class="service-row"><span class="service-icon"><i data-lucide="${iconName}"></i></span>
                <span class="service-copy"><strong>${escapeHTML(label)}</strong><small>Prometheus scrape target</small></span>
                ${statusPill(service.state)}</div>`;
        }).join("")}</div>`;
    }

    function alertCard(alert, acknowledge = false) {
        const severity = String(alert.severity || "warning").toLowerCase();
        const stamp = alert.timestamp || alert.last_seen || alert.first_seen;
        return `<article class="alert-card">
            <span class="alert-symbol ${severity}"><i data-lucide="${severity === "critical" ? "triangle-alert" : "bell-ring"}"></i></span>
            <div class="alert-copy"><strong>${escapeHTML(alert.title)}</strong>
                <p>${escapeHTML(alert.description)}</p>
                <div class="alert-meta"><span>${escapeHTML(alert.source)}</span><span>${escapeHTML(stamp ? new Date(stamp).toLocaleString() : "—")}</span>                ${statusPill(severity)}</div>
            </div>
            ${acknowledge && !alert.acknowledged ? `<button class="button ghost" data-ack-alert="${escapeHTML(alert.id)}" title="Acknowledge this incident"><i data-lucide="check"></i>Acknowledge</button>` : ""}
            ${alert.acknowledged ? `<span class="tag"><i data-lucide="check-check"></i>Acknowledged</span>` : ""}
        </article>`;
    }

    function pageHeader(eyebrow, title, description, actions = "") {
        return `<div class="page-heading"><div><div class="eyebrow-label">${escapeHTML(eyebrow)}</div>
            <h2>${escapeHTML(title)}</h2><p>${escapeHTML(description)}</p></div>
            ${actions ? `<div class="heading-actions">${actions}</div>` : ""}</div>`;
    }

    function chartSeries(data, label, color) {
        return (data || []).map((series) => ({
            label: series.labels && Object.keys(series.labels).length
                ? `${label} ${Object.values(series.labels).join(" ")}`
                : label,
            color,
            points: series.points || [],
        }));
    }

    function renderChart(id, seriesList, unit = "") {
        const holder = document.getElementById(id);
        if (!holder) return;
        const hasPoints = seriesList.some((series) => series.points?.length);
        if (!hasPoints) {
            holder.innerHTML = `<div class="chart-message"><span><i data-lucide="database"></i><br>No samples in this range. Confirm the exporter/target is connected and allow time for Prometheus to scrape.</span></div>`;
            refreshIcons();
            return;
        }
        if (!window.Chart) {
            holder.innerHTML = `<div class="chart-message"><span>Chart.js could not load. Check network access to the configured CDN.</span></div>`;
            return;
        }
        const canvas = document.createElement("canvas");
        canvas.setAttribute("aria-label", "Prometheus time-series chart");
        canvas.setAttribute("role", "img");
        holder.replaceChildren(canvas);
        const css = getComputedStyle(document.documentElement);
        const textColor = css.getPropertyValue("--muted").trim();
        const gridColor = css.getPropertyValue("--border").trim();
        const datasets = seriesList.filter((item) => item.points?.length).map((item) => ({
            label: item.label,
            data: item.points.map((point) => ({ x: point.timestamp * 1000, y: point.value })),
            borderColor: item.color,
            backgroundColor: `${item.color}22`,
            fill: seriesList.length === 1,
            tension: .32,
            pointRadius: 0,
            borderWidth: 2,
        }));
        const chart = new Chart(canvas, {
            type: "line",
            data: { datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                parsing: false,
                interaction: { intersect: false, mode: "index" },
                plugins: {
                    legend: {
                        display: datasets.length > 1,
                        labels: { color: textColor, usePointStyle: true, boxWidth: 7, font: { size: 10 } },
                    },
                    tooltip: { callbacks: { label: (context) => `${context.dataset.label}: ${number(context.parsed.y)}${unit}` } },
                },
                scales: {
                    x: {
                        type: "linear",
                        ticks: {
                            color: textColor,
                            maxTicksLimit: 6,
                            font: { size: 9 },
                            callback: (value) => new Date(Number(value)).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
                        },
                        title: { display: false },
                        grid: { color: gridColor },
                    },
                    y: {
                        beginAtZero: true,
                        suggestedMax: unit === "%" ? 100 : undefined,
                        ticks: { color: textColor, maxTicksLimit: 5, font: { size: 9 }, callback: (value) => `${number(value)}${unit}` },
                        grid: { color: gridColor },
                    },
                },
            },
        });
        state.chartInstances.push(chart);
    }

    function destroyCharts() {
        state.chartInstances.forEach((chart) => chart.destroy());
        state.chartInstances = [];
    }

    function setPageContent(html) {
        destroyCharts();
        content.innerHTML = html;
        refreshIcons();
    }

    function refreshIcons() {
        if (window.lucide?.createIcons) window.lucide.createIcons();
    }

    function updateConnection(stateName, label) {
        const dot = document.getElementById("connection-dot");
        dot.classList.remove("online", "offline");
        if (stateName === "up") dot.classList.add("online");
        if (stateName === "down") dot.classList.add("offline");
        document.getElementById("connection-label").textContent = label;
    }

    function formatSeconds(seconds) {
        return seconds === null || seconds === undefined ? "—" : `${number(seconds, 3)} s`;
    }

    async function renderOverview() {
        const [overview, infrastructure, application] = await Promise.all([
            api(`/api/overview?range=${state.range}`),
            api(`/api/infrastructure?range=${state.range}`),
            api(`/api/application?range=${state.range}`),
        ]);
        state.overview = overview;
        state.alerts = overview.alerts || [];
        const infra = overview.infrastructure || {};
        const app = overview.application || {};
        const containers = overview.containers || {};
        const hostReady = overview.sources?.windows_exporter === "up";
        const allSignals = [infra.cpu_percent, infra.memory_percent, infra.disk_percent];
        const healthScore = allSignals.every((item) => item !== null && item !== undefined)
            ? Math.round(100 - allSignals.reduce((sum, item) => sum + Number(item), 0) / allSignals.length)
            : null;
        const scoreLabel = healthScore === null ? "Host metrics unavailable" : healthScore >= 80 ? "Healthy environment" : healthScore >= 55 ? "Needs attention" : "Critical utilization";
        const serviceCount = (overview.services || []).filter((service) => service.state === "up").length;
        const deployments = overview.deployments || [];
        setPageContent(`
            ${pageHeader("Live environment", "Command center", "A real-time view of host, container, application, and delivery health.", `<a class="button" href="http://localhost:9090/targets" target="_blank" rel="noopener"><i data-lucide="radio-tower"></i>Targets</a><a class="button" href="http://localhost:3000" target="_blank" rel="noopener"><i data-lucide="chart-no-axes-combined"></i>Grafana</a>`)}
            <div class="grid kpi-grid">
                ${kpi("Infrastructure health", healthScore === null ? "—" : healthScore, healthScore === null ? "" : "/ 100", "heart-pulse", healthScore === null ? "amber" : healthScore >= 80 ? "green" : "amber", healthScore === null ? scoreLabel : `Derived from host CPU, memory, and disk`)}
                ${kpi("CPU utilization", percent(infra.cpu_percent), "", "cpu", "violet", hostReady ? "Windows Exporter" : "Windows Exporter unavailable")}
                ${kpi("Memory utilization", percent(infra.memory_percent), "", "memory-stick", "cyan", hostReady ? "Physical memory" : "No host samples")}
                ${kpi("Disk utilization", percent(infra.disk_percent), "", "hard-drive", "amber", hostReady ? "Highest logical disk" : "No host samples")}
                ${kpi("Application uptime", duration((await api("/health")).uptime_seconds), "", "timer", "green", "Flask process uptime")}
                ${kpi("HTTP request rate", app.requests_per_second === null ? "—" : number(app.requests_per_second, 2), "req/s", "activity", "cyan", "Last 5 minute rate")}
                ${kpi(containers.inventory_kind === "cgroup" ? "Active cAdvisor groups" : "Active containers", number(containers.active_count, 0), "", "boxes", "violet", `${number((containers.items || []).length, 0)} real resource groups reported`)}
                ${kpi("Services running", `${serviceCount} / ${(overview.services || []).length}`, "", "circle-check", serviceCount === (overview.services || []).length ? "green" : "amber", "Prometheus scrape targets")}
            </div>
            <div class="grid two-grid">
                ${panel("Host utilization", "Windows CPU and physical memory · real Prometheus samples", `<div class="chart-wrap" id="overview-host-chart"></div><div class="chart-caption"><span><i class="legend-dot"></i>CPU</span><span><i class="legend-dot cyan"></i>Memory</span></div>`)}
                ${panel("Service health", "Scrape target status from Prometheus", serviceRows(overview.services))}
            </div>
            <div class="grid two-grid">
                ${panel("Network throughput", "Windows network bytes per second · no values shown until exporter data is available", `<div class="chart-wrap chart-short" id="overview-network-chart"></div><div class="chart-caption"><span><i class="legend-dot"></i>Received</span><span><i class="legend-dot cyan"></i>Sent</span></div>`)}
                ${panel("Recent incidents", "Threshold alerts from observed metrics", overview.alerts?.length ? `<div class="alert-list">${overview.alerts.map((item) => alertCard(item)).join("")}</div>` : emptyState("No active alerts", "Threshold rules are evaluated from current Prometheus samples. Missing metrics are not treated as healthy."))}
            </div>
            <div class="grid equal-grid">
                ${panel("Application performance", "Live counters and latency from Flask instrumentation", `<div class="metric-list">
                    <div class="metric-line"><span>Total requests observed</span><strong>${number(app.total_requests, 0)}</strong></div>
                    <div class="metric-line"><span>Average response latency</span><strong>${formatSeconds(app.average_latency_seconds)}</strong></div>
                    <div class="metric-line"><span>HTTP 5xx error rate</span><strong>${percent(app.error_rate_percent)}</strong></div>
                    <div class="metric-line"><span>Application availability</span><strong>${statusPill(app.availability?.state || "unknown")}</strong></div>
                </div>`)}
                ${panel("Recent deployments", overview.sources?.jenkins === "available" ? "Latest build records from authenticated Jenkins API" : "Deployment data requires Jenkins API configuration", deployments.length ? `<div class="service-list">${deployments.slice(0, 4).map((build) => `<div class="service-row"><span class="service-icon"><i data-lucide="git-commit-horizontal"></i></span><span class="service-copy"><strong>${escapeHTML(build.job)} #${escapeHTML(build.number)}</strong><small>${escapeHTML(build.result)} · ${dateTime(build.timestamp)}</small></span>${statusPill(build.result === "SUCCESS" ? "success" : build.result === "FAILURE" ? "failure" : "unknown")}</div>`).join("")}</div>` : overview.sources?.jenkins === "available" ? emptyState("No builds returned", "Jenkins is reachable, but the configured account returned no build history.", "git-branch") : emptyState("Jenkins not connected", "Set JENKINS_URL, JENKINS_USER, and JENKINS_API_TOKEN on the server to view actual build activity.", "git-branch"))}
            </div>
        `);
        renderChart("overview-host-chart", [
            ...chartSeries(infrastructure.series.cpu, "CPU", "#7c5cfc"),
            ...chartSeries(infrastructure.series.memory, "Memory", "#00d4ff"),
        ], "%");
        renderChart("overview-network-chart", [
            ...chartSeries(infrastructure.series.network_received, "Received", "#7c5cfc"),
            ...chartSeries(infrastructure.series.network_sent, "Sent", "#00d4ff"),
        ], " B/s");
        updateConnection(hostReady ? "up" : "down", hostReady ? "Prometheus connected" : "Windows Exporter unavailable");
    }

    async function renderInfrastructure() {
        const data = await api(`/api/infrastructure?range=${state.range}`);
        const summary = data.summary;
        const hostReady = summary.cpu_percent !== null || summary.memory_percent !== null;
        setPageContent(`
            ${pageHeader("Host telemetry", "Infrastructure monitoring", "Windows performance counters queried from Prometheus. Missing exporter data stays empty; nothing is simulated.")}
            <div class="grid kpi-grid">
                ${kpi("CPU utilization", percent(summary.cpu_percent), "", "cpu", "violet", "Average non-idle CPU time")}
                ${kpi("Memory utilization", percent(summary.memory_percent), "", "memory-stick", "cyan", "Physical memory in use")}
                ${kpi("Disk utilization", percent(summary.disk_percent), "", "hard-drive", "amber", "Highest logical disk usage")}
                ${kpi("System uptime", duration(summary.uptime_seconds), "", "timer", "green", "Windows system uptime")}
            </div>
            <div class="grid equal-grid">
                ${panel("CPU & memory trend", `Windows Exporter · ${state.range} window`, `<div class="chart-wrap" id="infra-cpu-memory"></div><div class="chart-caption"><span><i class="legend-dot"></i>CPU</span><span><i class="legend-dot cyan"></i>Memory</span></div>`)}
                ${panel("Network traffic", `Received and sent bytes per second · ${state.range} window`, `<div class="chart-wrap" id="infra-network"></div><div class="chart-caption"><span><i class="legend-dot"></i>Received</span><span><i class="legend-dot cyan"></i>Sent</span></div>`)}
            </div>
            <div class="grid equal-grid">
                ${panel("Host source", "Native Windows hardware data", `<div class="source-card"><i data-lucide="monitor"></i><div><strong>Windows Exporter</strong><p>${hostReady ? "Prometheus is returning Windows performance samples." : "No Windows Exporter samples are available. Install and start the native service, then confirm Prometheus can reach port 9182."}</p></div>${statusPill(hostReady ? "up" : "down")}</div>`)}
                ${panel("Collector coverage", "Metrics are driven by installed/exported collectors", `<div class="metric-list"><div class="metric-line"><span>CPU</span><strong>${summary.cpu_percent === null ? "No samples" : "Available"}</strong></div><div class="metric-line"><span>Memory</span><strong>${summary.memory_percent === null ? "No samples" : "Available"}</strong></div><div class="metric-line"><span>Logical disks</span><strong>${summary.disk_percent === null ? "No samples" : "Available"}</strong></div><div class="metric-line"><span>Network</span><strong>${summary.network_received_bytes_per_second === null ? "No samples" : "Available"}</strong></div></div>`)}
            </div>
        `);
        renderChart("infra-cpu-memory", [
            ...chartSeries(data.series.cpu, "CPU", "#7c5cfc"),
            ...chartSeries(data.series.memory, "Memory", "#00d4ff"),
        ], "%");
        renderChart("infra-network", [
            ...chartSeries(data.series.network_received, "Received", "#7c5cfc"),
            ...chartSeries(data.series.network_sent, "Sent", "#00d4ff"),
        ], " B/s");
        updateConnection(hostReady ? "up" : "down", hostReady ? "Windows metrics available" : "Windows Exporter unavailable");
    }

    async function renderContainers() {
        const data = await api("/api/containers");
        const items = data.items || [];
        setPageContent(`
            ${pageHeader("Runtime visibility", "Container monitoring", data.capabilities.inventory_kind === "cgroup" ? "Read-only cAdvisor resource groups. This Docker Desktop target does not export Docker container-name labels." : "Read-only cAdvisor metrics for named containers visible to the Docker Desktop engine.", `<span class="tag"><i data-lucide="shield-check"></i>Metrics only · no Docker controls</span>`)}
            <div class="grid kpi-grid">
                ${kpi(data.capabilities.inventory_kind === "cgroup" ? "Visible cAdvisor groups" : "Visible containers", number(items.length, 0), "", "boxes", "violet", "Reported by cAdvisor")}
                ${kpi("Running", number(items.filter((item) => item.status === "running").length, 0), "", "circle-play", "green", "Recent cAdvisor samples")}
                ${kpi("Memory in use", bytes(items.reduce((total, item) => total + (Number(item.memory_bytes) || 0), 0)), "", "memory-stick", "cyan", "Sum of visible working sets")}
                ${kpi("Monitoring source", data.monitoring?.state || "unknown", "", "radio-tower", data.monitoring?.available ? "green" : "amber", "cAdvisor Prometheus target")}
            </div>
            ${panel(data.capabilities.inventory_kind === "cgroup" ? "cAdvisor resource groups" : "Container inventory", "CPU, memory, uptime, and status are sourced from cAdvisor; restart counts are not exposed by this setup.", `<div class="table-wrap"><table><thead><tr><th>${data.capabilities.names_available ? "Container name" : "Resource group ID"}</th><th>Status</th><th>CPU cores</th><th>Memory</th><th>Uptime</th><th>Restart count</th><th>Details</th></tr></thead><tbody>${items.length ? items.map((item, index) => `<tr><td><strong>${escapeHTML(item.name)}</strong><br><span class="mono subtle">${escapeHTML(String(item.id).slice(0, 32))}</span></td><td>${statusPill(item.status)}</td><td>${item.cpu_cores === null ? "—" : number(item.cpu_cores, 3)}</td><td>${bytes(item.memory_bytes)}</td><td>${duration(item.uptime_seconds)}</td><td>${item.restart_count_available ? number(item.restart_count, 0) : "Not exposed"}</td><td><button class="button ghost" data-container-detail="${index}"><i data-lucide="panel-top"></i>Details</button></td></tr><tr class="details-row hidden" data-details-row="${index}"><td colspan="7"><div class="details-content"><div class="detail-item"><span>Resource identifier</span><strong>${escapeHTML(item.name)}</strong></div><div class="detail-item"><span>CPU usage</span><strong>${item.cpu_cores === null ? "No sample" : `${number(item.cpu_cores, 3)} cores`}</strong></div><div class="detail-item"><span>Memory working set</span><strong>${bytes(item.memory_bytes)}</strong></div><div class="detail-item"><span>Runtime logs</span><strong>${data.capabilities.logs ? "Available" : "Not exposed by cAdvisor"}</strong></div></div></td></tr>`).join("") : `<tr><td class="table-empty" colspan="7">${escapeHTML(data.monitoring?.available ? "No cAdvisor resource groups have been scraped yet." : "cAdvisor is not currently reporting. Confirm its Prometheus target is UP.")}</td></tr>`}</tbody></table></div><div class="inline-note"><i data-lucide="info"></i><span>${escapeHTML(data.capabilities.logs_message)} Container start/restart counts are not part of the current cAdvisor metric set.</span></div>`)}
        `);
        updateConnection(data.monitoring?.available ? "up" : "down", data.monitoring?.available ? "cAdvisor connected" : "cAdvisor unavailable");
    }

    async function renderApplication() {
        const data = await api(`/api/application?range=${state.range}`);
        const summary = data.summary;
        const statusSeries = (data.series.status_codes || []).map((item) => ({
            label: `HTTP ${item.labels?.http_status || "other"}`,
            color: item.labels?.http_status?.startsWith("5") ? "#ff5470" : item.labels?.http_status?.startsWith("4") ? "#ffb547" : "#16c784",
            points: item.points,
        }));
        setPageContent(`
            ${pageHeader("Service insights", "Application performance", "Flask request counters, histogram latency, HTTP status rates, and scrape availability from Prometheus.", `<button class="button danger" id="simulate-error-button"><i data-lucide="triangle-alert"></i>Test HTTP 500</button>`)}
            <div class="grid kpi-grid">
                ${kpi("Total requests", number(summary.total_requests, 0), "", "activity", "violet", "Instrumented Flask requests")}
                ${kpi("Request rate", summary.requests_per_second === null ? "—" : number(summary.requests_per_second, 2), "req/s", "move-up-right", "cyan", "Rolling 5 minute rate")}
                ${kpi("Average latency", formatSeconds(summary.average_latency_seconds), "", "timer", "amber", "Prometheus histogram mean")}
                ${kpi("HTTP 5xx error rate", percent(summary.error_rate_percent), "", "octagon-alert", "red", "Server errors per request rate")}
            </div>
            <div class="grid equal-grid">
                ${panel("Traffic and error rates", `Requests per second · ${state.range} window`, `<div class="chart-wrap" id="app-traffic-chart"></div>`)}
                ${panel("Response latency", `Average histogram latency · ${state.range} window`, `<div class="chart-wrap" id="app-latency-chart"></div>`)}
            </div>
            <div class="grid equal-grid">
                ${panel("HTTP status rate", "Request rate grouped by status code", `<div class="chart-wrap chart-short" id="app-status-chart"></div>`)}
                ${panel("Application availability", "Prometheus scrape state and instrumentation", `<div class="source-card"><i data-lucide="activity"></i><div><strong>Flask app</strong><p>Availability comes from the Prometheus <span class="mono">up{job="flask-app"}</span> sample.</p></div>${statusPill(summary.availability?.state || "unknown")}</div><div class="inline-note"><i data-lucide="info"></i><span>HTTP 404 and 500 responses remain visible in the request metrics. The controlled <span class="mono">/simulate-error</span> endpoint can be used to verify error tracking.</span></div>`)}
            </div>
        `);
        renderChart("app-traffic-chart", [
            ...chartSeries(data.series.requests, "Requests / sec", "#7c5cfc"),
            ...chartSeries(data.series.errors, "Errors / sec", "#ff5470"),
        ], " req/s");
        renderChart("app-latency-chart", chartSeries(data.series.latency, "Mean latency", "#00d4ff"), " s");
        renderChart("app-status-chart", statusSeries, " req/s");
        updateConnection(summary.availability?.state || "down", summary.availability?.available ? "Application target UP" : "Application target unavailable");
    }

    async function renderCicd() {
        const data = await api("/api/cicd");
        if (!data.configured) {
            setPageContent(`
                ${pageHeader("Delivery operations", "CI / CD pipeline", "Build status and pipeline stages from the Jenkins JSON API. Credentials stay on the server and are never sent to this page.")}
                ${panel("Jenkins integration", "Authenticated, read-only build history", `<div class="source-card"><i data-lucide="git-branch"></i><div><strong>Jenkins is not configured</strong><p>${escapeHTML(data.message || "Set the Jenkins integration environment variables on the server.")}</p></div>${statusPill("unconfigured")}</div><div class="inline-note"><i data-lucide="lock-keyhole"></i><span>Configure <span class="mono">JENKINS_URL</span>, <span class="mono">JENKINS_USER</span>, and <span class="mono">JENKINS_API_TOKEN</span> in the server environment. Never put API tokens in frontend code or source control.</span></div>`)}
            `);
            return;
        }
        if (data.status === "unavailable") {
            setPageContent(`
                ${pageHeader("Delivery operations", "CI / CD pipeline", "Jenkins is configured, but its API did not return build data.")}
                ${panel("Jenkins unavailable", escapeHTML(data.message || "Check the configured Jenkins URL, network, and API token."), `<span class="status-pill down">source unavailable</span>`)}
            `);
            return;
        }
        const builds = data.builds || [];
        const stages = data.stages || [];
        setPageContent(`
            ${pageHeader("Delivery operations", "CI / CD pipeline", "Jenkins build results, durations, and workflow stages from the configured authenticated API.", `<span class="tag"><i data-lucide="shield-check"></i>Authenticated read-only API</span>`)}
            <div class="grid kpi-grid">
                ${kpi("Jobs", number((data.jobs || []).length, 0), "", "git-branch", "violet", "Visible Jenkins jobs")}
                ${kpi("Successful builds", number(data.counts?.success, 0), "", "circle-check", "green", "Returned build history")}
                ${kpi("Failed builds", number(data.counts?.failure, 0), "", "circle-x", "red", "Failure / aborted")}
                ${kpi("Build records", number(builds.length, 0), "", "list-checks", "cyan", "Latest 20 per job, up to 50 shown")}
            </div>
            <div class="grid two-grid">
                ${panel("Build history", "Latest results available from Jenkins", `<div class="table-wrap"><table><thead><tr><th>Job</th><th>Build</th><th>Result</th><th>Duration</th><th>Started</th></tr></thead><tbody>${builds.length ? builds.map((build) => `<tr><td><strong>${escapeHTML(build.job)}</strong></td><td>#${escapeHTML(build.number)}</td><td>${statusPill(build.result === "SUCCESS" ? "success" : build.result === "FAILURE" ? "failure" : build.result.toLowerCase())}</td><td>${build.duration_ms ? `${number(build.duration_ms / 1000, 1)} s` : "—"}</td><td>${dateTime(build.timestamp)}</td></tr>`).join("") : `<tr><td class="table-empty" colspan="5">No build records returned by Jenkins.</td></tr>`}</tbody></table></div>`)}
                ${panel("Latest pipeline stages", "Workflow stage API (when the Jenkins plugin is available)", stages.length ? `<div class="service-list">${stages.map((stage) => `<div class="service-row"><span class="service-icon"><i data-lucide="milestone"></i></span><span class="service-copy"><strong>${escapeHTML(stage.name)}</strong><small>${stage.duration_ms ? `${number(stage.duration_ms / 1000, 1)} seconds` : "Duration not supplied"}</small></span>${statusPill(stage.status.toLowerCase())}</div>`).join("")}</div>` : emptyState("Stage details unavailable", "The build history is real; pipeline stages require the Jenkins Pipeline Stage View API plugin and a recent Pipeline build.", "git-branch"))}
            </div>
            ${panel("Jobs", "Current Jenkins job state", `<div class="service-list">${(data.jobs || []).map((job) => `<div class="service-row"><span class="service-icon"><i data-lucide="workflow"></i></span><span class="service-copy"><strong>${escapeHTML(job.name)}</strong><small>${job.last_build ? `Last build #${escapeHTML(job.last_build.number)} · ${escapeHTML(job.last_build.result)}` : "No completed builds returned"}</small></span>${statusPill(job.status)}</div>`).join("") || emptyState("No jobs", "Jenkins returned no readable jobs.")}</div>`)}
        `);
    }

    async function renderAlerts() {
        const data = await api("/api/alerts");
        const items = data.items || [];
        const history = data.history || [];
        state.alerts = items;
        const active = items.filter((item) => !item.acknowledged);
        setPageContent(`
            ${pageHeader("Incident response", "Alerts & incidents", "Threshold incidents are evaluated from real samples. A missing metric source is shown as unavailable, not as zero.", `<label class="select-wrap"><i data-lucide="list-filter"></i><select id="alert-filter"><option value="all">All severities</option><option value="critical">Critical</option><option value="warning">Warning</option></select></label>`)}
            <div class="grid three-grid">
                ${kpi("Active alerts", number(items.length, 0), "", "bell-ring", items.length ? "amber" : "green", "Current threshold evaluations")}
                ${kpi("Needs acknowledgement", number(active.length, 0), "", "message-square-warning", active.length ? "red" : "green", "Unacknowledged active incidents")}
                ${kpi("Incident history", number(history.length, 0), "", "history", "cyan", "Persisted in the local state database")}
            </div>
            ${panel("Active alerts", "Acknowledge to record incident ownership; active conditions are re-evaluated on refresh.", items.length ? `<div class="alert-list" id="active-alerts">${items.map((item) => alertCard(item, true)).join("")}</div>` : emptyState("No active incidents", "Alerts appear when observed host/application/container metrics cross configured thresholds.", "circle-check"))}
            <div class="grid" style="margin-top:15px">${panel("Incident history", "First/last seen, resolution, and acknowledgement are stored locally.", `<div class="table-wrap"><table><thead><tr><th>Incident</th><th>Severity</th><th>Source</th><th>Status</th><th>First seen</th><th>Last seen</th><th>Acknowledged</th></tr></thead><tbody>${history.length ? history.map((item) => `<tr><td><strong>${escapeHTML(item.title)}</strong><br><span class="small muted">${escapeHTML(item.description)}</span></td><td>${statusPill(item.severity)}</td><td>${escapeHTML(item.source)}</td><td>${statusPill(item.status)}</td><td>${dateTime(item.first_seen)}</td><td>${dateTime(item.last_seen)}</td><td>${item.acknowledged ? dateTime(item.acknowledged_at) : "—"}</td></tr>`).join("") : `<tr><td class="table-empty" colspan="7">No incidents have been recorded yet.</td></tr>`}</tbody></table></div>`)}
        `);
    }

    function logsQuery() {
        const params = new URLSearchParams();
        const query = document.getElementById("log-search")?.value.trim();
        const severity = document.getElementById("log-severity")?.value;
        const startValue = document.getElementById("log-start")?.value;
        const endValue = document.getElementById("log-end")?.value;
        if (query) params.set("q", query);
        if (severity) params.set("severity", severity);
        if (startValue) params.set("start", new Date(startValue).toISOString());
        if (endValue) params.set("end", new Date(endValue).toISOString());
        params.set("limit", "500");
        return params;
    }

    async function refreshLogResults() {
        const params = logsQuery();
        const result = await api(`/api/logs?${params.toString()}`);
        const body = document.getElementById("log-results");
        const count = document.getElementById("log-count");
        if (!body) return;
        count.textContent = `${result.items.length} events · ${result.source}`;
        body.innerHTML = result.items.length ? result.items.map((item) => `<tr class="${item.level === "ERROR" ? "log-error" : ""}"><td class="mono">${escapeHTML(new Date(item.timestamp).toLocaleString())}</td><td>${statusPill(item.level === "ERROR" ? "failure" : item.level === "WARNING" ? "warning" : "info")}</td><td>${escapeHTML(item.source)}</td><td><strong>${escapeHTML(item.message)}</strong></td><td>${escapeHTML(item.duration_ms)} ms</td></tr>`).join("") : `<tr><td class="table-empty" colspan="5">No events match these filters. Application request events appear as the dashboard is used.</td></tr>`;
        const exportLink = document.getElementById("logs-export");
        if (exportLink) exportLink.href = `/api/logs/export.csv?${params.toString()}`;
        refreshIcons();
    }

    async function renderLogs() {
        setPageContent(`
            ${pageHeader("Event stream", "Logs explorer", "Searchable, timestamped Flask request events retained in memory for the current app process.", `<a class="button" id="logs-export" href="/api/logs/export.csv"><i data-lucide="download"></i>Export CSV</a>`)}
            ${panel("Application request events", "This source does not include Docker daemon or Jenkins logs. cAdvisor exposes metrics only.", `<div class="table-toolbar"><div class="toolbar-group">
                <label class="search-wrap"><i data-lucide="search"></i><input id="log-search" class="input" type="search" maxlength="200" placeholder="Search events…"></label>
                <select id="log-severity" class="select" aria-label="Filter severity"><option value="">All levels</option><option>INFO</option><option>WARNING</option><option>ERROR</option></select>
                <label class="small muted">From <input id="log-start" class="input" type="datetime-local"></label>
                <label class="small muted">To <input id="log-end" class="input" type="datetime-local"></label>
                <button class="button primary" id="apply-log-filters"><i data-lucide="filter"></i>Apply filters</button>
            </div><span class="tag" id="log-count">Loading…</span></div>
            <div class="table-wrap"><table><thead><tr><th>Timestamp</th><th>Severity</th><th>Source</th><th>Event</th><th>Latency</th></tr></thead><tbody id="log-results"><tr><td class="table-empty" colspan="5">Loading events…</td></tr></tbody></table></div>`)}
        `);
        await refreshLogResults();
    }

    async function renderReports() {
        setPageContent(`
            ${pageHeader("Analytics", "Reports & exports", "Export current observations from the selected source. Exports contain real returned data; unconfigured sources stay labelled.")}
            <div class="grid equal-grid">
                ${panel("Generate a report", "Choose a report source and a portable format.", `<form id="report-form">
                    <div class="form-grid">
                        <div class="form-field"><label for="report-kind">Report type</label><select class="select" id="report-kind"><option value="infrastructure">Infrastructure utilization</option><option value="application">Application performance</option><option value="alerts">Alert history</option><option value="cicd">CI / CD build summary</option></select></div>
                        <div class="form-field"><label for="report-format">File format</label><select class="select" id="report-format"><option value="csv">CSV spreadsheet</option><option value="json">JSON data</option></select></div>
                    </div>
                    <div style="margin-top:15px"><button class="button primary" type="submit"><i data-lucide="file-down"></i>Download report</button></div>
                </form>`)}
                ${panel("Report coverage", "Source availability for live reports", `<div class="service-list">
                    <div class="service-row"><span class="service-icon"><i data-lucide="monitor"></i></span><span class="service-copy"><strong>Windows infrastructure</strong><small>CPU, memory, disk, network</small></span>${statusPill(state.overview?.sources?.windows_exporter || "unknown")}</div>
                    <div class="service-row"><span class="service-icon"><i data-lucide="activity"></i></span><span class="service-copy"><strong>Flask application</strong><small>Requests, latency, HTTP errors</small></span>${statusPill(state.overview?.application?.availability?.state || "unknown")}</div>
                    <div class="service-row"><span class="service-icon"><i data-lucide="git-branch"></i></span><span class="service-copy"><strong>Jenkins builds</strong><small>Authenticated API, when configured</small></span>${statusPill(state.overview?.sources?.jenkins || "unknown")}</div>
                </div><div class="inline-note"><i data-lucide="file-check-2"></i><span>CSV cells are escaped against spreadsheet formula injection. JSON exports preserve nested source records.</span></div>`)}
            </div>
        `);
    }

    async function renderSettings() {
        const result = await api("/api/settings");
        state.settings = result.settings;
        const settings = result.settings;
        setPageContent(`
            ${pageHeader("Preferences", "Settings", "Tune threshold evaluation and live refresh. Thresholds are stored in the local SQLite state database.")}
            <div class="grid two-grid">
                ${panel("Alert thresholds", "Values are percentages. Alerts require real Prometheus samples and do not fire for missing metrics.", `<form id="settings-form">
                    <div class="form-grid">
                        ${thresholdField("CPU utilization", "cpu_threshold", settings.cpu_threshold, "Host CPU warning threshold (0–100%).")}
                        ${thresholdField("Memory utilization", "memory_threshold", settings.memory_threshold, "Host physical memory warning threshold (0–100%).")}
                        ${thresholdField("Disk utilization", "disk_threshold", settings.disk_threshold, "Highest logical disk warning threshold (0–100%).")}
                        ${thresholdField("Application error rate", "error_rate_threshold", settings.error_rate_threshold, "HTTP 5xx share of requests (0–100%).")}
                    </div>
                    <div class="form-section"><h3>Refresh preferences</h3><div class="form-field"><label for="refresh-seconds">Dashboard auto-refresh interval (seconds)</label><input class="input" id="refresh-seconds" name="refresh_seconds" type="number" min="5" max="300" step="1" value="${escapeHTML(settings.refresh_seconds)}"><p class="form-help">Between 5 and 300 seconds. Prometheus continues scraping on its own schedule.</p></div></div>
                    <div style="margin-top:16px"><button class="button primary" type="submit"><i data-lucide="save"></i>Save settings</button></div>
                </form>`)}
                ${panel("Appearance", "Theme preference is saved in this browser.", `<div class="theme-options"><button class="theme-choice" data-theme-choice="dark"><i data-lucide="moon"></i>Dark</button><button class="theme-choice" data-theme-choice="light"><i data-lucide="sun"></i>Light</button></div>
                    <div class="form-section"><h3>Connected data sources</h3><div class="service-list">
                        <div class="service-row"><span class="service-icon"><i data-lucide="chart-no-axes-combined"></i></span><span class="service-copy"><strong>Prometheus</strong><small>${escapeHTML(currentPrometheusStatus())}</small></span>${statusPill(currentPrometheusState())}</div>
                        <div class="service-row"><span class="service-icon"><i data-lucide="monitor"></i></span><span class="service-copy"><strong>Windows Exporter</strong><small>Native Windows performance counters</small></span>${statusPill(state.overview?.sources?.windows_exporter || "unknown")}</div>
                        <div class="service-row"><span class="service-icon"><i data-lucide="git-branch"></i></span><span class="service-copy"><strong>Jenkins</strong><small>Credentials are configured on the server</small></span>${statusPill(state.overview?.sources?.jenkins || "unknown")}</div>
                    </div></div>
                    <div class="inline-note"><i data-lucide="lock-keyhole"></i><span>Jenkins credentials are environment-only. No settings page API returns credentials or permits container control.</span></div>`)}
            </div>
        `);
        updateThemeChoices();
    }

    function thresholdField(label, key, value, help) {
        return `<div class="form-field"><label for="${escapeHTML(key)}">${escapeHTML(label)} threshold</label><input class="input" id="${escapeHTML(key)}" name="${escapeHTML(key)}" type="number" min="0" max="100" step="1" value="${escapeHTML(value)}" required><p class="form-help">${escapeHTML(help)}</p></div>`;
    }

    function currentPrometheusState() {
        return state.overview ? "up" : "unknown";
    }

    function currentPrometheusStatus() {
        return state.overview ? "Live API reachable" : "No recent overview response";
    }

    function updateThemeChoices() {
        document.querySelectorAll("[data-theme-choice]").forEach((button) => {
            button.classList.toggle("selected", button.dataset.themeChoice === document.documentElement.dataset.theme);
        });
    }

    async function renderPage() {
        const [eyebrow, title] = titles[state.page] || titles.overview;
        document.getElementById("page-eyebrow").textContent = eyebrow;
        document.getElementById("page-title").textContent = title;
        document.querySelectorAll(".nav-item").forEach((item) => {
            item.classList.toggle("active", item.dataset.page === state.page);
            item.setAttribute("aria-current", item.dataset.page === state.page ? "page" : "false");
        });
        content.innerHTML = `<div class="loading-state"><span class="spinner"></span><span>Loading ${escapeHTML(title.toLowerCase())}…</span></div>`;
        try {
            const renderers = {
                overview: renderOverview,
                infrastructure: renderInfrastructure,
                containers: renderContainers,
                application: renderApplication,
                cicd: renderCicd,
                alerts: renderAlerts,
                logs: renderLogs,
                reports: renderReports,
                settings: renderSettings,
            };
            await renderers[state.page]();
            document.getElementById("last-updated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
            refreshIcons();
            updateAlertBadge();
        } catch (error) {
            setPageContent(`${pageHeader("Data unavailable", title, "The dashboard did not substitute demo metrics for unavailable monitoring data.")}${panel("Unable to load this view", escapeHTML(error.message), `<button class="button primary" id="retry-page"><i data-lucide="refresh-cw"></i>Retry</button>`)}`);
            toast(error.message, "error");
        }
    }

    function updateAlertBadge() {
        const count = state.alerts.filter((item) => !item.acknowledged).length;
        const activeCount = state.overview?.unacknowledged_alert_count ?? count;
        const badge = document.getElementById("nav-alert-count");
        badge.textContent = activeCount > 99 ? "99+" : String(activeCount);
        badge.classList.toggle("hidden", activeCount === 0);
        document.getElementById("notification-dot").classList.toggle("hidden", activeCount === 0);
    }

    async function showNotifications() {
        const popover = document.getElementById("notification-popover");
        if (!popover.classList.contains("hidden")) {
            popover.classList.add("hidden");
            return;
        }
        try {
            const data = await api("/api/alerts");
            state.alerts = data.items || [];
            popover.innerHTML = `<h3>Active notifications <span class="tag">${state.alerts.length}</span></h3>${state.alerts.length ? state.alerts.slice(0, 5).map((item) => `<div class="notification-item"><span class="alert-symbol ${escapeHTML(item.severity)}"><i data-lucide="bell-ring"></i></span><div><strong>${escapeHTML(item.title)}</strong><p>${escapeHTML(item.description)}</p></div></div>`).join("") : `<div class="notification-item"><div><strong>No active alerts</strong><p>Threshold alerts will appear when source metrics cross configured levels.</p></div></div>`}<button class="button ghost" data-page="alerts">Open incident center</button>`;
            popover.classList.remove("hidden");
            refreshIcons();
            updateAlertBadge();
        } catch (error) {
            toast(error.message, "error");
        }
    }

    function setTheme(theme) {
        const selected = theme === "light" ? "light" : "dark";
        document.documentElement.dataset.theme = selected;
        localStorage.setItem("infrapulse-theme", selected);
        updateThemeChoices();
        if (state.page === "settings") renderSettings().catch((error) => toast(error.message, "error"));
        else renderPage();
    }

    async function saveSettings(event) {
        event.preventDefault();
        const form = event.currentTarget;
        const payload = Object.fromEntries(new FormData(form).entries());
        for (const [key, value] of Object.entries(payload)) payload[key] = Number(value);
        try {
            const result = await api("/api/settings", {
                method: "POST",
                body: JSON.stringify(payload),
            });
            state.settings = result.settings;
            setCadence(result.settings.refresh_seconds);
            toast("Settings saved.", "success");
            await renderSettings();
        } catch (error) {
            toast(error.message, "error");
        }
    }

    function setCadence(seconds) {
        state.cadence = Number(seconds);
        localStorage.setItem("infrapulse-refresh-seconds", String(state.cadence));
        if (state.refreshTimer) window.clearInterval(state.refreshTimer);
        state.refreshTimer = null;
        const cadenceSelect = document.getElementById("refresh-cadence");
        if (cadenceSelect) {
            if (![...cadenceSelect.options].some((option) => Number(option.value) === state.cadence)) {
                cadenceSelect.add(new Option(`${state.cadence} sec (custom)`, String(state.cadence)));
            }
            cadenceSelect.value = String(state.cadence);
        }
        if (state.cadence <= 0) return;
        state.refreshTimer = window.setInterval(() => {
            if (document.visibilityState === "visible") renderPage();
        }, Math.max(5, state.cadence) * 1000);
    }

    async function acknowledge(id, button) {
        button.disabled = true;
        try {
            await api(`/api/alerts/${encodeURIComponent(id)}/acknowledge`, { method: "POST" });
            toast("Incident acknowledged.", "success");
            await renderPage();
        } catch (error) {
            button.disabled = false;
            toast(error.message, "error");
        }
    }

    function closeMobileNavigation() {
        document.getElementById("sidebar").classList.remove("open");
        document.getElementById("mobile-scrim").classList.remove("visible");
    }

    document.addEventListener("click", async (event) => {
        const pageButton = event.target.closest("[data-page]");
        if (pageButton) {
            state.page = pageButton.dataset.page;
            document.getElementById("notification-popover").classList.add("hidden");
            closeMobileNavigation();
            await renderPage();
            return;
        }
        const detailsButton = event.target.closest("[data-container-detail]");
        if (detailsButton) {
            const row = document.querySelector(`[data-details-row="${detailsButton.dataset.containerDetail}"]`);
            row?.classList.toggle("hidden");
            return;
        }
        const ackButton = event.target.closest("[data-ack-alert]");
        if (ackButton) {
            await acknowledge(ackButton.dataset.ackAlert, ackButton);
            return;
        }
        const themeButton = event.target.closest("[data-theme-choice]");
        if (themeButton) {
            setTheme(themeButton.dataset.themeChoice);
            return;
        }
        if (event.target.closest("#retry-page") || event.target.closest("#refresh-button")) {
            await renderPage();
            return;
        }
        if (event.target.closest("#simulate-error-button")) {
            if (!window.confirm("Send one intentional HTTP 500 response to verify error tracking?")) return;
            try {
                const response = await fetch("/simulate-error", { cache: "no-store" });
                const result = await response.json();
                if (response.status !== 500) throw new Error(`Unexpected response: HTTP ${response.status}`);
                toast(`Test error recorded: ${result.message}`, "success");
                await renderPage();
            } catch (error) {
                toast(error.message, "error");
            }
            return;
        }
        if (event.target.closest("#notification-button")) {
            await showNotifications();
            return;
        }
        if (event.target.closest("#theme-button")) {
            setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
            return;
        }
        if (event.target.closest("#menu-button")) {
            document.getElementById("sidebar").classList.add("open");
            document.getElementById("mobile-scrim").classList.add("visible");
            return;
        }
        if (event.target.closest("#mobile-scrim")) {
            closeMobileNavigation();
            return;
        }
        if (event.target.closest("#apply-log-filters")) {
            try { await refreshLogResults(); } catch (error) { toast(error.message, "error"); }
            return;
        }
        if (event.target.closest("#alert-filter")) {
            const severity = event.target.value;
            document.querySelectorAll("#active-alerts .alert-card").forEach((card) => {
                card.classList.toggle("hidden", severity !== "all" && !card.querySelector(`.status-pill.${CSS.escape(severity)}`));
            });
        }
    });

    document.addEventListener("submit", async (event) => {
        if (event.target.id === "settings-form") {
            await saveSettings(event);
            return;
        }
        if (event.target.id === "report-form") {
            event.preventDefault();
            const kind = document.getElementById("report-kind").value;
            const format = document.getElementById("report-format").value;
            window.location.assign(`/api/reports?kind=${encodeURIComponent(kind)}&format=${encodeURIComponent(format)}`);
        }
    });

    document.getElementById("time-range").addEventListener("change", async (event) => {
        state.range = event.target.value;
        await renderPage();
    });
    document.addEventListener("change", (event) => {
        if (event.target.id === "alert-filter") {
            const severity = event.target.value;
            document.querySelectorAll("#active-alerts .alert-card").forEach((card) => {
                card.classList.toggle("hidden", severity !== "all" && !card.querySelector(`.status-pill.${CSS.escape(severity)}`));
            });
        }
    });
    document.getElementById("refresh-cadence").addEventListener("change", (event) => {
        setCadence(Number(event.target.value));
        toast(state.cadence ? `Auto-refresh set to ${state.cadence} seconds.` : "Auto-refresh paused.");
    });
    document.getElementById("mobile-scrim").addEventListener("click", closeMobileNavigation);
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            closeMobileNavigation();
            document.getElementById("notification-popover").classList.add("hidden");
        }
    });

    document.documentElement.dataset.theme = localStorage.getItem("infrapulse-theme") || "dark";
    setCadence(state.cadence);
    renderPage();
})();

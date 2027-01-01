const metricDefinitions = [
  { label: "CPU", read: (tick) => tick.cpu?.total_usage_pct },
  { label: "GPU", read: (tick) => tick.gpu?.[0]?.gpu_utilization_pct },
  { label: "RAM", read: (tick) => tick.ram?.used_pct },
  { label: "GPU MEM", read: (tick) => tick.gpu?.[0]?.gpu_memory_utilization_pct },
  { label: "Disk", read: (tick) => tick.storage?.partitions?.[0]?.used_pct },
  {
    label: "Temp",
    suffix: "°C",
    read: (tick) => tick.temperatures_c?.cpu_package ?? tick.cpu?.temperature_c,
  },
];

function isValidMetric(value) {
  return value !== null && value !== undefined && Number.isFinite(Number(value));
}

function metricColor(value, isTemperature = false) {
  if (!isValidMetric(value)) return "#9aa3ad";
  const number = Number(value);
  if (isTemperature) {
    if (number >= 85) return "#c23b2e";
    if (number >= 70) return "#c76a12";
    return "#1f8a4c";
  }
  if (number >= 85) return "#c23b2e";
  if (number >= 65) return "#c76a12";
  return "#1f8a4c";
}

function ring(pct, color) {
  const r = 11;
  const circumference = 2 * Math.PI * r;
  const safePct = isValidMetric(pct)
    ? Math.min(100, Math.max(0, Number(pct)))
    : 0;
  const offset = circumference * (1 - safePct / 100);

  return `
    <svg class="ring" viewBox="0 0 28 28" aria-hidden="true">
      <circle cx="14" cy="14" r="${r}" fill="none" stroke="#e2e5ea" stroke-width="2.6"/>
      <circle cx="14" cy="14" r="${r}" fill="none" stroke="${color}" stroke-width="2.6"
        stroke-linecap="round" stroke-dasharray="${circumference}" stroke-dashoffset="${offset}"
        transform="rotate(-90 14 14)"/>
    </svg>`;
}

function renderMetrics(tick) {
  const container = document.getElementById("metrics");
  if (!container) return;

  container.innerHTML = metricDefinitions.map((metric) => {
    const rawValue = tick ? metric.read(tick) : null;
    const available = isValidMetric(rawValue);
    const value = available ? Number(rawValue) : null;
    const color = metricColor(value, metric.suffix === "°C");
    const displayValue = available
      ? `${value.toFixed(0)}${metric.suffix || "%"}`
      : "—";

    return `
      <div class="metric">
        ${ring(value, color)}
        <div class="metric-text">
          <span class="metric-value">${displayValue}</span>
          <span class="metric-label">${metric.label}</span>
        </div>
      </div>`;
  }).join("");
}

function formatRate(kbps) {
  if (!isValidMetric(kbps)) return "—";
  const value = Number(kbps);
  if (value >= 1024) return `${(value / 1024).toFixed(2)} MB/s`;
  return `${value.toFixed(2)} KB/s`;
}

function renderNetwork(tick) {
  const throughput = tick.network?.throughput || {};
  const latency = tick.network?.latency?.latency_ms;

  document.getElementById("netDownload").textContent =
    `↓ ${formatRate(throughput.download_kbps)}`;
  document.getElementById("netUpload").textContent =
    `↑ ${formatRate(throughput.upload_kbps)}`;
  document.getElementById("netLatency").textContent =
    isValidMetric(latency) ? `${Number(latency).toFixed(0)} ms` : "— ms";
}

function setConnectionStatus(socketConnected, lhmAvailable = null) {
  const indicator = document.querySelector(".state-ring");
  if (!indicator) return;

  indicator.classList.remove("is-live", "is-warning", "is-offline");

  if (!socketConnected) {
    indicator.classList.add("is-offline");
    indicator.title = "Telemetry server disconnected";
    return;
  }

  if (lhmAvailable === true) {
    indicator.classList.add("is-live");
    indicator.title = "Live telemetry connected; hardware sensors available";
  } else {
    indicator.classList.add("is-warning");
    indicator.title = lhmAvailable === false
      ? "Telemetry stream connected, but LibreHardwareMonitor is unavailable"
      : "Telemetry stream connected; checking hardware sensors";
  }
}

function renderTelemetry(tick) {
  renderMetrics(tick);
  renderNetwork(tick);
  setConnectionStatus(true, tick.sources?.lhm_available);
}

// ---------------------------------------------------------------------
// Insights panel (Phase 4 UI preparation)
//
// This is UI scaffolding only — there is no detection logic here yet.
// MOCK_INSIGHTS_ISSUES below is hand-written preview data, not derived
// from live telemetry, and is clearly labeled as such in the panel
// ("Preview — mock data"). A future Phase 4 backend can compute real
// issues from the telemetry this dashboard already receives and render
// them by calling renderInsights(realIssues) — the markup and styling
// don't need to change.
// ---------------------------------------------------------------------

const SEVERITY_LABEL = { critical: "Critical", warning: "Warning", info: "Info" };
const STATUS_LABEL = { critical: "Critical", warning: "Warning", healthy: "Healthy" };

const MOCK_INSIGHTS_ISSUES = [
  {
    id: "disk-93",
    severity: "critical",
    category: "Storage",
    title: "Disk usage approaching capacity",
    evidence: "System drive at 93% used",
    recommendation: "Free up space, or move large files to another drive.",
  },
  {
    id: "gpu-hot",
    severity: "warning",
    category: "GPU",
    title: "GPU running hot under load",
    evidence: "Utilization 82%, temperature 71°C",
    recommendation: "Increase fan speed to 85%, or improve case airflow.",
  },
];

function overallInsightsStatus(issues) {
  if (issues.some((i) => i.severity === "critical")) return "critical";
  if (issues.some((i) => i.severity === "warning")) return "warning";
  return "healthy";
}

function renderInsights(issues) {
  const statusDot = document.getElementById("statusDot");
  const statusText = document.getElementById("statusText");
  const issuesCount = document.getElementById("issuesCount");
  const list = document.getElementById("issueList");
  const empty = document.getElementById("insightsEmpty");
  const recommendationRow = document.getElementById("recommendationRow");
  const recAction = document.getElementById("recAction");
  const flag = document.getElementById("aiFlag");
  if (!statusDot || !statusText || !issuesCount || !list || !empty || !recommendationRow || !recAction) return;

  const status = overallInsightsStatus(issues);
  statusDot.className = `status-dot status-${status}`;
  statusText.textContent = STATUS_LABEL[status];
  issuesCount.textContent = issues.length === 0
    ? "No active issues"
    : `${issues.length} active issue${issues.length > 1 ? "s" : ""}`;

  if (flag) flag.style.display = issues.length > 0 ? "inline-block" : "none";

  if (issues.length === 0) {
    list.style.display = "none";
    recommendationRow.style.display = "none";
    empty.style.display = "flex";
    return;
  }

  list.style.display = "flex";
  empty.style.display = "none";
  recommendationRow.style.display = "flex";

  list.innerHTML = issues.map((issue) => `
    <div class="issue">
      <span class="tag ${issue.severity}">${SEVERITY_LABEL[issue.severity] || "Info"}</span>
      <span class="issue-category">${issue.category}</span>
      <span class="issue-text">${issue.title} — ${issue.evidence}</span>
    </div>
  `).join("");

  const [top, ...rest] = issues;
  recAction.innerHTML = `<span class="lead">Recommended —</span> ${top.recommendation}`
    + (rest.length > 0 ? ` <span class="rec-more">+${rest.length} more</span>` : "");
}

const hud = document.getElementById("hud");
const chevron = document.getElementById("chevron");

const tabFan = document.getElementById("tabFan");
const tabAI = document.getElementById("tabAI");
const panelFan = document.getElementById("panelFan");
const panelAI = document.getElementById("panelAI");

tabFan.addEventListener("click", () => {
  tabFan.classList.add("active");
  tabAI.classList.remove("active");
  panelFan.style.display = "block";
  panelAI.style.display = "none";
});

tabAI.addEventListener("click", () => {
  tabAI.classList.add("active");
  tabFan.classList.remove("active");
  panelAI.style.display = "block";
  panelFan.style.display = "none";
});

const modeAuto = document.getElementById("modeAuto");
const modeManual = document.getElementById("modeManual");
const fanNote = document.getElementById("fanNote");
const sliders = document.querySelectorAll(".zone-slider");

modeAuto.addEventListener("click", () => {
  modeAuto.classList.add("active");
  modeManual.classList.remove("active");
  sliders.forEach((slider) => { slider.disabled = true; });
  fanNote.textContent = "Auto mode adjusts speed from temperature. Switch to Manual to set each zone yourself.";
});
modeManual.addEventListener("click", () => {
  modeManual.classList.add("active");
  modeAuto.classList.remove("active");
  sliders.forEach((slider) => { slider.disabled = false; });
  fanNote.textContent = "Manual mode holds each fan at the speed you set, regardless of temperature.";
});

sliders.forEach((slider) => {
  slider.addEventListener("input", () => {
    slider.nextElementSibling.textContent = slider.value + "%";
  });
});

document.getElementById("winMinBtn").addEventListener("click", () => {
  if (window.visyst && typeof window.visyst.minimizeWindow === "function") {
    window.visyst.minimizeWindow();
  }
});

function syncWindowHeight() {
  if (!(window.visyst && typeof window.visyst.resizeWindow === "function")) return;
  // .panel's max-height transition takes 200ms (see style.css); wait for it
  // to settle before measuring, so the window shrinks/grows to fit exactly.
  setTimeout(() => {
    window.visyst.resizeWindow(Math.ceil(hud.getBoundingClientRect().height));
  }, 220);
}

document.getElementById("minBtn").addEventListener("click", () => {
  hud.classList.toggle("minimized");
  chevron.setAttribute(
    "points",
    hud.classList.contains("minimized") ? "6 9 12 15 18 9" : "18 15 12 9 6 15"
  );
  syncWindowHeight();
});

document.getElementById("closeBtn").addEventListener("click", () => {
  if (window.visyst && typeof window.visyst.closeWindow === "function") {
    window.visyst.closeWindow();
  } else {
    hud.style.transition = "opacity .15s ease, transform .15s ease";
    hud.style.opacity = "0";
    hud.style.transform = "translateY(-8px)";
    setTimeout(() => { hud.style.display = "none"; }, 150);
  }
});

// The renderer is sandboxed and may connect only to this loopback WebSocket.
const TELEMETRY_WS_URL = "ws://127.0.0.1:8765/ws/telemetry";
let telemetrySocket = null;
let reconnectTimer = null;
let reconnectDelayMs = 1000;

function connectTelemetry() {
  if (telemetrySocket && (
    telemetrySocket.readyState === WebSocket.OPEN ||
    telemetrySocket.readyState === WebSocket.CONNECTING
  )) {
    return;
  }

  setConnectionStatus(false);

  try {
    telemetrySocket = new WebSocket(TELEMETRY_WS_URL);
  } catch (error) {
    scheduleReconnect();
    return;
  }

  telemetrySocket.addEventListener("open", () => {
    reconnectDelayMs = 1000;
    setConnectionStatus(true, null);
  });

  telemetrySocket.addEventListener("message", (event) => {
    try {
      const tick = JSON.parse(event.data);
      renderTelemetry(tick);
    } catch (error) {
      console.error("[Visyst] Ignored invalid telemetry message:", error);
    }
  });

  telemetrySocket.addEventListener("error", () => {
    setConnectionStatus(false);
    telemetrySocket.close();
  });

  telemetrySocket.addEventListener("close", () => {
    telemetrySocket = null;
    setConnectionStatus(false);
    scheduleReconnect();
  });
}

function scheduleReconnect() {
  if (reconnectTimer !== null) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectTelemetry();
  }, reconnectDelayMs);
  reconnectDelayMs = Math.min(reconnectDelayMs * 2, 10000);
}

renderMetrics(null);
setConnectionStatus(false);
connectTelemetry();
renderInsights(MOCK_INSIGHTS_ISSUES);

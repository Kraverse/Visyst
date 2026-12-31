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

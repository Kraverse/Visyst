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
  renderInsights(tick.intelligence);
}

// ---------------------------------------------------------------------
// Live Insights panel (Phase 4)
// ---------------------------------------------------------------------

const SEVERITY_LABEL = { critical: "Critical", warning: "Warning", info: "Info" };
const STATUS_LABEL = { critical: "Critical", warning: "Warning", healthy: "Healthy" };

function formatIssueEvidence(evidence) {
  if (!evidence || typeof evidence !== "object") return String(evidence || "Evidence recorded");
  const parts = [];
  if (isValidMetric(evidence.value)) {
    parts.push(Number(evidence.value).toFixed(1) + (evidence.unit || ""));
  }
  if (isValidMetric(evidence.observed_duration_seconds)) {
    parts.push(Number(evidence.observed_duration_seconds).toFixed(0) + "s sustained");
  }
  if (evidence.memory_type === "shared") parts.push("shared GPU memory");
  if (isValidMetric(evidence.used_mb) && isValidMetric(evidence.total_mb)) {
    parts.push(Number(evidence.used_mb).toFixed(0) + " / " + Number(evidence.total_mb).toFixed(0) + " MB");
  } else if (isValidMetric(evidence.available_mb)) {
    parts.push(Number(evidence.available_mb).toFixed(0) + " MB available");
  }
  if (isValidMetric(evidence.free_gb)) parts.push(Number(evidence.free_gb).toFixed(1) + " GB free");
  if (evidence.mountpoint) parts.push(String(evidence.mountpoint));
  if (evidence.gpu_name && !parts.includes(String(evidence.gpu_name))) parts.push(String(evidence.gpu_name));
  return parts.join(" · ") || "Sensor evidence recorded";
}

function renderProcessSummary(processAnalysis) {
  const node = document.getElementById("processSummary");
  if (!node) return;
  if (!processAnalysis || !processAnalysis.sampled_process_count) {
    node.textContent = "Process snapshot — waiting for process samples";
    node.title = "Process metrics are unavailable until the local collector reports them.";
    return;
  }
  const cpu = processAnalysis.top_cpu;
  const memory = processAnalysis.top_memory;
  const cpuText = cpu
    ? String(cpu.name) + " (" + (isValidMetric(cpu.cpu_pct) ? Number(cpu.cpu_pct).toFixed(0) + "%" : "CPU n/a") + ")"
    : "—";
  const memoryText = memory
    ? String(memory.name) + " (" + (isValidMetric(memory.memory_mb) ? Number(memory.memory_mb).toFixed(0) + " MB" : "memory n/a") + ")"
    : "—";
  const notable = Array.isArray(processAnalysis.notable_during_pressure) ? processAnalysis.notable_during_pressure : [];
  const contextText = notable.length ? " · observed during pressure: " + notable.slice(0, 2).map(function (item) { return item.name; }).join(", ") : "";
  node.textContent = "Top sampled processes — CPU: " + cpuText + " · Memory: " + memoryText + contextText;
  node.title = processAnalysis.ranking_scope || "Process rankings are based on the collector's sampled process set.";
}

function renderInsights(intelligence) {
  const statusDot = document.getElementById("statusDot");
  const statusText = document.getElementById("statusText");
  const issuesCount = document.getElementById("issuesCount");
  const list = document.getElementById("issueList");
  const empty = document.getElementById("insightsEmpty");
  const recommendationRow = document.getElementById("recommendationRow");
  const recAction = document.getElementById("recAction");
  const flag = document.getElementById("aiFlag");
  const meta = document.getElementById("insightsMeta");

  renderProcessSummary(intelligence && intelligence.process_analysis);

  if (!statusDot || !statusText || !issuesCount || !list || !empty || !recommendationRow || !recAction) return;
  if (!intelligence || !Array.isArray(intelligence.issues)) {
    statusDot.className = "status-dot";
    statusText.textContent = "Waiting for analysis";
    issuesCount.textContent = "Intelligence data unavailable";
    list.replaceChildren();
    list.style.display = "none";
    empty.style.display = "none";
    recommendationRow.style.display = "none";
    if (flag) flag.style.display = "none";
    if (meta) meta.textContent = "Waiting for live telemetry";
    return;
  }

  const issues = intelligence.issues;
  const status = ["healthy", "warning", "critical"].includes(intelligence.overall_status)
    ? intelligence.overall_status
    : (issues.some((item) => item.severity === "critical") ? "critical"
      : issues.length ? "warning" : "healthy");
  statusDot.className = "status-dot status-" + status;
  statusText.textContent = STATUS_LABEL[status];
  const count = Number.isFinite(intelligence.active_issue_count) ? intelligence.active_issue_count : issues.length;
  issuesCount.textContent = count + " active issue" + (count === 1 ? "" : "s");
  if (flag) flag.style.display = status === "healthy" ? "none" : "inline-block";
  if (meta) meta.textContent = intelligence.summary || "Based on available local telemetry";

  list.replaceChildren();
  if (issues.length === 0) {
    list.style.display = "none";
    recommendationRow.style.display = "none";
    empty.style.display = "flex";
    return;
  }

  list.style.display = "flex";
  empty.style.display = "none";
  recommendationRow.style.display = "flex";

  for (const issue of issues) {
    const row = document.createElement("div");
    row.className = "issue";

    const severity = document.createElement("span");
    const severityClass = issue.severity === "warning" ? "warn" : (issue.severity || "info");
    severity.className = "tag " + severityClass;
    severity.textContent = SEVERITY_LABEL[issue.severity] || "Info";

    const category = document.createElement("span");
    category.className = "issue-category";
    category.textContent = String(issue.category || "System");

    const details = document.createElement("span");
    details.className = "issue-text";
    const evidence = formatIssueEvidence(issue.evidence);
    const cause = Array.isArray(issue.probable_causes) && issue.probable_causes.length
      ? " · " + issue.probable_causes[0]
      : "";
    details.textContent = String(issue.title || "Performance observation") + " — " + evidence + cause;
    details.title = details.textContent;

    row.append(severity, category, details);
    list.appendChild(row);
  }

  const top = issues[0];
  recAction.replaceChildren();
  const lead = document.createElement("span");
  lead.className = "lead";
  lead.textContent = "Recommended —";
  recAction.append(lead, document.createTextNode(" " + (top.recommendation || "Review the evidence above.")));
  if (issues.length > 1) {
    const more = document.createElement("span");
    more.className = "rec-more";
    more.textContent = " +" + (issues.length - 1) + " more";
    recAction.appendChild(more);
  }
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
renderInsights(null);


// ---------------------------------------------------------------------
// Phase 5 — on-demand Groq assistant (server-side key; read-only tools)
// ---------------------------------------------------------------------
const AI_API_BASE_URL = "http://127.0.0.1:8765";
const aiChatToggle = document.getElementById("aiChatToggle");
const aiChatBody = document.getElementById("aiChatBody");
const aiChatStatus = document.getElementById("aiServiceStatus");
const aiChatForm = document.getElementById("aiChatForm");
const aiChatInput = document.getElementById("aiChatInput");
const aiChatSend = document.getElementById("aiChatSend");
const aiChatMessages = document.getElementById("aiChatMessages");
let aiConversation = [];
let aiConfigured = false;
let aiRequestPending = false;
let aiStatusRetryTimer = null;

function appendAIMessage(role, content, meta) {
  if (!aiChatMessages) return;
  const item = document.createElement("div");
  item.className = "ai-message ai-message-" + role;
  const label = document.createElement("span");
  label.className = "ai-message-label";
  label.textContent = role === "user" ? "You" : "Visyst AI";
  const body = document.createElement("p");
  body.className = "ai-message-content";
  body.textContent = String(content || "");
  item.append(label, body);
  if (meta) {
    const note = document.createElement("span");
    note.className = "ai-message-meta";
    note.textContent = String(meta);
    item.appendChild(note);
  }
  aiChatMessages.appendChild(item);
  aiChatMessages.scrollTop = aiChatMessages.scrollHeight;
}

async function refreshAIStatus() {
  if (!aiChatStatus) return;
  try {
    const response = await fetch(AI_API_BASE_URL + "/api/ai/status");
    if (!response.ok) throw new Error("AI status endpoint is unavailable");
    const status = await response.json();
    aiConfigured = status.configured === true;
    aiChatStatus.textContent = aiConfigured
      ? "Groq ready · " + String(status.model || "configured")
      : "Add GROQ_API_KEY to enable";
    if (aiChatInput) {
      aiChatInput.disabled = !aiConfigured;
      aiChatInput.placeholder = aiConfigured ? "Ask about your PC…" : "Configure GROQ_API_KEY first";
    }
    if (aiChatSend) aiChatSend.disabled = !aiConfigured;
  } catch (error) {
    aiConfigured = false;
    aiChatStatus.textContent = "Connecting to local AI service…";
    if (aiChatInput) aiChatInput.disabled = true;
    if (aiChatSend) aiChatSend.disabled = true;
    // Electron starts the Python API asynchronously after creating the window.
    // Retry while that local service is still coming online.
    if (aiStatusRetryTimer === null) {
      aiStatusRetryTimer = setTimeout(() => {
        aiStatusRetryTimer = null;
        refreshAIStatus();
      }, 1500);
    }
  }
}

if (aiChatToggle && aiChatBody) {
  aiChatToggle.addEventListener("click", () => {
    const opening = aiChatBody.hidden;
    aiChatBody.hidden = !opening;
    aiChatToggle.setAttribute("aria-expanded", String(opening));
    if (opening && aiChatInput && aiConfigured) aiChatInput.focus();
    syncWindowHeight();
  });
}

if (aiChatForm) {
  aiChatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = aiChatInput ? aiChatInput.value.trim() : "";
    if (!question || aiRequestPending || !aiConfigured) return;

    const priorHistory = aiConversation.slice(-8);
    aiConversation.push({ role: "user", content: question });
    appendAIMessage("user", question);
    if (aiChatInput) aiChatInput.value = "";
    aiRequestPending = true;
    if (aiChatSend) aiChatSend.disabled = true;
    if (aiChatStatus) aiChatStatus.textContent = "Thinking…";

    try {
      const response = await fetch(AI_API_BASE_URL + "/api/ai/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: question, history: priorHistory }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "The AI request failed.");
      const answer = String(payload.answer || "Visyst received an empty answer.");
      const tools = Array.isArray(payload.tools_used) ? payload.tools_used : [];
      const meta = "Groq · " + String(payload.model || "model") +
        (tools.length ? " · read " + tools.join(", ") : "");
      appendAIMessage("assistant", answer, meta);
      aiConversation.push({ role: "assistant", content: answer });
      aiConversation = aiConversation.slice(-12);
      if (aiChatStatus) aiChatStatus.textContent = "Groq ready · on-demand";
    } catch (error) {
      const message = error instanceof Error ? error.message : "The AI request failed.";
      appendAIMessage("assistant", message);
      if (aiChatStatus) aiChatStatus.textContent = "Request unavailable";
    } finally {
      aiRequestPending = false;
      if (aiChatSend) aiChatSend.disabled = !aiConfigured;
      if (aiChatInput && aiConfigured) aiChatInput.focus();
      syncWindowHeight();
    }
  });
}

refreshAIStatus();

const metricDefinitions = [
  { id: "cpu", label: "CPU", read: (tick) => tick.cpu?.total_usage_pct, title: "CPU utilization." },
  { id: "gpu", label: "GPU", read: (tick) => tick.gpu?.[0]?.gpu_utilization_pct, title: "GPU engine utilization. Windows GPU counters are a fallback when supported." },
  { id: "ram", label: "RAM", read: (tick) => tick.ram?.used_pct, title: "System RAM usage." },
  { id: "gpuMemory", label: "GPU MEM", read: (tick) => tick.gpu?.[0]?.gpu_memory_utilization_pct, title: "GPU memory use. Intel integrated graphics use shared system RAM, not dedicated VRAM." },
  { id: "disk", label: "Disk", read: (tick) => tick.storage?.partitions?.[0]?.used_pct, title: "Usage of the first reported storage partition." },
  { id: "temperature", label: "CPU TEMP", suffix: "°C", read: (tick) => tick.temperatures_c?.cpu_package ?? tick.cpu?.temperature_c, title: "CPU package temperature. Requires a real hardware sensor exposed by the driver or LibreHardwareMonitor." },
];

function missingMetricLabel(metric, tick) {
  if (!tick) return "—";
  if (metric.id === "temperature" && tick.sources?.lhm_available !== true) return "LHM OFF";
  return "N/A";
}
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
    const gpuMemoryUsed = metric.id === "gpuMemory" ? tick?.gpu?.[0]?.gpu_memory_used_mb : null;
    const hasGpuMemoryUsage = isValidMetric(gpuMemoryUsed);
    const displayValue = available
      ? value.toFixed(0) + (metric.suffix || "%")
      : (metric.id === "gpuMemory" && hasGpuMemoryUsage
          ? (Number(gpuMemoryUsed) >= 1024
              ? (Number(gpuMemoryUsed) / 1024).toFixed(1) + " GB"
              : Number(gpuMemoryUsed).toFixed(0) + " MB")
          : missingMetricLabel(metric, tick));
    const title = metric.id === "gpuMemory" && tick?.gpu?.[0]?.gpu_memory_type === "shared"
      ? "Shared system memory used by the Intel integrated GPU. This is not dedicated VRAM."
      : metric.title;

    return '<div class="metric" title="' + title + '">' +
      ring(value, color) +
      '<div class="metric-text">' +
        '<span class="metric-value">' + displayValue + '</span>' +
        '<span class="metric-label">' + metric.label + '</span>' +
      '</div>' +
    '</div>';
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
  renderCoolingStatus(tick);
  renderNetwork(tick);
  setConnectionStatus(true, tick.sources?.lhm_available);
  renderInsights(tick.intelligence);
  renderProcessActions(tick.top_processes);
  renderRuntimeOverhead(tick.runtime_overhead);
  renderSensorStatus(tick);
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

function renderRuntimeOverhead(overhead) {
  const node = document.getElementById("runtimeOverheadSummary");
  if (!node) return;
  const cpu = overhead && overhead.cpu_pct_single_core;
  const memory = overhead && overhead.memory_mb;
  node.textContent = "Visyst runtime overhead — CPU " +
    (isValidMetric(cpu) ? Number(cpu).toFixed(1) + "% of one core" : "—") +
    " · RAM " + (isValidMetric(memory) ? Number(memory).toFixed(1) + " MB" : "—");
  node.title = "Live measurement of this Python monitoring service. CPU is expressed as a one-logical-core equivalent.";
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

function renderSensorStatus(tick) {
  const node = document.getElementById("sensorStatus");
  if (!node) return;
  const lhm = tick?.sources?.lhm_available === true;
  const windowsGpu = tick?.sources?.windows_gpu_counters_available === true;
  const hasGpu = Array.isArray(tick?.gpu) && tick.gpu.length > 0;
  const parts = [];
  if (windowsGpu) parts.push("GPU: Windows performance counters");
  else if (hasGpu) parts.push("GPU: hardware provider");
  else parts.push("GPU counters unavailable");
  parts.push(lhm ? "LHM connected" : "LHM offline — temperature sensors require LHM");
  node.textContent = parts.join(" · ");
}

function renderCoolingStatus(tick) {
  const temperatureNode = document.getElementById("coolingCpuTemp");
  const sensorNode = document.getElementById("coolingFanSensor");
  const readingsNode = document.getElementById("coolingFanReadings");
  if (!temperatureNode || !sensorNode || !readingsNode) return;

  const temperature = tick?.temperatures_c?.cpu_package ?? tick?.cpu?.temperature_c;
  temperatureNode.textContent = isValidMetric(temperature)
    ? Number(temperature).toFixed(0) + "°C"
    : "Unavailable";

  const fans = Array.isArray(tick?.fans) ? tick.fans.filter((fan) =>
    fan && isValidMetric(fan.rpm) && Number(fan.rpm) >= 0
  ) : [];
  const lhmAvailable = tick?.sources?.lhm_available === true;
  sensorNode.textContent = fans.length
    ? fans.length + " detected"
    : (lhmAvailable ? "No RPM sensor exposed" : "Not reported (LHM offline)");

  const noteNode = document.getElementById("coolingNote");
  if (noteNode) {
    if (!lhmAvailable) {
      noteNode.textContent = "Temperature and fan sensors are not connected. Start LibreHardwareMonitor, open Options > Remote Web Server, enable it, then save its JSON URL under Ask Visyst > Local setup.";
    } else if (!isValidMetric(temperature)) {
      noteNode.textContent = "LibreHardwareMonitor is connected, but this laptop or driver is not exposing a CPU package temperature sensor. Visyst will not invent a temperature.";
    } else {
      noteNode.textContent = "CPU temperature is a read-only hardware sensor. Fan speed control is not exposed by this laptop, so Visyst will not write to firmware or embedded-controller registers.";
    }
  }

  readingsNode.replaceChildren();
  readingsNode.hidden = fans.length === 0;
  for (const fan of fans) {
    const row = document.createElement("div");
    row.className = "cooling-fan-reading";
    const label = document.createElement("span");
    label.textContent = String(fan.name || "Fan");
    const value = document.createElement("strong");
    value.textContent = Math.round(Number(fan.rpm)).toLocaleString() + " RPM";
    row.append(label, value);
    readingsNode.appendChild(row);
  }
}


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
  const body = document.createElement("div");
  body.className = "ai-message-content";
  if (role === "assistant") {
    renderSafeMarkdown(body, String(content || ""));
  } else {
    body.textContent = String(content || "");
  }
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

function appendInlineMarkdown(parent, source) {
  const text = String(source || "");
  const codeMarker = String.fromCharCode(96);
  let position = 0;

  function appendText(value) {
    if (value) parent.appendChild(document.createTextNode(value));
  }
  function findClosing(marker, from) {
    return text.indexOf(marker, from);
  }

  while (position < text.length) {
    let node = null;
    let end = position;

    if (text.startsWith("**", position) || text.startsWith("__", position)) {
      const marker = text.slice(position, position + 2);
      const close = findClosing(marker, position + 2);
      if (close > position + 2) {
        node = document.createElement("strong");
        appendInlineMarkdown(node, text.slice(position + 2, close));
        end = close + 2;
      }
    } else if (text.startsWith("~~", position)) {
      const close = findClosing("~~", position + 2);
      if (close > position + 2) {
        node = document.createElement("del");
        appendInlineMarkdown(node, text.slice(position + 2, close));
        end = close + 2;
      }
    } else if (text[position] === codeMarker) {
      const close = findClosing(codeMarker, position + 1);
      if (close > position + 1) {
        node = document.createElement("code");
        node.textContent = text.slice(position + 1, close);
        end = close + 1;
      }
    } else if (text[position] === "*" || text[position] === "_") {
      const marker = text[position];
      const close = findClosing(marker, position + 1);
      if (close > position + 1 && text[position + 1] !== " ") {
        node = document.createElement("em");
        appendInlineMarkdown(node, text.slice(position + 1, close));
        end = close + 1;
      }
    } else if (text[position] === "[") {
      const labelEnd = text.indexOf("](", position + 1);
      const urlEnd = labelEnd >= 0 ? text.indexOf(")", labelEnd + 2) : -1;
      if (labelEnd > position + 1 && urlEnd > labelEnd + 2) {
        const href = text.slice(labelEnd + 2, urlEnd);
        try {
          const parsed = new URL(href);
          if (parsed.protocol === "https:" || parsed.protocol === "http:") {
            node = document.createElement("a");
            node.href = parsed.href;
            node.target = "_blank";
            node.rel = "noopener noreferrer";
            node.textContent = text.slice(position + 1, labelEnd);
            end = urlEnd + 1;
          }
        } catch (error) {
          node = null;
        }
      }
    }

    if (node) {
      parent.appendChild(node);
      position = end;
      continue;
    }

    const plainStart = position;
    position += 1;
    while (position < text.length) {
      const char = text[position];
      if (char === codeMarker || char === "[" || char === "*" || char === "_" || char === "~") break;
      position += 1;
    }
    appendText(text.slice(plainStart, position));
  }
}

function splitMarkdownTableRow(line) {
  return String(line || "").trim().replace(/^\|/, "").replace(/\|$/, "")
    .split("|").map((cell) => cell.trim());
}

function renderSafeMarkdown(container, markdown) {
  const lines = String(markdown || "").replace(/\r\n?/g, "\n").split("\n");
  let index = 0;

  function isTableSeparator(line) {
    const cells = splitMarkdownTableRow(line);
    return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
  }
  function isBlockStart(line) {
    return /^(#{1,3}\s|\s*[-*+]\s+|\s*\d+\.\s+|>\s?|\s*```|\s*---+\s*$)/.test(line);
  }

  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) { index += 1; continue; }

    if (/^\s*```/.test(line)) {
      index += 1;
      const codeLines = [];
      while (index < lines.length && !/^\s*```/.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      const pre = document.createElement("pre");
      const code = document.createElement("code");
      code.textContent = codeLines.join("\n");
      pre.appendChild(code);
      container.appendChild(pre);
      continue;
    }

    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      const node = document.createElement("h" + heading[1].length);
      appendInlineMarkdown(node, heading[2]);
      container.appendChild(node);
      index += 1;
      continue;
    }

    if (/^\s*---+\s*$/.test(line)) {
      container.appendChild(document.createElement("hr"));
      index += 1;
      continue;
    }

    if (index + 1 < lines.length && line.includes("|") && isTableSeparator(lines[index + 1])) {
      const headers = splitMarkdownTableRow(line);
      const table = document.createElement("table");
      table.className = "ai-markdown-table";
      const thead = document.createElement("thead");
      const headerRow = document.createElement("tr");
      headers.forEach((value) => {
        const cell = document.createElement("th");
        appendInlineMarkdown(cell, value);
        headerRow.appendChild(cell);
      });
      thead.appendChild(headerRow);
      table.appendChild(thead);
      index += 2;
      const tbody = document.createElement("tbody");
      while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
        const values = splitMarkdownTableRow(lines[index]);
        const row = document.createElement("tr");
        headers.forEach((_value, cellIndex) => {
          const cell = document.createElement("td");
          appendInlineMarkdown(cell, values[cellIndex] || "");
          row.appendChild(cell);
        });
        tbody.appendChild(row);
        index += 1;
      }
      table.appendChild(tbody);
      container.appendChild(table);
      continue;
    }

    const listMatch = line.match(/^\s*([-*+]\s+|\d+\.\s+)(.*)$/);
    if (listMatch) {
      const ordered = /^\s*\d+\./.test(line);
      const list = document.createElement(ordered ? "ol" : "ul");
      const matcher = ordered ? /^\s*\d+\.\s+(.*)$/ : /^\s*[-*+]\s+(.*)$/;
      while (index < lines.length) {
        const itemMatch = lines[index].match(matcher);
        if (!itemMatch) break;
        const item = document.createElement("li");
        appendInlineMarkdown(item, itemMatch[1]);
        list.appendChild(item);
        index += 1;
      }
      container.appendChild(list);
      continue;
    }

    if (/^>\s?/.test(line)) {
      const quote = document.createElement("blockquote");
      const quoteLines = [];
      while (index < lines.length && /^>\s?/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^>\s?/, ""));
        index += 1;
      }
      appendInlineMarkdown(quote, quoteLines.join(" "));
      container.appendChild(quote);
      continue;
    }

    const paragraphLines = [];
    while (index < lines.length && lines[index].trim() && !isBlockStart(lines[index])) {
      paragraphLines.push(lines[index]);
      index += 1;
    }
    if (!paragraphLines.length) {
      paragraphLines.push(lines[index]);
      index += 1;
    }
    const paragraph = document.createElement("p");
    appendInlineMarkdown(paragraph, paragraphLines.join(" "));
    container.appendChild(paragraph);
  }
}


const OPTIMIZATION_API_BASE_URL = AI_API_BASE_URL + "/api/optimization";
const optimizationSection = document.getElementById("optimizationSection");
if (optimizationSection) {
  optimizationSection.addEventListener("toggle", syncWindowHeight);
}

const LOCAL_ACTION_HEADERS = {
  "Content-Type": "application/json",
  "X-Visyst-Local-Action": "explicit-user-approval",
};
let optimizationSupported = false;
let optimizationStatusLoaded = false;
let latestProcessSnapshot = [];

function makeActionButton(label, onClick, className) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className || "optimization-button";
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}

const UI_PROTECTED_PROCESS_NAMES = new Set([
  "system", "systemidleprocess", "registry", "memorycompression",
  "memcompression", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
  "lsass.exe", "winlogon.exe", "svchost.exe", "fontdrvhost.exe", "dwm.exe",
  "explorer.exe", "electron.exe", "visyst.exe", "librehardwaremonitor.exe",
  "wmiprvse.exe",
]);

function renderProcessActions(processes) {
  const container = document.getElementById("optimizationCandidates");
  if (!container) return;
  latestProcessSnapshot = Array.isArray(processes) ? processes : [];
  container.replaceChildren();

  if (!optimizationStatusLoaded) {
    container.textContent = "Checking Windows action support…";
    return;
  }
  if (!optimizationSupported) {
    container.textContent = "Process actions are unavailable on this platform.";
    return;
  }

  const ranked = latestProcessSnapshot
    .filter((item) => item && Number.isInteger(item.pid) && item.pid > 0 && item.name)
    .slice()
    .sort((a, b) => Math.max(Number(b.cpu_pct) || 0, (Number(b.memory_mb) || 0) / 80) -
                    Math.max(Number(a.cpu_pct) || 0, (Number(a.memory_mb) || 0) / 80))
    .slice(0, 4);

  if (!ranked.length) {
    container.textContent = "No sampled user processes are available yet.";
    return;
  }

  for (const process of ranked) {
    const row = document.createElement("div");
    row.className = "optimization-process";
    const details = document.createElement("div");
    details.className = "optimization-process-details";
    const name = document.createElement("strong");
    name.textContent = String(process.name);
    const stats = document.createElement("span");
    stats.textContent =
      "CPU " + (isValidMetric(process.cpu_pct) ? Number(process.cpu_pct).toFixed(0) + "%" : "—") +
      " · RAM " + (isValidMetric(process.memory_mb) ? Number(process.memory_mb).toFixed(0) + " MB" : "—");
    details.append(name, stats);
    const actions = document.createElement("div");
    actions.className = "optimization-process-actions";
    const processKey = String(process.name).toLowerCase().replace(/\s+/g, "");
    if (UI_PROTECTED_PROCESS_NAMES.has(processKey)) {
      const protectedLabel = document.createElement("span");
      protectedLabel.className = "optimization-protected-label";
      protectedLabel.textContent = "Protected Windows process — no actions";
      actions.appendChild(protectedLabel);
    } else {
      actions.append(
        makeActionButton("Lower priority", () => prepareOptimization(process.pid, "lower_priority")),
        makeActionButton("Ask to close", () => prepareOptimization(process.pid, "request_close"), "optimization-button subtle")
      );
    }
    row.append(details, actions);
    container.appendChild(row);
  }
}

async function loadOptimizationStatus() {
  const label = document.getElementById("optimizationSupport");
  try {
    const response = await fetch(OPTIMIZATION_API_BASE_URL + "/status");
    if (!response.ok) throw new Error("Status unavailable");
    const result = await response.json();
    optimizationSupported = result.supported === true;
    optimizationStatusLoaded = true;
    if (label) label.textContent = optimizationSupported ? "Approval required" : "Windows actions unavailable";
    renderProcessActions(latestProcessSnapshot);
    refreshOptimizationHistory();
  } catch (error) {
    optimizationStatusLoaded = false;
    if (label) label.textContent = "Local action service unavailable";
    const container = document.getElementById("optimizationCandidates");
    if (container) container.textContent = "Could not connect to the local optimization service.";
  }
}

async function prepareOptimization(pid, action) {
  const container = document.getElementById("optimizationProposals");
  try {
    const response = await fetch(OPTIMIZATION_API_BASE_URL + "/proposals", {
      method: "POST",
      headers: LOCAL_ACTION_HEADERS,
      body: JSON.stringify({ pid: pid, action: action }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not prepare this action.");
    renderOptimizationProposal(result);
    syncWindowHeight();
  } catch (error) {
    renderOptimizationNotice(error instanceof Error ? error.message : "Action proposal failed.", "error");
  }
}

function renderOptimizationNotice(message, kind) {
  const container = document.getElementById("optimizationProposals");
  if (!container) return;
  const notice = document.createElement("div");
  notice.className = "optimization-notice " + (kind || "");
  notice.textContent = String(message);
  container.prepend(notice);
}

function renderOptimizationProposal(proposal) {
  const container = document.getElementById("optimizationProposals");
  if (!container) return;
  const card = document.createElement("div");
  card.className = "optimization-proposal";
  const heading = document.createElement("strong");
  heading.textContent = proposal.title || "Optimization proposal";
  const description = document.createElement("p");
  description.textContent = proposal.description || "";
  const risk = document.createElement("p");
  risk.className = "optimization-risk";
  risk.textContent = "Risk: " + String(proposal.risk || "Review before approving.");
  const target = document.createElement("small");
  target.textContent = String(proposal.process_name) + " · PID " + String(proposal.pid) +
    " · expires in about " + Math.max(0, Math.ceil((Number(proposal.expires_at) * 1000 - Date.now()) / 1000)) + "s";
  const controls = document.createElement("div");
  controls.className = "optimization-proposal-actions";
  controls.append(
    makeActionButton("Approve & apply", () => approveOptimization(proposal, card), "optimization-button primary"),
    makeActionButton("Cancel", () => cancelOptimization(proposal.proposal_id, card), "optimization-button subtle")
  );
  card.append(heading, description, risk, target, controls);
  container.prepend(card);
}

async function approveOptimization(proposal, card) {
  const actionLabel = proposal.action === "request_close" ? "send a Windows close request" : "lower the process priority";
  const confirmed = window.confirm(
    "Approve this action?\n\n" + proposal.process_name + " (PID " + proposal.pid + ")\n" +
    actionLabel + "\n\n" + proposal.risk + "\n\nVisyst will not force-terminate any process."
  );
  if (!confirmed) return;
  try {
    const response = await fetch(OPTIMIZATION_API_BASE_URL + "/approve", {
      method: "POST",
      headers: LOCAL_ACTION_HEADERS,
      body: JSON.stringify({ proposal_id: proposal.proposal_id }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "The action was not applied.");
    card.replaceChildren();
    card.classList.add("completed");
    const title = document.createElement("strong");
    title.textContent = result.status === "close_requested" ? "Close request sent" : "Optimization applied";
    const message = document.createElement("p");
    message.textContent = result.message || "Action completed.";
    card.append(title, message);
    if (result.restorable) {
      card.appendChild(makeActionButton("Restore previous priority", () => restoreOptimization(result.action_id, card), "optimization-button subtle"));
    }
    refreshOptimizationHistory();
  } catch (error) {
    const message = error instanceof Error ? error.message : "The action failed.";
    renderOptimizationNotice(message, "error");
  }
  syncWindowHeight();
}

async function cancelOptimization(proposalId, card) {
  try {
    const response = await fetch(OPTIMIZATION_API_BASE_URL + "/cancel", {
      method: "POST",
      headers: LOCAL_ACTION_HEADERS,
      body: JSON.stringify({ proposal_id: proposalId }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not cancel the proposal.");
    card.replaceChildren();
    const note = document.createElement("span");
    note.textContent = "Proposal cancelled.";
    card.appendChild(note);
  } catch (error) {
    renderOptimizationNotice(error instanceof Error ? error.message : "Cancel failed.", "error");
  }
}

async function restoreOptimization(actionId, card) {
  if (!window.confirm("Restore the previous priority for this process?")) return;
  try {
    const response = await fetch(OPTIMIZATION_API_BASE_URL + "/restore", {
      method: "POST",
      headers: LOCAL_ACTION_HEADERS,
      body: JSON.stringify({ action_id: actionId }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Could not restore the previous priority.");
    const note = document.createElement("p");
    note.textContent = result.message || "Previous priority restored.";
    card.appendChild(note);
    refreshOptimizationHistory();
  } catch (error) {
    renderOptimizationNotice(error instanceof Error ? error.message : "Restore failed.", "error");
  }
}

async function refreshOptimizationHistory() {
  const container = document.getElementById("optimizationHistory");
  if (!container) return;
  try {
    const response = await fetch(OPTIMIZATION_API_BASE_URL + "/history");
    if (!response.ok) throw new Error("History unavailable");
    const payload = await response.json();
    container.replaceChildren();
    for (const item of (payload.history || []).slice(0, 5)) {
      const row = document.createElement("div");
      row.className = "optimization-history-row";
      const label = document.createElement("span");
      let verification = " · verification " + (item.verification_status || "not available");
      const changes = item.metric_changes || {};
      if (Object.keys(changes).length) {
        const bits = [];
        if (isValidMetric(changes.cpu_pct)) bits.push("CPU " + (changes.cpu_pct > 0 ? "+" : "") + changes.cpu_pct.toFixed(1) + "pp");
        if (isValidMetric(changes.ram_used_pct)) bits.push("RAM " + (changes.ram_used_pct > 0 ? "+" : "") + changes.ram_used_pct.toFixed(1) + "pp");
        if (bits.length) verification += " (" + bits.join(", ") + ")";
      }
      label.textContent = item.process_name + " · " + item.action.replaceAll("_", " ") + " · " + item.status + verification;
      if (item.verification_note) row.title = item.verification_note;
      row.appendChild(label);
      if (item.restorable) {
        row.appendChild(makeActionButton("Restore", () => restoreOptimization(item.action_id, row), "optimization-button subtle"));
      }
      container.appendChild(row);
    }
    if (!container.childNodes.length) container.textContent = "No optimization actions have been recorded yet. History is stored locally on this PC.";
  } catch (error) {
    container.textContent = "Action history is unavailable.";
  }
}

const groqApiKeyInput = document.getElementById("groqApiKeyInput");
const lhmUrlInput = document.getElementById("lhmUrlInput");
const saveLocalSettingsButton = document.getElementById("saveLocalSettings");
const localSettingsStatus = document.getElementById("localSettingsStatus");

if (saveLocalSettingsButton) {
  saveLocalSettingsButton.addEventListener("click", async () => {
    const groqApiKey = groqApiKeyInput ? groqApiKeyInput.value.trim() : "";
    const lhmUrl = lhmUrlInput ? lhmUrlInput.value.trim() : "";
    if (!groqApiKey && !lhmUrl) {
      if (localSettingsStatus) localSettingsStatus.textContent = "Enter a Groq API key or LHM JSON URL first.";
      return;
    }
    if (!window.visyst || typeof window.visyst.saveSettings !== "function") {
      if (localSettingsStatus) localSettingsStatus.textContent = "Local settings are available only in the installed Visyst desktop app.";
      return;
    }
    saveLocalSettingsButton.disabled = true;
    if (localSettingsStatus) localSettingsStatus.textContent = "Saving settings to this Windows user profile…";
    try {
      await window.visyst.saveSettings({ groqApiKey, lhmUrl });
      if (groqApiKeyInput) groqApiKeyInput.value = "";
      if (localSettingsStatus) localSettingsStatus.textContent = "Saved locally. Visyst is restarting to apply Groq and sensor settings.";
    } catch (error) {
      if (localSettingsStatus) localSettingsStatus.textContent = error instanceof Error ? error.message : "Could not save local settings.";
      saveLocalSettingsButton.disabled = false;
    }
  });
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
      : "Set up Groq in Local setup";
    if (aiChatInput) {
      aiChatInput.disabled = !aiConfigured;
      aiChatInput.placeholder = aiConfigured ? "Ask about your PC…" : "Configure Groq in Local setup";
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
    if (opening) {
      if (aiConfigured && aiChatInput) aiChatInput.focus();
      else if (groqApiKeyInput) groqApiKeyInput.focus();
    }
    syncWindowHeight();
  });
}


function formatAIErrorDetail(detail, statusCode) {
  if (typeof detail === "string" && detail.trim()) return detail.trim();

  if (Array.isArray(detail)) {
    const messages = detail.map((item) => {
      if (typeof item === "string") return item;
      if (!item || typeof item !== "object") return "";
      const message = typeof item.msg === "string" ? item.msg : "";
      const location = Array.isArray(item.loc)
        ? item.loc.map((part) => String(part)).join(".")
        : "";
      return message ? (location ? location + ": " + message : message) : "";
    }).filter(Boolean);
    if (messages.length) return messages.join(" · ");
  }

  if (detail && typeof detail === "object") {
    for (const key of ["message", "error", "detail"]) {
      if (typeof detail[key] === "string" && detail[key].trim()) return detail[key].trim();
    }
    try {
      const safe = JSON.stringify(detail);
      if (safe && safe !== "{}") return safe.slice(0, 500);
    } catch (error) {
      // Fall through to the status-based message.
    }
  }

  return statusCode ? "The AI request failed (HTTP " + statusCode + "). Check the local service log and try again." :
    "The AI request failed. Check the local service and try again.";
}

async function readAIResponse(response) {
  const raw = await response.text();
  if (!raw) return {};
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : { detail: String(parsed) };
  } catch (error) {
    return { detail: raw.slice(0, 500) };
  }
}

function prepareAIHistory(history) {
  return (Array.isArray(history) ? history : [])
    .slice(-8)
    .filter((item) => item && (item.role === "user" || item.role === "assistant") && typeof item.content === "string")
    .map((item) => ({
      role: item.role,
      // Pydantic's AIHistoryMessage accepts at most 1600 characters.
      content: item.content.trim().slice(0, 1600),
    }))
    .filter((item) => item.content.length > 0);
}

if (aiChatForm) {
  aiChatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = aiChatInput ? aiChatInput.value.trim() : "";
    if (!question || aiRequestPending || !aiConfigured) return;

    const priorHistory = prepareAIHistory(aiConversation);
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
      const payload = await readAIResponse(response);
      if (!response.ok) {
        throw new Error(formatAIErrorDetail(payload.detail ?? payload.message ?? payload.error, response.status));
      }
      if (typeof payload.answer !== "string" || !payload.answer.trim()) {
        throw new Error("Groq returned an invalid or empty answer. Please retry your question.");
      }
      const answer = payload.answer.trim();
      const tools = Array.isArray(payload.tools_used) ? payload.tools_used : [];
      const meta = "Groq · " + String(payload.model || "model") +
        (tools.length ? " · read " + tools.join(", ") : "");
      appendAIMessage("assistant", answer, meta);
      aiConversation.push({ role: "user", content: question });
      aiConversation.push({ role: "assistant", content: answer });
      aiConversation = aiConversation.slice(-12);
      if (aiChatStatus) aiChatStatus.textContent = "Groq ready · on-demand";
    } catch (error) {
      const message = error instanceof Error && error.message
        ? error.message
        : formatAIErrorDetail(error, 0);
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

loadOptimizationStatus();

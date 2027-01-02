const invoke = window.__TAURI__?.core?.invoke;
const $ = (id) => document.getElementById(id);
const hud = $("hud");
const chevron = $("chevron");
let latestTick = null;
let latestProcesses = [];
let optimizationSupported = false;
let aiConfigured = false;
let editingGroqKey = false;
let snapshotBusy = false;

function safeNumber(value) {
  return value !== null && value !== undefined && Number.isFinite(Number(value));
}
function formatNumber(value, digits = 0) {
  return safeNumber(value) ? Number(value).toFixed(digits) : "—";
}
function formatRate(value) {
  if (!safeNumber(value)) return "—";
  const n = Number(value);
  return n >= 1024 ? (n / 1024).toFixed(2) + " MB/s" : n.toFixed(1) + " KB/s";
}
function ring(value, color) {
  const r = 11, circumference = 2 * Math.PI * r;
  const pct = safeNumber(value) ? Math.max(0, Math.min(100, Number(value))) : 0;
  const offset = circumference * (1 - pct / 100);
  return '<svg class="ring" viewBox="0 0 28 28" aria-hidden="true">' +
    '<circle cx="14" cy="14" r="' + r + '" fill="none" stroke="#e2e5ea" stroke-width="2.6"/>' +
    '<circle cx="14" cy="14" r="' + r + '" fill="none" stroke="' + color + '" stroke-width="2.6" stroke-linecap="round" stroke-dasharray="' + circumference + '" stroke-dashoffset="' + offset + '" transform="rotate(-90 14 14)"/>' +
    '</svg>';
}
function metricColor(value, temp = false) {
  if (!safeNumber(value)) return "#9aa3ad";
  const n = Number(value);
  if (temp) return n >= 85 ? "#c23b2e" : n >= 70 ? "#c76a12" : "#1f8a4c";
  return n >= 85 ? "#c23b2e" : n >= 65 ? "#c76a12" : "#1f8a4c";
}
function renderMetrics(tick) {
  const gpu = tick?.gpu?.[0] || {};
  const memPct = gpu.gpu_memory_utilization_pct;
  const memUsed = gpu.gpu_memory_used_mb;
  const metrics = [
    {label:"CPU", value:tick?.cpu?.total_usage_pct, title:"CPU utilization"},
    {label:"GPU", value:gpu.gpu_utilization_pct, title:"GPU engine utilization"},
    {label:"RAM", value:tick?.ram?.used_pct, title:"System RAM usage"},
    {label:"GPU MEM", value:safeNumber(memPct) ? memPct : null, alt:memUsed, title:gpu.gpu_memory_type === "shared" ? "Shared system RAM used by integrated graphics, not dedicated VRAM." : "GPU memory used"},
    {label:"Disk", value:tick?.storage?.partitions?.[0]?.used_pct, title:"First reported disk volume"},
    {label:"CPU TEMP", value:tick?.temperatures_c?.cpu_package ?? tick?.cpu?.temperature_c, suffix:"°C", title:"CPU package sensor temperature"}
  ];
  $("metrics").innerHTML = metrics.map((m) => {
    let display = safeNumber(m.value) ? formatNumber(m.value) + (m.suffix || "%")
      : (m.label === "GPU MEM" && safeNumber(m.alt) ? (Number(m.alt) >= 1024 ? (Number(m.alt)/1024).toFixed(1)+" GB" : formatNumber(m.alt)+" MB")
      : (m.label === "CPU TEMP" && tick?.sources?.lhm_available !== true ? "LHM OFF" : "N/A"));
    return '<div class="metric" title="' + m.title + '">' + ring(m.value, metricColor(m.value, !!m.suffix)) +
      '<div class="metric-text"><span class="metric-value">' + display + '</span><span class="metric-label">' + m.label + '</span></div></div>';
  }).join("");
  $("sensorStatus").textContent = [
    tick?.sources?.windows_gpu_counters_available ? "GPU: Windows counters" : (gpu.name ? "GPU: hardware provider" : "GPU counters unavailable"),
    tick?.sources?.lhm_available ? "LibreHardwareMonitor connected" : "LHM offline — temperatures/fan RPM may be unavailable"
  ].join(" · ");
}
function renderNetwork(tick) {
  const t = tick?.network?.throughput || {};
  $("netDownload").textContent = "↓ " + formatRate(t.download_kbps);
  $("netUpload").textContent = "↑ " + formatRate(t.upload_kbps);
  $("netLatency").textContent = "— ms";
}
function renderCooling(tick) {
  const temp = tick?.temperatures_c?.cpu_package ?? tick?.cpu?.temperature_c;
  const gpuTemp = tick?.temperatures_c?.gpu_core ?? tick?.gpu?.[0]?.temperature_c;
  $("coolingCpuTemp").textContent = safeNumber(temp) ? formatNumber(temp) + "°C" : "Unavailable";
  $("coolingGpuTemp").textContent = safeNumber(gpuTemp) ? formatNumber(gpuTemp) + "°C" : "Unavailable";
  const fans = Array.isArray(tick?.fans) ? tick.fans.filter(f => safeNumber(f.rpm)) : [];
  $("coolingFanSensor").textContent = fans.length ? fans.length + " detected" : (tick?.sources?.lhm_available ? "No RPM sensor exposed" : "Not reported (LHM offline)");
  const list = $("coolingFanReadings");
  list.replaceChildren();
  list.hidden = fans.length === 0;
  fans.forEach(f => {
    const row = document.createElement("div");
    row.className = "cooling-fan-reading";
    const name = document.createElement("span");
    name.textContent = String(f.name || "Fan");
    const rpm = document.createElement("strong");
    rpm.textContent = Math.round(Number(f.rpm)).toLocaleString() + " RPM";
    row.append(name,rpm);
    list.appendChild(row);
  });
  $("coolingNote").textContent = !tick?.sources?.lhm_available
    ? "Start LibreHardwareMonitor, enable Options → Remote Web Server, then configure its JSON URL under Ask Visyst → Settings → Hardware sensor settings. Temperature readings are not estimated."
    : (!safeNumber(temp)
      ? "LibreHardwareMonitor is connected, but this laptop/driver is not exposing a CPU temperature sensor."
      : "Cooling telemetry is read-only. Fan-speed writing is not supported by this laptop, so Visyst will not change firmware or embedded-controller registers.");
}
function evidenceText(e) {
  if (!e || typeof e !== "object") return "Evidence recorded";
  const parts = [];
  if (safeNumber(e.value)) parts.push(formatNumber(e.value,1)+(e.unit||""));
  if (safeNumber(e.observed_duration_seconds)) parts.push(formatNumber(e.observed_duration_seconds)+"s sustained");
  if (safeNumber(e.used_mb) && safeNumber(e.total_mb)) parts.push(formatNumber(e.used_mb)+"/"+formatNumber(e.total_mb)+" MB");
  if (safeNumber(e.free_gb)) parts.push(formatNumber(e.free_gb,1)+" GB free");
  if (e.memory_type === "shared") parts.push("shared GPU memory");
  return parts.join(" · ") || "Sensor evidence recorded";
}
function renderInsights(intelligence) {
  const issues = Array.isArray(intelligence?.issues) ? intelligence.issues : [];
  const status = intelligence?.overall_status || "healthy";
  $("statusDot").className = "status-dot status-" + status;
  $("statusText").textContent = status === "critical" ? "Critical" : status === "warning" ? "Warning" : "Healthy";
  $("issuesCount").textContent = issues.length + " active issue" + (issues.length === 1 ? "" : "s");
  $("insightsMeta").textContent = intelligence?.summary || "Based on available local telemetry";
  $("aiFlag").style.display = issues.length ? "inline-block" : "none";
  const list = $("issueList");
  list.replaceChildren();
  issues.forEach(issue => {
    const row = document.createElement("div"); row.className = "issue";
    const tag = document.createElement("span"); tag.className = "tag " + (issue.severity === "warning" ? "warn" : issue.severity || "info");
    tag.textContent = issue.severity === "critical" ? "Critical" : issue.severity === "warning" ? "Warning" : "Info";
    const category = document.createElement("span"); category.className = "issue-category"; category.textContent = String(issue.category || "System");
    const detail = document.createElement("span"); detail.className = "issue-text";
    detail.textContent = String(issue.title || "Performance observation") + " — " + evidenceText(issue.evidence);
    row.append(tag,category,detail); list.appendChild(row);
  });
  $("issueList").style.display = issues.length ? "flex" : "none";
  $("insightsEmpty").style.display = issues.length ? "none" : "flex";
  $("recommendationRow").style.display = issues.length ? "flex" : "none";
  $("recAction").textContent = issues.length ? "Recommended — " + String(issues[0].recommendation || "Review the available telemetry.") : "";
  const analysis = intelligence?.process_analysis || {};
  const cpu = analysis.top_cpu, memory = analysis.top_memory;
  $("processSummary").textContent = "Top sampled processes — CPU: " +
    (cpu ? cpu.name + " (" + formatNumber(cpu.cpu_pct) + "%)" : "—") + " · Memory: " +
    (memory ? memory.name + " (" + formatNumber(memory.memory_mb) + " MB)" : "—");
}
function renderRuntime(tick) {
  const overhead = tick?.runtime_overhead || {};
  $("runtimeOverheadSummary").textContent = "Visyst runtime overhead — CPU " +
    (safeNumber(overhead.cpu_pct_single_core) ? formatNumber(overhead.cpu_pct_single_core,1)+"% of one core" : "—") +
    " · RAM " + (safeNumber(overhead.memory_mb) ? formatNumber(overhead.memory_mb,1)+" MB" : "—");
}
function renderTelemetry(tick) {
  latestTick = tick;
  latestProcesses = Array.isArray(tick.top_processes) ? tick.top_processes : [];
  renderMetrics(tick);
  renderNetwork(tick);
  renderCooling(tick);
  renderInsights(tick.intelligence);
  renderRuntime(tick);
  setConnectionStatus(true, tick?.sources?.lhm_available);
  renderProcessActions();
}
function setConnectionStatus(connected, lhm) {
  const dot = document.querySelector(".state-ring");
  if (!dot) return;
  dot.classList.remove("is-live","is-warning","is-offline");
  if (!connected) { dot.classList.add("is-offline"); dot.title = "Telemetry disconnected"; }
  else if (lhm) { dot.classList.add("is-live"); dot.title = "Live telemetry connected"; }
  else { dot.classList.add("is-warning"); dot.title = "Telemetry live; some hardware sensors unavailable"; }
}
async function refreshSnapshot() {
  if (!invoke || snapshotBusy) return;
  snapshotBusy = true;
  try {
    const tick = await invoke("get_snapshot");
    renderTelemetry(tick);
  } catch (error) {
    setConnectionStatus(false);
    console.error("[Visyst Lite] Snapshot error:", error);
  } finally { snapshotBusy = false; }
}
function makeButton(label, handler, className = "optimization-button") {
  const button = document.createElement("button");
  button.type = "button"; button.className = className; button.textContent = label;
  button.addEventListener("click", handler);
  return button;
}
const protectedNames = new Set(["system","systemidleprocess","registry","memorycompression","memcompression","smss.exe","csrss.exe","wininit.exe","services.exe","lsass.exe","winlogon.exe","svchost.exe","fontdrvhost.exe","dwm.exe","explorer.exe","electron.exe","visyst.exe","visyst-lite.exe","librehardwaremonitor.exe","wmiprvse.exe"]);
function renderProcessActions() {
  const box = $("optimizationCandidates");
  if (!box) return;
  box.replaceChildren();
  if (!optimizationSupported) { box.textContent = "Process actions are unavailable on this platform."; return; }
  const ranked = latestProcesses.filter(p => Number.isInteger(Number(p.pid)) && p.pid > 0 && p.name).slice(0,4);
  if (!ranked.length) { box.textContent = "No sampled user processes are available yet."; return; }
  ranked.forEach(process => {
    const row = document.createElement("div"); row.className = "optimization-process";
    const details = document.createElement("div"); details.className = "optimization-process-details";
    const name = document.createElement("strong"); name.textContent = String(process.name);
    const stats = document.createElement("span"); stats.textContent = "CPU " + formatNumber(process.cpu_pct) + "% · RAM " + formatNumber(process.memory_mb) + " MB";
    details.append(name,stats);
    const actions = document.createElement("div"); actions.className = "optimization-process-actions";
    if (protectedNames.has(String(process.name).toLowerCase())) {
      const blocked = document.createElement("span"); blocked.className = "optimization-protected-label"; blocked.textContent = "Protected Windows process — no actions"; actions.appendChild(blocked);
    } else {
      actions.append(
        makeButton("Lower priority", () => prepareOptimization(process.pid,"lower_priority")),
        makeButton("Ask to close", () => prepareOptimization(process.pid,"request_close"),"optimization-button subtle")
      );
    }
    row.append(details,actions); box.appendChild(row);
  });
}
async function loadOptimizationStatus() {
  try {
    const result = await invoke("optimization_status");
    optimizationSupported = result.supported === true;
    $("optimizationSupport").textContent = optimizationSupported ? "Approval required" : "Windows actions unavailable";
    renderProcessActions();
    await refreshOptimizationHistory();
  } catch (error) { $("optimizationSupport").textContent = "Actions unavailable"; }
}
function showOptimizationNotice(message, kind = "") {
  const item = document.createElement("div");
  item.className = "optimization-notice " + kind;
  item.textContent = String(message);
  $("optimizationProposals").prepend(item);
}
async function prepareOptimization(pid, action) {
  try {
    const proposal = await invoke("create_proposal",{pid:Number(pid),action});
    renderProposal(proposal); syncWindowHeight();
  } catch (error) { showOptimizationNotice(String(error),"error"); }
}
function renderProposal(proposal) {
  const card = document.createElement("div"); card.className = "optimization-proposal";
  const title = document.createElement("strong"); title.textContent = proposal.action === "request_close" ? "Close request proposal" : "Lower process priority proposal";
  const description = document.createElement("p"); description.textContent = proposal.risk || "";
  const target = document.createElement("small"); target.textContent = proposal.process_name + " · PID " + proposal.pid + " · expires in about " + Math.max(0,proposal.expires_at - Math.floor(Date.now()/1000)) + "s";
  const controls = document.createElement("div"); controls.className = "optimization-proposal-actions";
  controls.append(
    makeButton("Approve & apply", () => approveOptimization(proposal,card),"optimization-button primary"),
    makeButton("Cancel", () => cancelOptimization(proposal.proposal_id,card),"optimization-button subtle")
  );
  card.append(title,description,target,controls); $("optimizationProposals").prepend(card);
}
async function approveOptimization(proposal,card) {
  const action = proposal.action === "request_close" ? "send a normal Windows close request to" : "lower the priority of";
  if (!window.confirm("Approve this action?\n\n" + action + " " + proposal.process_name + " (PID " + proposal.pid + ")?\n\n" + proposal.risk + "\n\nVisyst will never force-terminate a process.")) return;
  try {
    const result = await invoke("approve_proposal",{proposalId:proposal.proposal_id});
    card.replaceChildren();
    const heading = document.createElement("strong"); heading.textContent = result.status === "close_requested" ? "Close request sent" : "Optimization applied";
    const message = document.createElement("p"); message.textContent = result.message || "Action completed.";
    card.classList.add("completed"); card.append(heading,message);
    await refreshOptimizationHistory();
  } catch (error) { showOptimizationNotice(String(error),"error"); }
  syncWindowHeight();
}
async function cancelOptimization(proposalId,card) {
  try { await invoke("cancel_proposal",{proposalId}); card.replaceChildren(); card.textContent = "Proposal cancelled."; }
  catch(error) { showOptimizationNotice(String(error),"error"); }
}
async function restoreOptimization(actionId,row) {
  if (!window.confirm("Restore the previous priority for this process?")) return;
  try {
    const result = await invoke("restore_action",{actionId});
    const p = document.createElement("p"); p.textContent = result.message || "Previous priority restored.";
    row.appendChild(p); await refreshOptimizationHistory();
  } catch(error) { showOptimizationNotice(String(error),"error"); }
}
async function refreshOptimizationHistory() {
  try {
    const result = await invoke("get_history");
    const container = $("optimizationHistory"); container.replaceChildren();
    (result.history || []).slice(0,5).forEach(item => {
      const row = document.createElement("div"); row.className = "optimization-history-row";
      const label = document.createElement("span");
      const changes = [];
      if (safeNumber(item.before_cpu) && safeNumber(item.after_cpu)) {
        changes.push("CPU " + formatNumber(item.before_cpu,1) + "→" + formatNumber(item.after_cpu,1) + "%");
      }
      if (safeNumber(item.before_ram) && safeNumber(item.after_ram)) {
        changes.push("RAM " + formatNumber(item.before_ram,1) + "→" + formatNumber(item.after_ram,1) + "%");
      }
      label.textContent = item.process_name + " · " + item.action.replaceAll("_"," ") + " · " + item.status +
        (item.verification_status === "captured" && changes.length ? " · " + changes.join(" · ") : " · verification " + (item.verification_status || "pending"));
      row.appendChild(label);
      if (item.restorable) row.appendChild(makeButton("Restore", () => restoreOptimization(item.action_id,row),"optimization-button subtle"));
      container.appendChild(row);
    });
    if (!container.childNodes.length) container.textContent = "No optimization actions recorded yet.";
  } catch(error) { $("optimizationHistory").textContent = "Action history unavailable."; }
}
function appendAIMessage(role, content) {
  const box = $("aiChatMessages");
  const empty = box.querySelector(".ai-chat-placeholder"); if (empty) empty.remove();
  const item = document.createElement("div"); item.className = "ai-message ai-message-" + role;
  const label = document.createElement("span"); label.className = "ai-message-label"; label.textContent = role === "user" ? "You" : "Visyst AI";
  const body = document.createElement("div"); body.className = "ai-message-content"; body.textContent = String(content);
  item.append(label,body); box.appendChild(item); box.scrollTop = box.scrollHeight;
}
function renderGroqKeySetup() {
  const showKeyForm = !aiConfigured || editingGroqKey;
  $("groqKeySetup").hidden = !showKeyForm;
  $("groqKeySaved").hidden = !aiConfigured || editingGroqKey;
  $("changeGroqKey").textContent = editingGroqKey ? "Cancel" : "Change key";
  $("groqApiKeyInput").placeholder = editingGroqKey
    ? "Paste a replacement Groq API key"
    : "Paste your Groq API key";
}

async function refreshAIStatus() {
  try {
    const status = await invoke("get_ai_status");
    aiConfigured = status.configured === true;
    renderGroqKeySetup();
    $("aiServiceStatus").textContent = aiConfigured ? "Groq ready · " + status.model : "Set up Groq in Local setup";
    $("aiChatInput").disabled = !aiConfigured; $("aiChatSend").disabled = !aiConfigured;
    $("aiChatInput").placeholder = aiConfigured ? "Ask about your PC…" : "Add a Groq key in Local setup";
  } catch(error) { $("aiServiceStatus").textContent = "AI service unavailable"; }
}

$("tabFan").addEventListener("click", () => {
  $("tabFan").classList.add("active"); $("tabAI").classList.remove("active");
  $("panelFan").style.display = "block"; $("panelAI").style.display = "none"; syncWindowHeight();
});
$("tabAI").addEventListener("click", () => {
  $("tabAI").classList.add("active"); $("tabFan").classList.remove("active");
  $("panelAI").style.display = "block"; $("panelFan").style.display = "none"; syncWindowHeight();
});
$("winMinBtn").addEventListener("click", () => invoke("minimize_window"));
$("closeBtn").addEventListener("click", () => invoke("close_window"));
$("minBtn").addEventListener("click", () => {
  hud.classList.toggle("minimized");
  chevron.setAttribute("points",hud.classList.contains("minimized") ? "6 9 12 15 18 9" : "18 15 12 9 6 15");
  syncWindowHeight();
});
function syncWindowHeight() {
  setTimeout(() => invoke("resize_window",{height:Math.ceil(hud.getBoundingClientRect().height)}).catch(()=>{}),220);
}
$("optimizationSection").addEventListener("toggle",syncWindowHeight);
$("aiChatToggle").addEventListener("click", () => {
  const opening = $("aiChatBody").hidden;
  $("aiChatBody").hidden = !opening;
  $("aiChatToggle").setAttribute("aria-expanded",String(opening));
  if (opening && !aiConfigured) $("groqApiKeyInput").focus();
  else if (opening) $("aiChatInput").focus();
  syncWindowHeight();
});
$("openGroqKeys").addEventListener("click", async () => {
  try { await invoke("open_groq_keys"); }
  catch(error) { $("localSettingsStatus").textContent = String(error); }
});
$("changeGroqKey").addEventListener("click", () => {
  editingGroqKey = !editingGroqKey;
  if (!editingGroqKey) $("groqApiKeyInput").value = "";
  renderGroqKeySetup();
  if (editingGroqKey) $("groqApiKeyInput").focus();
  syncWindowHeight();
});
$("saveLocalSettings").addEventListener("click", async () => {
  const key = $("groqApiKeyInput").value.trim();
  const url = $("lhmUrlInput").value.trim();
  if (!key && !url) { $("localSettingsStatus").textContent = "Enter a Groq key or LHM URL."; return; }
  const button = $("saveLocalSettings"); button.disabled = true;
  $("localSettingsStatus").textContent = "Saving settings locally…";
  try {
    await invoke("save_settings",{groqApiKey:key || null,lhmUrl:url || null});
    if (key) {
      $("groqApiKeyInput").value = "";
      editingGroqKey = false;
    }
    $("localSettingsStatus").textContent = key
      ? "Groq API key saved in your Windows user profile. The key is not shown again."
      : "Hardware sensor settings saved in your Windows user profile.";
    await refreshAIStatus(); await refreshSnapshot();
    syncWindowHeight();
  } catch(error) { $("localSettingsStatus").textContent = String(error); }
  finally { button.disabled = false; }
});
$("aiChatForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("aiChatInput").value.trim();
  if (!question || !aiConfigured) return;
  $("aiChatInput").value = ""; appendAIMessage("user",question);
  $("aiChatSend").disabled = true; $("aiServiceStatus").textContent = "Thinking…";
  try {
    const response = await invoke("ask_visyst",{question});
    appendAIMessage("assistant",response.answer); $("aiServiceStatus").textContent = "Groq ready · on-demand";
  } catch(error) { appendAIMessage("assistant",String(error)); $("aiServiceStatus").textContent = "Request unavailable"; }
  finally { $("aiChatSend").disabled = !aiConfigured; syncWindowHeight(); }
});

renderMetrics(null); setConnectionStatus(false); refreshAIStatus(); loadOptimizationStatus(); refreshSnapshot();
setInterval(refreshSnapshot,2000);
setInterval(refreshAIStatus,15000);

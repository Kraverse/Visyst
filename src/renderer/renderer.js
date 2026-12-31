const metrics = [
  {label:"CPU", value:38, color:"#1f8a4c"},
  {label:"GPU", value:82, color:"#c76a12"},
  {label:"RAM", value:61, color:"#c76a12"},
  {label:"VRAM", value:29, color:"#1f8a4c"},
  {label:"Disk", value:93, color:"#c23b2e"},
  {label:"Temp", value:71, color:"#c76a12", suffix:"°"}
];

function ring(pct, color){
  const r = 11, c = 2*Math.PI*r;
  const offset = c * (1 - pct/100);
  return `
    <svg class="ring" viewBox="0 0 28 28">
      <circle cx="14" cy="14" r="${r}" fill="none" stroke="#e2e5ea" stroke-width="2.6"/>
      <circle cx="14" cy="14" r="${r}" fill="none" stroke="${color}" stroke-width="2.6"
        stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${offset}"
        transform="rotate(-90 14 14)"/>
    </svg>`;
}

document.getElementById("metrics").innerHTML = metrics.map(m => `
  <div class="metric">
    ${ring(m.value, m.color)}
    <div class="metric-text">
      <span class="metric-value">${m.value}${m.suffix||"%"}</span>
      <span class="metric-label">${m.label}</span>
    </div>
  </div>
`).join("");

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
  sliders.forEach(s => s.disabled = true);
  fanNote.textContent = "Auto mode adjusts speed from temperature. Switch to Manual to set each zone yourself.";
});
modeManual.addEventListener("click", () => {
  modeManual.classList.add("active");
  modeAuto.classList.remove("active");
  sliders.forEach(s => s.disabled = false);
  fanNote.textContent = "Manual mode holds each fan at the speed you set, regardless of temperature.";
});

sliders.forEach(s => {
  s.addEventListener("input", () => {
    s.nextElementSibling.textContent = s.value + "%";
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
  chevron.setAttribute("points", hud.classList.contains("minimized") ? "6 9 12 15 18 9" : "18 15 12 9 6 15");
  syncWindowHeight();
});

document.getElementById("closeBtn").addEventListener("click", () => {
  if (window.visyst && typeof window.visyst.closeWindow === "function") {
    window.visyst.closeWindow();
  } else {
    // Fallback for viewing this file directly in a browser (no Electron bridge present).
    hud.style.transition = "opacity .15s ease, transform .15s ease";
    hud.style.opacity = "0";
    hud.style.transform = "translateY(-8px)";
    setTimeout(() => { hud.style.display = "none"; }, 150);
  }
});

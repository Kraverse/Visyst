# Visyst — System Vigilance

A floating desktop performance monitor. Visyst sits on top of your other windows and shows live system metrics, fan control, and AI-assisted recommendations at a glance.

This is **Phase 1**: the desktop application shell and the dashboard interface, with sample data. Real hardware monitoring and AI analysis are not implemented yet — see [Roadmap](#roadmap).

## Stack

- **Shell:** Electron (JavaScript / Node.js)
- **Interface:** HTML, CSS, vanilla JavaScript (no framework)
- Python-based hardware monitoring will be introduced separately in Phase 2.

## Project structure

```
visyst/
├── package.json
├── src/
│   ├── main/
│   │   └── main.js        # Electron main process — creates the window
│   ├── preload/
│   │   └── preload.js     # contextBridge: safe renderer ↔ main messaging
│   └── renderer/
│       ├── index.html     # Dashboard markup
│       ├── style.css      # Dashboard styling
│       └── renderer.js     # Dashboard behavior (tabs, sliders, minimize/close)
└── README.md
```

## Setup

Requires [Node.js](https://nodejs.org) 18 or later.

```bash
git clone https://github.com/Kraverse/Visyst.git
cd Visyst
npm install
```

## Run

```bash
npm start
```

This opens the Visyst HUD as a floating, always-on-top window.

## What's in Phase 1

- Fan control panel: Auto / Manual mode toggle, per-zone sliders (CPU, GPU, case fans) with live percentage and RPM display
- AI assistant panel: sample issue list and a recommended action with Apply / Dismiss
- A live metrics strip (CPU, GPU, RAM, VRAM, disk, temperature) — currently populated with static sample values
- Minimize (collapses the panel below the tabs) and close window controls

All data shown is sample/preview data. Nothing here reads real hardware sensors yet.

## Roadmap

- **Phase 2:** Python-based hardware monitoring, feeding real CPU/GPU/RAM/disk/temperature data into the dashboard.
- **Phase 3:** AI-assisted analysis and recommendations based on real system state.

## License

Unlicensed / private project.

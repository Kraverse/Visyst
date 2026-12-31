# Visyst — System Vigilance

A compact floating Windows desktop performance monitor. Visyst is designed to stay above normal application windows and provide hardware telemetry, fan controls, and AI-assisted recommendations.

## Current status

- **Phase 1:** Electron desktop shell and dashboard UI are in place. The dashboard currently uses sample data.
- **Phase 2:** A read-only Python local monitoring agent source bundle is committed under `agent/`. Windows hardware validation is still required.
- **Later phases:** Live dashboard integration, performance intelligence, Groq AI, safe optimization, verification, and packaging.

## Stack

- **Desktop shell:** Electron / Node.js
- **Dashboard:** HTML, CSS, vanilla JavaScript
- **Local monitoring:** Python, psutil, optional NVIDIA NVML and LibreHardwareMonitor
- **Planned live bridge:** FastAPI and WebSocket
- **Planned AI:** Groq API

## Run the desktop dashboard

Requires Node.js 18 or later.

```powershell
npm install
npm start
```

## Phase 2 — Local Monitoring Agent

The read-only Python agent source is stored in numbered Base64 parts under `agent/bundle-parts/`. Restore and verify the source on Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\agent\restore-bundle.ps1
Set-Location .\agent\runtime
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe hardware_diagnostic.py
```

See [agent/README.md](agent/README.md) for setup, tests and sensor limitations. The agent is read-only: it does not change fan speeds, terminate processes, change power settings, start a server, or call Groq. Unsupported sensors remain null/unavailable; it never fabricates values.

Automated tests and smoke checks passed in a development sandbox (26 tests), but these do not replace validation on the target Windows PC.

## Roadmap

1. Desktop app foundation
2. Local monitoring agent
3. Live dashboard integration
4. Performance intelligence and bottleneck detection
5. Groq AI assistant
6. Approval-based agentic optimization
7. Before/after verification and action history
8. Windows packaging and release

## License

No license has been added yet.

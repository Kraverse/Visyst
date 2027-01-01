# Visyst — System Vigilance

A compact Windows desktop system monitor with a floating Electron dashboard and a separate local telemetry agent.

## Current status

- **Phase 1 complete:** Electron desktop shell and floating dashboard.
- **Phase 2 complete:** Read-only Python collectors verified against Windows laptop hardware.
- **Phase 3 complete:** Loopback-only FastAPI and WebSocket telemetry service.
- **Phase 4 complete:** Deterministic performance intelligence, sampled process analysis, live Insights integration and automated tests.
- **Phase 5 complete:** On-demand Groq assistant with a bounded, read-only telemetry tool registry.
- **Phase 6 complete:** Windows-only process optimizations behind short-lived proposals and separate explicit approval. Only request-close and reversible priority lowering are available.
- **Phase 7 implemented:** Persistent local SQLite action history, 15-second before/after telemetry verification, and a measured Visyst runtime overhead indicator. Full process scans are cached and refreshed every 10 seconds by default.
- **Phase 8 planned:** Windows packaging and release.

## Stack

- Electron / Node.js desktop shell
- HTML, CSS and vanilla JavaScript dashboard
- Python / psutil monitoring
- Optional NVIDIA NVML and LibreHardwareMonitor sensors
- FastAPI + Uvicorn + WebSocket local bridge
- Deterministic evidence-based performance rules
- Groq Chat Completions API, invoked only on demand
- Approval-gated Windows process actions

## Setup and run (Windows)

Requires Node.js 18+ and Python 3.9+.

~~~powershell
npm install
Set-Location .\agent\runtime
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
Set-Location ..\..
~~~

Copy `.env.example` to `.env` in the repository root and add your own Groq API key. Do not commit `.env`.

Start LibreHardwareMonitor with its Remote Web Server enabled, then run:

~~~powershell
$env:VISYST_LHM_URL = "http://192.168.0.105:8085/data.json"
npm start
~~~

Replace the example LHM address with the address/port actually shown by your LHM configuration. Electron starts the local Python service and reuses it if one is already running.

## Local endpoints

- Health: `http://127.0.0.1:8765/health`
- Telemetry: `http://127.0.0.1:8765/api/telemetry`
- WebSocket: `ws://127.0.0.1:8765/ws/telemetry`
- Groq setup status: `http://127.0.0.1:8765/api/ai/status`
- Groq chat: `POST http://127.0.0.1:8765/api/ai/chat`
- Optimization support: `GET /api/optimization/status`
- Pending proposals: `GET /api/optimization/pending`
- Action history: `GET /api/optimization/history`

## AI and safety boundaries

The Groq assistant is invoked only when the user submits a question; it is not called on every telemetry tick. Every chat turn receives a compact snapshot of current metrics, Phase 4 issues and top sampled processes; the model no longer has to request a tool call to see live telemetry. The API key stays in the local Python process. The assistant can read current metrics, deterministic Phase 4 issues and sampled process rankings through three explicit read-only tools. AI cannot execute system actions or approve changes.

Phase 6 process actions are separate from the AI tool registry. The current Windows actions are:
- **Ask app to close:** posts WM_CLOSE to visible windows of the selected user-owned process. It respects the app's own save prompts and never force-terminates it.
- **Lower process priority:** moves a Normal/Above Normal process to Below Normal and records the previous value for restoration.

Every action is proposed first, expires after two minutes, revalidates PID/name/owner/create-time, and requires a separate approval button plus confirmation dialog. Protected Windows processes, Visyst, LibreHardwareMonitor, other users' processes and unsupported platforms are rejected. Action history is persisted locally in SQLite under `%LOCALAPPDATA%\\Visyst\\action_history.sqlite3` on Windows. Fan writes remain unavailable because no verified fan-control interface is exposed by this device.

Missing sensors remain unavailable, never zero or fabricated. Intel integrated graphics shared memory is not represented as dedicated VRAM. Network latency is TCP connection setup time, not ICMP ping.

## Roadmap

1. Desktop app foundation
2. Local monitoring agent
3. Live dashboard integration
4. Performance intelligence and bottleneck detection
5. Groq AI assistant
6. Approval-based agentic optimization
7. Before/after verification and persistent action history — implemented
8. Windows packaging and release — next

Each successful action is followed by a telemetry snapshot after 15 seconds. The UI reports measured CPU/RAM/temperature/GPU differences when available; concurrent workload changes mean the comparison does not prove the action caused the differences.

## License

No license has been added yet.

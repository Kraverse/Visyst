# Visyst Python runtime

Read-only Windows monitoring agent, local FastAPI/WebSocket API, deterministic Phase 4 intelligence, optional Phase 5 Groq assistant, and Phase 6 approval-gated process optimizations.

## Setup

~~~powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
~~~

## Start Visyst

Keep LibreHardwareMonitor running with its Remote Web Server enabled. Set its actual JSON address and start Electron from the repository root:

~~~powershell
$env:VISYST_LHM_URL = "http://192.168.0.105:8085/data.json"
npm start
~~~

The local service binds to 127.0.0.1:8765. Important endpoints:

- `/health`
- `/api/telemetry`
- `/ws/telemetry`
- `/api/ai/status`
- `POST /api/ai/chat`
- `/api/optimization/status`
- `/api/optimization/pending`
- `/api/optimization/history`
- `POST /api/optimization/proposals`
- `POST /api/optimization/approve`
- `POST /api/optimization/cancel`
- `POST /api/optimization/restore`

## Phase 4 — Performance Intelligence

The deterministic engine analyses sustained CPU, RAM, GPU, GPU-memory, thermal and disk conditions. The Insights panel displays measured evidence and recommendations. Process rankings are based on the collector's sampled process set and do not prove causation.

## Phase 5 — Groq AI assistant

The assistant runs only when the user submits a question; no AI request is made for each telemetry sample. Every chat turn receives a compact snapshot of current metrics, Phase 4 issues and top sampled processes; the model no longer has to request a tool call to see live telemetry. The Groq API key stays in the Python process and never reaches the renderer. The AI tools are read-only.

1. Copy `.env.example` to `.env` in the repository root.
2. Add your Groq key to `GROQ_API_KEY`. Keep `.env` private; it is git-ignored.
3. Optionally set `VISYST_GROQ_MODEL`; default: `openai/gpt-oss-120b`.
4. Restart Visyst after setting the key.

## Phase 6 — Approval-gated Windows actions

The Process actions section presents sampled processes. Available Windows-only actions:

- **Ask app to close:** sends WM_CLOSE to visible top-level windows belonging to the selected process. The app can display its own save confirmation. Visyst never uses terminate/kill as a fallback.
- **Lower process priority:** moves only Normal/Above Normal priority to Below Normal. The prior priority can be restored from action history.

Proposals last 120 seconds, are one-time use, and revalidate that PID, process name, owner and process creation time still match. Protected/system/Visyst/LHM processes and processes belonging to other users are rejected. Every mutation endpoint requires the local approval header and the UI also requires a separate approval button and confirmation dialog. Actions are not available on non-Windows systems.

Fan control remains disabled: LibreHardwareMonitor sensor readings do not provide a verified fan-write interface. Action history is persisted locally in SQLite under `%LOCALAPPDATA%\\Visyst\\action_history.sqlite3` on Windows. After a successful action, Visyst stores a fresh telemetry comparison 15 seconds later. The comparison is observational, not proof of causation. Full process scans refresh every 10 seconds by default; core telemetry continues at the normal sampling cadence. The runtime overhead field reports the Python service CPU (one-core equivalent) and resident memory.

## Sensor notes

- Missing sensors remain unavailable; the runtime does not invent readings.
- Intel integrated GPU memory is shared system memory, not dedicated VRAM.
- Network `latency_ms` measures TCP connection setup, not ICMP ping.


## Packaged Windows runtime

The Windows installer bundles a PyInstaller onedir build of `server.py` under the app resources, so end users do not need a separate Python installation. In an installed build, the app reads optional configuration from `%APPDATA%\\Visyst\\.env`; the API key is never bundled. LibreHardwareMonitor remains optional and external.

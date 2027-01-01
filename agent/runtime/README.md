# Visyst Python runtime

Read-only Windows monitoring agent, local FastAPI/WebSocket API, deterministic Phase 4 intelligence, and the optional Phase 5 Groq assistant.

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

The local service binds to 127.0.0.1:8765:

- Health: `/health`
- Latest telemetry: `/api/telemetry`
- WebSocket: `/ws/telemetry`
- Groq setup status: `/api/ai/status`
- Groq chat: `POST /api/ai/chat`

## Phase 4 — Performance Intelligence

The deterministic engine analyses sustained CPU, RAM, GPU, GPU-memory, thermal and disk conditions. The Insights panel displays measured evidence and recommendations. Process rankings are based on the collector's sampled process set and do not prove causation.

## Phase 5 — Groq AI assistant

The assistant runs only when the user submits a question; no AI request is made for each telemetry sample. The Groq API key stays in the Python process and never reaches the renderer.

1. Copy `.env.example` to `.env` in the repository root.
2. Add your Groq key to `GROQ_API_KEY`. Keep `.env` private; it is git-ignored.
3. Optionally set `VISYST_GROQ_MODEL`; default: `openai/gpt-oss-120b`.
4. Restart Visyst after setting the key.

The assistant has only three local read-only tools: current metrics, deterministic Phase 4 issues, and sampled CPU/memory process rankings. It cannot execute shell commands, read arbitrary files, terminate processes, control fans, or change power settings. Status/severity remains owned by deterministic Phase 4 rules. AI answers are advisory.

## Sensor notes

- Missing sensors remain unavailable; the runtime does not invent readings.
- Intel integrated GPU memory is shared system memory, not dedicated VRAM.
- Network `latency_ms` measures TCP connection setup, not ICMP ping.

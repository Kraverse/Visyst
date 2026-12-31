# Visyst — System Vigilance

A compact Windows desktop system monitor with a floating Electron dashboard and a separate local telemetry agent.

## Current status

- **Phase 1 complete:** Electron desktop shell and the existing dashboard are in place.
- **Phase 2 complete:** Read-only Python collectors are tracked in [`agent/runtime/`](agent/runtime/) and verified against real Windows laptop hardware.
- **Phase 3 in progress:** A loopback-only FastAPI/WebSocket telemetry service is being added. The Electron dashboard will consume live readings while preserving its existing design.
- **Later phases:** Performance intelligence, Groq AI, approval-based optimization, verification, and packaging.

## Stack

- **Desktop shell:** Electron / Node.js
- **Dashboard:** HTML, CSS, vanilla JavaScript
- **Local monitoring:** Python, psutil, optional NVIDIA NVML and LibreHardwareMonitor
- **Live bridge:** FastAPI + Uvicorn + WebSocket
- **Planned AI:** Groq API (Phase 5)

## Run the desktop dashboard

Requires Node.js 18 or later.

```powershell
npm install
npm start
```

## Run the Python runtime

Requires Python 3.9 or later. From the repository root:

```powershell
Set-Location .\agent\runtime
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Start the Phase 3 local telemetry API (keep LHM's Remote Web Server enabled):

```powershell
.\.venv\Scripts\python.exe server.py --lhm-url http://localhost:8085/data.json
```

The service binds to `127.0.0.1:8765` by default. Its health endpoint is `/health`, its latest snapshot is `/api/telemetry`, and its live WebSocket is `/ws/telemetry`. Use `--lhm-url` for a machine-specific LHM address.

## Safety and metric semantics

- Phase 2 collection and the Phase 3 API are read-only. No fan, process, or power controls are exposed.
- The telemetry API binds to loopback by default; it is not intended to be reachable from other devices.
- Unsupported sensor values remain unavailable; the agent does not fabricate readings.
- Intel integrated graphics may expose **shared system memory**, not dedicated VRAM. The agent labels that pool as `gpu_memory_type: "shared"` and does not populate dedicated `vram_*` fields from it.
- GPU utilization uses an aggregate 3D/core sensor when available; video decode, copy, and other individual engines are not treated as whole-GPU utilization.
- Network `latency_ms` is TCP connection setup time, not ICMP ping.
- Hardware sensor availability varies by laptop, driver, firmware, and LibreHardwareMonitor support.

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

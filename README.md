# Visyst — System Vigilance

A compact Windows desktop system monitor with a floating Electron dashboard and a separate local telemetry agent.

## Current status

- **Phase 1 complete:** Electron desktop shell and the existing dashboard are in place. The dashboard still uses sample metrics until live integration is built.
- **Phase 2 in progress:** Read-only Python collectors are tracked directly in [`agent/runtime/`](agent/runtime/). The agent is being validated against real Windows hardware.
- **Phase 3 not started:** No FastAPI/WebSocket bridge or live dashboard feed is included yet.
- **Later phases:** Performance intelligence, Groq AI, approval-based optimization, verification, and packaging.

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

## Run the Phase 2 monitoring agent

Requires Python 3.9 or later. From the repository root:

```powershell
Set-Location .\agent\runtime
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe hardware_diagnostic.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe monitor_agent.py --once
```

To stream JSON Lines continuously, run `monitor_agent.py` without `--once`; stop it with Ctrl+C. See [`agent/runtime/README.md`](agent/runtime/README.md) for details.

## Safety and metric semantics

- Phase 2 is read-only. It does not control fans, terminate processes, change power settings, start a server, call Groq, or modify the dashboard.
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

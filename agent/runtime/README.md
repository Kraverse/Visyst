# Visyst Python runtime

This directory contains the read-only monitoring agent and the Phase 3 local telemetry API.

## Setup

From this directory in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Phase 2 — monitoring agent

```powershell
# One-shot hardware diagnostic
.\.venv\Scripts\python.exe hardware_diagnostic.py

# Automated tests
.\.venv\Scripts\python.exe -m pytest -q

# One JSON sample
.\.venv\Scripts\python.exe monitor_agent.py --once

# Continuous JSON Lines stream (stop with Ctrl+C)
.\.venv\Scripts\python.exe monitor_agent.py
```

## Phase 3 — local telemetry API

Start the API from this directory:

```powershell
.\.venv\Scripts\python.exe server.py --lhm-url http://localhost:8085/data.json
```

The API binds to `127.0.0.1:8765` by default and samples every 2 seconds.

- Health: `http://127.0.0.1:8765/health`
- Latest JSON snapshot: `http://127.0.0.1:8765/api/telemetry`
- WebSocket stream: `ws://127.0.0.1:8765/ws/telemetry`

For a machine-specific LHM address, pass it through `--lhm-url`, for example:

```powershell
.\.venv\Scripts\python.exe server.py --lhm-url http://192.168.0.105:8085/data.json
```

The server is local-only by default. It exposes read-only telemetry and has no fan, process, power, or other system-control endpoints.

## Sensor notes

- Missing sensors remain null/unavailable; no metrics are invented.
- Intel integrated GPU shared memory is represented by `gpu_memory_type: "shared"` and `gpu_memory_*`. It is not dedicated VRAM.
- Dedicated NVIDIA framebuffer memory remains available in `vram_*`, with matching unified `gpu_memory_*` fields.
- Intel `D3D 3D` is preferred for GPU utilization. Individual video decode, copy, and processing engine loads are not treated as whole-GPU utilization.
- Network `latency_ms` is TCP connection setup time, not ICMP ping.
- The agent and API only read telemetry. They do not control fans/processes/power settings or connect to Groq.

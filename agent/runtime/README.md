# Visyst Phase 2 runtime

This directory contains the tracked Python source for the read-only local monitoring agent.

## Setup

From this directory in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Commands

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

## Sensor notes

- Missing sensors remain null/unavailable; no metrics are invented.
- Intel integrated GPU shared memory is represented by `gpu_memory_type: "shared"` and `gpu_memory_*`. It is not dedicated VRAM.
- Dedicated NVIDIA framebuffer memory remains available in `vram_*`, with matching unified `gpu_memory_*` fields.
- Intel `D3D 3D` is preferred for GPU utilization. Individual video decode, copy, and processing engine loads are not treated as whole-GPU utilization.
- Network `latency_ms` is TCP connection setup time, not ICMP ping.
- The agent only reads telemetry. It does not control fans/processes/power settings or connect to Groq.

See [`../README.md`](../README.md) for full data-source and limitation details.

# Visyst Phase 2 — Local Monitoring Agent

The read-only Python monitoring source is committed in [`runtime/`](runtime/). No archive restoration step is required.

## Setup on Windows

From the repository root:

```powershell
Set-Location .\agent\runtime
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Validate the PC

Run the one-shot diagnostic:

```powershell
.\.venv\Scripts\python.exe hardware_diagnostic.py
```

Then run automated tests and a one-sample JSON check:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q .
.\.venv\Scripts\python.exe monitor_agent.py --once
```

For continuous JSON Lines output:

```powershell
.\.venv\Scripts\python.exe monitor_agent.py
```

Stop continuous output with Ctrl+C.

## LibreHardwareMonitor (optional)

1. Run LibreHardwareMonitor.
2. Enable **Options → Remote Web Server**.
3. Keep its default endpoint at `http://localhost:8085/data.json` unless you configure another port.
4. Keep LHM running while the diagnostic or agent runs.

The Visyst client uses HTTP GET only. It does not invoke sensor control endpoints.

## Data sources and limitations

- **psutil:** CPU usage/cores/frequency where exposed, RAM, disk usage and I/O counters, network counters/interfaces, battery status, and process resource usage.
- **NVIDIA NVML:** GPU utilization, dedicated framebuffer memory, temperature, clocks, power, and fan percentage where supported by the driver.
- **LibreHardwareMonitor:** Sensor values actually exposed by its local JSON tree, including CPU/GPU temperatures, GPU engine loads, clocks, fan RPM, memory pools, and power.
- **Intel integrated GPU memory:** Shared memory is reported with `gpu_memory_type: "shared"` and `gpu_memory_*` fields. It is not reported as dedicated `vram_*`.
- **GPU utilization:** Intel's `D3D 3D` load is preferred over per-engine decode/copy/video-processing loads. Those separate engines are not substituted for whole-GPU utilization.
- **Processes:** PID 0 / Windows `System Idle Process` is excluded from top-process ranking. Other per-process CPU values may exceed 100% when a process uses more than one logical CPU.
- **Network latency:** `latency_ms` is TCP connect time to the configured host, not ICMP ping.
- Unsupported sensors remain null/unavailable. Temperature, clock, fan, and power coverage varies by hardware and driver.

## Safety

Phase 2 is read-only. It does not change fan speed, terminate processes, modify power settings, start a web server, call Groq, or integrate with the Electron dashboard.

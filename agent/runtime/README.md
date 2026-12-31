# Visyst — Phase 2: Local Monitoring Agent

A read-only Python agent that samples available hardware and operating-system metrics and emits one structured JSON object per line. Phase 2 is independent of the Electron UI: the agent does not start a server or modify the existing desktop dashboard.

> **Windows hardware validation is still required.** Unit tests run with mocked/sandbox hardware and cannot prove that a particular PC exposes a sensor. Run `hardware_diagnostic.py` on the target Windows computer and share its output before treating a sensor as supported.

## Scope and safety

- Read-only telemetry collection only.
- Missing/unsupported metrics stay `null` or absent; the agent never invents readings.
- No fan speed changes, process termination, power-profile changes, Groq calls, FastAPI server, or Electron integration.
- Process details are limited to PID, name, CPU percentage, and resident memory; command lines and file paths are not collected.

## Project layout

```text
agent/
├── requirements.txt
├── collectors.py          # psutil + normalized LHM/NVML collectors
├── gpu_nvml.py             # NVIDIA GPU telemetry via NVML
├── lhm_client.py           # read-only LHM HTTP JSON client
├── monitor_agent.py        # continuous JSONL agent
├── hardware_diagnostic.py  # one-shot hardware/sensor report
├── tests/
│   ├── test_collectors.py
│   └── test_agent.py
└── README.md
```

## Data sources

- **psutil:** CPU usage/cores/frequency where exposed, RAM, disk usage and I/O counters, network counters/interfaces, battery status, and process resource usage.
- **NVIDIA NVML (`nvidia-ml-py`):** NVIDIA GPU utilization, VRAM, temperature, clocks, fan percentage, power draw and enforced power limit, where the GPU/driver supports each query.
- **LibreHardwareMonitor (optional):** CPU/GPU/motherboard temperatures, clocks, fan RPM, and power sensors exposed by its local `data.json` endpoint. Generic LHM GPU parsing is used for AMD/Intel adapters as well as supplemental NVIDIA fields, but only for sensors actually present in the returned tree.

### LibreHardwareMonitor setup (optional)

1. Download and run [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor).
2. In LHM, enable **Options → Remote Web Server**. The default URL is `http://localhost:8085/data.json`.
3. Keep LHM running while the Visyst diagnostic/agent runs. Running LHM as Administrator can expose additional motherboard/fan sensors on some systems; only do so when you trust the downloaded application.

The Visyst client only sends HTTP GET requests to the JSON endpoint. If LHM is absent, stopped, or unavailable, the agent falls back to psutil/NVML and reports missing sensor data as unavailable.

## Setup on Windows

Requires Python 3.9 or later.

```powershell
cd Visystgent
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation, use the venv interpreter directly:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## First run: hardware diagnostic

Run this first on the actual Windows PC:

```powershell
python hardware_diagnostic.py
```

It reports available/unavailable metrics, samples network and disk throughput for approximately one second each, performs a TCP-connect latency probe, and prints the raw JSON tick.

Options:

```powershell
python hardware_diagnostic.py --no-lhm
python hardware_diagnostic.py --lhm-url http://localhost:8085/data.json
python hardware_diagnostic.py --no-latency-probe
python hardware_diagnostic.py --json-out diagnostic.json
```

The output must be reviewed before claiming that a specific metric works on the PC. In particular, temperature, fan RPM, GPU sensors, and power sensors vary significantly by motherboard, laptop vendor, GPU and driver.

## Run the continuous agent

```powershell
python monitor_agent.py                         # every 2 seconds, until Ctrl+C
python monitor_agent.py --once                  # one sample
python monitor_agent.py --count 10              # ten samples
python monitor_agent.py --interval 1            # sample every second
python monitor_agent.py --no-lhm                # skip LibreHardwareMonitor
python monitor_agent.py --top-n 10              # include up to 10 top processes
python monitor_agent.py --output metrics.jsonl  # append JSON Lines to a file
python monitor_agent.py --no-latency-probe      # disable outbound TCP probe
```

The agent prints JSON Lines to stdout. `--output` additionally appends the same records to a local JSONL file.

## Metric semantics and limitations

| Area | Fields / source | Important limitation |
|---|---|---|
| CPU | Usage, logical/physical cores, per-core usage, frequency and LHM temperature | CPU frequency/temperature depends on OS and sensor exposure. |
| RAM | Total, used, available and percentage via psutil | Hardware memory bandwidth is not exposed consistently; not currently reported as a measured value. |
| NVIDIA GPU | Utilization, VRAM, temperature, clocks, fan percentage, power draw/limit via NVML | Individual calls may be unsupported on some laptop GPUs/drivers. |
| AMD/Intel GPU | LHM-exposed utilization, VRAM, temperature, clocks, fan and power sensor values | Only sensors returned by LHM are normalized; coverage varies by device/driver. |
| Fans | RPM via LHM | Some controllers are hidden by firmware or require elevated LHM access. No fan control is performed. |
| Storage | Partition capacity, cumulative read/write counters, read/write KB/s | Latency/queue depth is not currently measured. |
| Network | Aggregate download/upload KB/s from counter deltas, adapter state/speed | `latency` is **TCP connection setup time** to the configured host, not ICMP ping or a pure network round-trip measurement. Defaults to `1.1.1.1:443` every 10 seconds. |
| Power | GPU draw/limit via NVML, CPU/LHM power sensors when exposed | CPU/system power limits are not available on every PC. Missing values remain null. |
| Battery | Charge percentage, AC/plugged state and estimated remaining time via psutil | Battery health is not exposed by psutil and is intentionally not estimated. Desktop PCs normally have no battery. |
| Processes | PID, process name, CPU percentage and resident memory | Protected processes may be skipped when Windows denies access. |

The agent does not currently measure RAM bandwidth, true ICMP ping, storage latency/queue depth, CPU package power limits unless LHM explicitly exposes them, or battery health. These should not be inferred from other metrics.

## Tests

From the `agent` directory:

```powershell
python -m pytest -v
python -m compileall -q .
```

Tests use mocks for hardware-specific behavior. They validate parsing, fallback, throughput calculations, JSON serialization, and failure handling; they do not replace the Windows diagnostic.

## JSON structure

A tick includes:

```json
{
  "timestamp": "2026-12-31T12:00:00+00:00",
  "cpu": {"logical_cores": 16, "total_usage_pct": 12.3, "temperature_c": null},
  "ram": {"total_mb": 32768.0, "used_mb": 9000.1, "available_mb": 23700.0, "used_pct": 27.5},
  "gpu": [],
  "temperatures_c": {},
  "fans": [],
  "storage": {"partitions": [], "io_totals": null, "io_throughput": {"read_kbps": null, "write_kbps": null, "interval_s": null}},
  "network": {"throughput": {"download_kbps": null, "upload_kbps": null, "interval_s": null}, "latency": {"method": "tcp_connect", "latency_ms": null}, "interfaces": []},
  "power": {"cpu_package_power_w": null, "cpu_power_limit_w": null, "lhm_power_sensors": [], "gpu_power_draw_w": []},
  "battery": null,
  "top_processes": [],
  "sources": {"nvml_available": false, "lhm_available": false, "lhm_gpu_count": 0},
  "warnings": []
}
```

All numbers above are schema examples, not measurements from a real user's device.

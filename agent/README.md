# Visyst Phase 2 — Local Monitoring Agent

This directory contains the Phase 2 Python agent source bundle.

## Extract on Windows

From the repository root in PowerShell:

```powershell
New-Item -ItemType Directory -Force .\agent\runtime
Expand-Archive -LiteralPath .\agent\visyst-phase2-agent.zip -DestinationPath .\agent\runtime -Force
Set-Location .\agent\runtime
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks environment activation, call the environment interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe hardware_diagnostic.py
```

## Validate your PC

Run the one-shot hardware diagnostic first:

```powershell
python hardware_diagnostic.py
```

Then run automated tests:

```powershell
python -m pytest -q
python -m compileall -q .
```

Start the read-only monitoring agent:

```powershell
python monitor_agent.py --once
python monitor_agent.py
```

The first command emits one JSON sample; the second emits JSON Lines continuously until Ctrl+C.

## Safety and limitations

- Phase 2 is read-only. It does not change fan speed, terminate processes, change power settings, start a server, or call Groq.
- Missing or unsupported sensors remain `null` or empty. No values are fabricated.
- LibreHardwareMonitor is optional. If used, enable its local Remote Web Server and keep it running; the default JSON endpoint is `http://localhost:8085/data.json`.
- NVIDIA GPU metrics use NVML when an NVIDIA driver/GPU exposes them. AMD/Intel GPU sensors can be read only when LibreHardwareMonitor exposes compatible data.
- Network `latency_ms` is TCP connection setup time to the configured host, not ICMP ping or a pure network round-trip measurement.
- RAM bandwidth, disk latency/queue depth, battery health, and CPU power limits may be unavailable and are not inferred.
- Unit tests and Linux smoke checks passed in the development sandbox (26 tests). They do not establish compatibility with your Windows hardware. Review the output of `hardware_diagnostic.py` on the target PC before marking Phase 2 complete.

See the bundled `README.md` for metric details, options, and troubleshooting.

# Visyst Phase 2 — Local Monitoring Agent

This folder contains the read-only Python monitoring agent bundle. The Electron dashboard is unchanged.

## Restore the source bundle on Windows

From the Visyst repository root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\agent\restore-bundle.ps1
Set-Location .\agent\runtime
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The restore script joins the numbered Base64 parts, verifies the archive SHA-256 and extracts the source into `agent/runtime`.

## Validate your PC

Run the one-shot hardware diagnostic first:

```powershell
.\.venv\Scripts\python.exe hardware_diagnostic.py
```

Then run automated tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q .
```

Start the read-only agent:

```powershell
.\.venv\Scripts\python.exe monitor_agent.py --once
.\.venv\Scripts\python.exe monitor_agent.py
```

The first command emits one JSON sample; the second emits JSON Lines continuously until Ctrl+C.

## LibreHardwareMonitor (optional)

If LHM is installed, run it and enable **Options → Remote Web Server**. The default JSON endpoint is `http://localhost:8085/data.json`. If it is not running, the agent falls back to psutil/NVML and leaves unavailable sensors null or empty.

## Safety and limitations

- Phase 2 is read-only. It does not change fan speed, terminate processes, change power settings, start a server, or call Groq.
- Missing or unsupported sensors remain `null` or empty; no values are fabricated.
- NVIDIA GPU metrics use NVML when an NVIDIA GPU/driver exposes them. AMD/Intel GPU sensor coverage depends on LibreHardwareMonitor.
- Network `latency_ms` measures TCP connection setup time to the configured host, not ICMP ping or a pure network round-trip measurement.
- RAM bandwidth, disk latency/queue depth and battery health are not inferred.
- Automated tests and sandbox smoke checks passed (26 tests), but Windows hardware compatibility is not yet verified. Run the diagnostic on your PC and review its output before marking Phase 2 complete.

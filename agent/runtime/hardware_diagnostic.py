#!/usr/bin/env python3
"""
hardware_diagnostic.py — run this FIRST, on the actual Windows PC.

This is a one-shot, read-only probe. It does not loop, does not change
anything, and does not need admin rights (though a few fields read more
if run as Administrator — it will tell you which, if any).

It prints:
  1. A human-readable report of exactly which metrics it could read on
     this machine, and which it could not (with the reason why).
  2. The full raw JSON tick (same shape monitor_agent.py produces),
     so it can be pasted back for review.

Usage:
    python hardware_diagnostic.py
    python hardware_diagnostic.py --no-lhm        # skip LibreHardwareMonitor check
    python hardware_diagnostic.py --lhm-url http://localhost:8085/data.json
"""

from __future__ import annotations

import argparse
import ctypes
import json
import platform
import sys
import time as _time

import collectors
import gpu_nvml
import lhm_client
import monitor_agent


def is_windows_admin() -> bool:
    if platform.system() != "Windows":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return False


def section(title: str) -> None:
    print(f"\n{'=' * 60}\n{title}\n{'=' * 60}")


def status_line(label: str, value, ok_extra: str = "") -> None:
    if value is None or value == [] or value == {}:
        print(f"  [ NOT AVAILABLE ] {label}")
    else:
        extra = f" {ok_extra}" if ok_extra else ""
        print(f"  [ OK ]            {label}: {value}{extra}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Visyst Phase 2 hardware diagnostic (read-only, one-shot)")
    parser.add_argument("--lhm-url", default=lhm_client.DEFAULT_LHM_URL)
    parser.add_argument("--no-lhm", action="store_true")
    parser.add_argument("--json-out", default=None, help="Optional path to also write the raw JSON tick")
    parser.add_argument("--no-latency-probe", action="store_true", help="Skip the external TCP-connect latency probe")
    args = parser.parse_args()

    print("Visyst Phase 2 — Hardware Diagnostic")
    print(f"Platform: {platform.platform()}")
    print(f"Python:   {platform.python_version()}")
    if platform.system() == "Windows":
        print(f"Running as Administrator: {is_windows_admin()}")

    warnings: list[str] = []
    collectors.psutil.cpu_percent(interval=None)
    for process in collectors.psutil.process_iter():
        try:
            process.cpu_percent(interval=None)
        except Exception:  # noqa: BLE001
            pass
    _time.sleep(0.25)

    section("LibreHardwareMonitor")
    lhm_sensors = None
    if args.no_lhm:
        print("  Skipped (--no-lhm).")
    else:
        try:
            lhm_sensors = lhm_client.fetch_sensors(url=args.lhm_url)
            print(f"  [ OK ] Reached LHM at {args.lhm_url} — {len(lhm_sensors)} sensor readings found.")
        except lhm_client.LHMUnavailable as exc:
            print(f"  [ NOT AVAILABLE ] {exc}")
            print(
                "  -> If you want motherboard/CPU temps, fan RPM, and extra clocks: "
                "install LibreHardwareMonitor (https://github.com/LibreHardwareMonitor/LibreHardwareMonitor), "
                "run it, and enable Options > Remote Web Server."
            )

    section("CPU")
    cpu = collectors.get_cpu_info(warnings, lhm_sensors)
    status_line("Logical cores", cpu["logical_cores"])
    status_line("Physical cores", cpu["physical_cores"])
    status_line("Total usage %", cpu["total_usage_pct"])
    status_line("Per-core usage %", cpu["per_core_usage_pct"])
    status_line("Frequency (MHz)", cpu["frequency_mhz"])
    status_line("Temperature (°C, psutil/LHM)", cpu["temperature_c"])
    if cpu["temperature_c"] is None and lhm_sensors:
        cpu_temp_matches = lhm_client.find_by_keyword(lhm_sensors, ["cpu package", "core (tctl", "cpu core"])
        if cpu_temp_matches:
            print(f"  [ OK, via LHM ]   CPU temperature available from LibreHardwareMonitor: "
                  f"{cpu_temp_matches[0]['value_raw']} ({cpu_temp_matches[0]['path']})")
        else:
            print("  [ NOT AVAILABLE ] CPU temperature not found via psutil or LHM.")

    section("RAM")
    ram = collectors.get_ram_info(warnings)
    for k, v in ram.items():
        status_line(k, v)

    section("GPU / GPU memory (NVIDIA NVML + generic LHM sensors)")
    nvml_status = gpu_nvml.nvml_status()
    gpus = collectors.get_gpu_info(warnings, lhm_sensors)
    if gpus:
        for g in gpus:
            print(f"  GPU {g.get('index', '?')}: {g.get('name')} [{g.get('source', 'unknown source')}]")
            for k, v in g.items():
                if k in ("index", "name", "source", "sensors", "lhm_sensors"):
                    continue
                status_line(f"  {k}", v)
    else:
        print("  [ NOT AVAILABLE ] No GPU telemetry was returned by NVML or LHM.")
    if not nvml_status["available"]:
        print("  [ INFO ]          NVIDIA NVML is unavailable; AMD/Intel/NVIDIA LHM sensor coverage depends on LHM support.")

    section("Temperatures (merged)")
    temps = collectors.get_temperatures(warnings, lhm_sensors)
    if temps:
        for k, v in temps.items():
            status_line(k, v)
    else:
        print("  [ NOT AVAILABLE ] No temperature sensors reachable from psutil or LHM.")

    section("Fans")
    fans = collectors.get_fans(warnings, lhm_sensors)
    if fans:
        for f in fans:
            status_line(f["name"], f["rpm"], ok_extra="RPM")
    else:
        print("  [ NOT AVAILABLE ] No fan RPM sensors reachable.")

    section("Storage")
    storage = collectors.get_storage_info(warnings)
    for part in storage["partitions"]:
        print(f"  {part['device']} ({part['mountpoint']}, {part['filesystem']}): "
              f"{part['used_gb']}GB / {part['total_gb']}GB ({part['used_pct']}%)")
    status_line("Disk IO totals", storage["io_totals"])
    disk_sample_1 = collectors.sample_disk_io_counters(warnings)
    _time.sleep(1.0)
    disk_sample_2 = collectors.sample_disk_io_counters(warnings)
    disk_rates = collectors.compute_disk_throughput(disk_sample_1, disk_sample_2)
    status_line("Disk read throughput (KB/s)", disk_rates["read_kbps"])
    status_line("Disk write throughput (KB/s)", disk_rates["write_kbps"])

    section("Network")
    net_sample_1 = collectors.sample_network_counters(warnings)
    print("  Sampling throughput over ~1 second...")
    _time.sleep(1.0)
    net_sample_2 = collectors.sample_network_counters(warnings)
    throughput = collectors.compute_throughput(net_sample_1, net_sample_2)
    status_line("Download (KB/s)", throughput["download_kbps"])
    status_line("Upload (KB/s)", throughput["upload_kbps"])
    latency = (
        {"host": None, "port": None, "method": "disabled", "latency_ms": None}
        if args.no_latency_probe
        else collectors.measure_tcp_connect_latency(warnings)
    )
    status_line("TCP connect latency (ms; not ICMP ping)", latency.get("latency_ms"))
    for iface in collectors.get_network_interfaces(warnings):
        print(f"  Interface {iface['name']}: up={iface['is_up']}, speed={iface['speed_mbps']} Mbps")

    section("Power sensors")
    power = collectors.get_power_info(warnings, lhm_sensors, gpus)
    status_line("CPU package power (W)", power["cpu_package_power_w"])
    status_line("CPU power limit (W; sensor only)", power["cpu_power_limit_w"])
    status_line("GPU power sensors", power["gpu_power_draw_w"])
    if power["lhm_power_sensors"]:
        for sensor in power["lhm_power_sensors"]:
            print(f"  {sensor['path']}: {sensor['watts']} W")

    section("Battery / Power")
    battery = collectors.get_battery_info(warnings)
    if battery:
        for k, v in battery.items():
            status_line(k, v)
    else:
        print("  [ NOT AVAILABLE ] No battery sensor (normal for a desktop PC).")

    section("Top processes (by CPU/RAM)")
    for p in collectors.get_top_processes(warnings, top_n=8):
        print(f"  PID {p['pid']:>6}  {p['name']:<30} CPU {p['cpu_pct']:>5}%   RAM {p['memory_mb']:>8.1f} MB")

    section("Warnings collected during this run")
    if warnings:
        for w in warnings:
            print(f"  - {w}")
    else:
        print("  (none)")

    # Build and optionally dump the same JSON shape the continuous agent produces,
    # for easy pasting back / comparison.
    tick, _, _ = monitor_agent.build_tick(
        prev_net_sample=net_sample_1,
        lhm_url=args.lhm_url,
        use_lhm=not args.no_lhm,
        top_n=8,
        prev_disk_sample=disk_sample_1,
        latency_result=latency,
    )

    section("Raw JSON tick (paste this back if asked)")
    raw = json.dumps(tick, indent=2)
    print(raw)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(raw)
        print(f"\nAlso wrote raw JSON to {args.json_out}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

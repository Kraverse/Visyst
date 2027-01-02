#!/usr/bin/env python3
"""Visyst Phase 2 read-only local monitoring agent; emits JSON Lines."""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import collectors
import gpu_nvml
import lhm_client

logger = logging.getLogger("visyst.agent")


def build_tick(
    prev_net_sample: Optional[Dict[str, Any]],
    lhm_url: str,
    use_lhm: bool,
    top_n: int,
    prev_disk_sample: Optional[Dict[str, Any]] = None,
    latency_result: Optional[Dict[str, Any]] = None,
    top_processes_snapshot: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    warnings: list[str] = []
    lhm_sensors = None
    if use_lhm:
        try:
            lhm_sensors = lhm_client.fetch_sensors(url=lhm_url)
        except lhm_client.LHMUnavailable as exc:
            warnings.append(str(exc))

    net_sample = collectors.sample_network_counters(warnings)
    disk_sample = collectors.sample_disk_io_counters(warnings)
    throughput = collectors.compute_throughput(prev_net_sample, net_sample)
    disk_throughput = collectors.compute_disk_throughput(prev_disk_sample, disk_sample)
    if latency_result and latency_result.get("error"):
        warnings.append(str(latency_result["error"]))

    cpu = collectors.get_cpu_info(warnings, lhm_sensors)
    ram = collectors.get_ram_info(warnings)
    gpus = collectors.get_gpu_info(warnings, lhm_sensors)
    storage = collectors.get_storage_info(warnings)
    storage["io_throughput"] = disk_throughput
    tick = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cpu": cpu,
        "ram": ram,
        "gpu": gpus,
        "temperatures_c": collectors.get_temperatures(warnings, lhm_sensors),
        "fans": collectors.get_fans(warnings, lhm_sensors),
        "storage": storage,
        "network": {
            "throughput": throughput,
            "latency": latency_result or {"host": None, "port": None, "method": None, "latency_ms": None},
            "interfaces": collectors.get_network_interfaces(warnings),
        },
        "power": collectors.get_power_info(warnings, lhm_sensors, gpus),
        "battery": collectors.get_battery_info(warnings),
        "top_processes": (
            collectors.get_top_processes(warnings, top_n=top_n)
            if top_processes_snapshot is None else top_processes_snapshot
        ),
        "runtime_overhead": collectors.get_runtime_overhead(warnings),
        "sources": {
            "nvml_available": gpu_nvml.nvml_status()["available"],
            "lhm_available": lhm_sensors is not None,
            "lhm_gpu_count": sum(1 for gpu in gpus if gpu.get("source") == "LibreHardwareMonitor"),
            "lhm_sensor_count": len(lhm_sensors or []),
            "windows_gpu_counters_available": any(gpu.get("windows_gpu_counters_available") for gpu in gpus),
        },
        "warnings": warnings,
    }
    return tick, net_sample, disk_sample


def main() -> int:
    parser = argparse.ArgumentParser(description="Visyst Phase 2 local monitoring agent (read-only)")
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between ticks (default 2.0)")
    parser.add_argument("--once", action="store_true", help="Collect a single tick and exit")
    parser.add_argument("--count", type=int, default=0, help="Stop after N ticks (0 = run forever)")
    parser.add_argument("--lhm-url", default=lhm_client.DEFAULT_LHM_URL, help=f"LHM JSON URL (default: {lhm_client.DEFAULT_LHM_URL})")
    parser.add_argument("--no-lhm", action="store_true", help="Never query LibreHardwareMonitor")
    parser.add_argument("--top-n", type=int, default=8, help="Number of top processes to report")
    parser.add_argument("--output", default=None, help="Optional JSONL output file")
    parser.add_argument("--latency-host", default="1.1.1.1", help="Host for TCP-connect latency probe")
    parser.add_argument("--latency-port", type=int, default=443, help="Port for TCP-connect latency probe")
    parser.add_argument("--latency-interval", type=float, default=10.0, help="Seconds between latency probes")
    parser.add_argument("--no-latency-probe", action="store_true", help="Disable external TCP latency probe")
    parser.add_argument("--quiet", action="store_true", help="Suppress stderr logging")
    args = parser.parse_args()
    if args.interval <= 0 or args.latency_interval <= 0:
        parser.error("--interval and --latency-interval must be greater than zero")

    logging.basicConfig(
        level=logging.ERROR if args.quiet else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    collectors.psutil.cpu_percent(interval=None)
    time.sleep(0.1)

    out_file = open(args.output, "a", encoding="utf-8") if args.output else None
    prev_net_sample = None
    prev_disk_sample = None
    latency_cache = None
    last_latency_at = 0.0
    ticks_done = 0
    max_ticks = 1 if args.once else args.count
    try:
        while True:
            now = time.monotonic()
            if not args.no_latency_probe and now - last_latency_at >= args.latency_interval:
                latency_cache = collectors.measure_tcp_connect_latency(
                    host=args.latency_host, port=args.latency_port
                )
                last_latency_at = now
            tick, prev_net_sample, prev_disk_sample = build_tick(
                prev_net_sample=prev_net_sample,
                lhm_url=args.lhm_url,
                use_lhm=not args.no_lhm,
                top_n=args.top_n,
                prev_disk_sample=prev_disk_sample,
                latency_result=latency_cache,
            )
            line = json.dumps(tick)
            print(line, flush=True)
            if out_file:
                out_file.write(line + "\n")
                out_file.flush()
            ticks_done += 1
            if max_ticks and ticks_done >= max_ticks:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        logger.info("Stopped by user (Ctrl+C).")
    finally:
        if out_file:
            out_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

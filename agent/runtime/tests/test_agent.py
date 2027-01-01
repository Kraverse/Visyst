"""
Integration-level tests for monitor_agent.build_tick().

Verifies the whole collection cycle runs without raising on a machine with
no NVIDIA GPU and no LibreHardwareMonitor (this sandbox), and that the
resulting tick is valid, JSON-serializable, and contains the documented
top-level keys with the right fallback behavior.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import monitor_agent  # noqa: E402


EXPECTED_TOP_LEVEL_KEYS = {
    "timestamp",
    "cpu",
    "ram",
    "gpu",
    "temperatures_c",
    "fans",
    "storage",
    "network",
    "battery",
    "power",
    "top_processes",
    "runtime_overhead",
    "sources",
    "warnings",
}


def test_build_tick_runs_without_lhm_and_without_nvidia_gpu():
    tick, net_sample, disk_sample = monitor_agent.build_tick(
        prev_net_sample=None,
        lhm_url="http://localhost:1/doesnotexist.json",
        use_lhm=False,
        top_n=5,
    )
    assert EXPECTED_TOP_LEVEL_KEYS.issubset(tick.keys())
    assert isinstance(tick["warnings"], list)
    assert tick["sources"]["lhm_available"] is False
    assert "latency" in tick["network"]
    assert "io_throughput" in tick["storage"]
    # Must always be JSON serializable (used directly as the agent's stdout contract).
    json.dumps(tick)


def test_build_tick_second_call_computes_throughput():
    import time

    tick1, sample1, disk_sample1 = monitor_agent.build_tick(
        prev_net_sample=None, lhm_url="http://x", use_lhm=False, top_n=3
    )
    # The two samples must have distinct monotonic timestamps on Windows too.
    time.sleep(0.02)
    tick2, sample2, disk_sample2 = monitor_agent.build_tick(
        prev_net_sample=sample1, lhm_url="http://x", use_lhm=False, top_n=3,
        prev_disk_sample=disk_sample1,
    )
    throughput = tick2["network"]["throughput"]
    # With a real prev sample, interval_s should be a number, not None,
    # assuming net_io_counters() is supported on this platform.
    if sample1 is not None and sample2 is not None:
        assert throughput["interval_s"] is not None
    if disk_sample1 is not None and disk_sample2 is not None:
        assert tick2["storage"]["io_throughput"]["interval_s"] is not None


def test_build_tick_never_fabricates_gpu_without_nvidia():
    tick, _, _ = monitor_agent.build_tick(
        prev_net_sample=None, lhm_url="http://x", use_lhm=False, top_n=1
    )
    # In an environment without an NVIDIA GPU, gpu must be an empty list,
    # never a fabricated entry.
    if not tick["sources"]["nvml_available"]:
        assert tick["gpu"] == []

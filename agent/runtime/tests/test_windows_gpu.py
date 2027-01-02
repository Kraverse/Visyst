"""Tests for Windows GPU performance-counter normalization."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import windows_gpu  # noqa: E402


def sample(kind, path, value):
    return {"Kind": kind, "Path": path, "Value": value}


def test_gpu_engine_and_shared_memory_counters_are_normalized():
    luid = "luid_0x00000000_0x0000A1B2_phys_0"
    rows = [
        sample("engine", rf"\GPU Engine(pid_12_{luid}_eng_3D)\Utilization Percentage", 24.5),
        sample("engine", rf"\GPU Engine(pid_13_{luid}_eng_3D)\Utilization Percentage", 12.0),
        sample("engine", rf"\GPU Engine(pid_12_{luid}_eng_VideoDecode)\Utilization Percentage", 91.0),
        sample("shared_usage", rf"\GPU Adapter Memory({luid})\Shared Usage", 1024 * 1024 * 1024),
        sample("committed", rf"\GPU Adapter Memory({luid})\Total Committed", 1024 * 1024 * 1024),
    ]
    result = windows_gpu.normalize_counter_samples(rows)
    assert result["available"] is True
    gpu = result["gpus"][0]
    assert gpu["gpu_utilization_pct"] == 91.0
    assert gpu["gpu_memory_type"] == "shared"
    assert gpu["gpu_memory_used_mb"] == 1024.0
    assert gpu["gpu_memory_shared_used_mb"] == 1024.0
    assert gpu["gpu_memory_total_mb"] is None
    assert gpu["gpu_memory_free_mb"] is None
    assert gpu["gpu_memory_utilization_pct"] is None
    assert gpu["windows_gpu_counters_available"] is True


def test_gpu_engine_utilization_uses_busiest_engine_type():
    luid = "luid_0x00000000_0x0000A1B2_phys_0"
    rows = [
        sample("engine", rf"\GPU Engine(pid_1_{luid}_eng_3D)\Utilization Percentage", 25),
        sample("engine", rf"\GPU Engine(pid_2_{luid}_eng_3D)\Utilization Percentage", 20),
        sample("engine", rf"\GPU Engine(pid_1_{luid}_eng_VideoDecode)\Utilization Percentage", 87),
    ]
    result = windows_gpu.normalize_counter_samples(rows)
    assert result["available"] is True
    assert result["gpus"][0]["gpu_utilization_pct"] == 87.0


def test_unmatched_or_non_numeric_samples_are_ignored():
    result = windows_gpu.normalize_counter_samples([
        sample("engine", r"\GPU Engine(no-luid_eng_3D)\Utilization Percentage", "n/a"),
    ])
    assert result["available"] is False
    assert result["gpus"] == []

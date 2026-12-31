"""Regression tests for LHM GPU utilization selection."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import collectors  # noqa: E402


def sensor(path, name, value, sensor_type="Load"):
    return {
        "path": path,
        "name": name,
        "value_raw": value,
        "sensor_type": sensor_type,
    }


def test_intel_d3d_3d_load_wins_over_other_d3d_engines():
    sensors = [
        sensor("GPU/Intel Iris Xe Graphics/D3D/3D", "3D", "4.6 %"),
        sensor("GPU/Intel Iris Xe Graphics/D3D/Video Decode", "Video Decode", "91.0 %"),
        sensor("GPU/Intel Iris Xe Graphics/D3D/Copy", "Copy", "38.0 %"),
        sensor("GPU/Intel Iris Xe Graphics/D3D/Video Processing", "Video Processing", "22.0 %"),
        sensor("GPU/Intel Iris Xe Graphics/D3D/Other", "Other", "99.0 %"),
    ]

    gpu = collectors._build_lhm_gpu_info(sensors)[0]
    assert gpu["name"] == "Intel Iris Xe Graphics"
    assert gpu["gpu_utilization_pct"] == 4.6


def test_unrelated_d3d_engines_do_not_masquerade_as_gpu_utilization():
    sensors = [
        sensor("GPU/Intel Iris Xe Graphics/D3D/Video Decode", "Video Decode", "91.0 %"),
        sensor("GPU/Intel Iris Xe Graphics/D3D/Copy", "Copy", "38.0 %"),
        sensor("GPU/Intel Iris Xe Graphics/D3D/Other", "Other", "99.0 %"),
    ]

    gpu = collectors._build_lhm_gpu_info(sensors)[0]
    assert gpu["gpu_utilization_pct"] is None


def test_generic_gpu_core_load_is_supported():
    sensors = [
        sensor("GPU/AMD Radeon Graphics/GPU Core", "GPU Core", "33.7 %"),
        sensor("GPU/AMD Radeon Graphics/D3D/Video Decode", "Video Decode", "88.0 %"),
    ]

    gpu = collectors._build_lhm_gpu_info(sensors)[0]
    assert gpu["gpu_utilization_pct"] == 33.7


def test_adapter_name_alone_does_not_match_every_graphics_engine():
    sensors = [
        sensor("GPU/Intel Iris Xe Graphics/D3D/Video Decode", "Video Decode", "91.0 %"),
    ]

    gpu = collectors._build_lhm_gpu_info(sensors)[0]
    assert gpu["gpu_utilization_pct"] is None


def test_intel_shared_memory_is_not_reported_as_dedicated_vram():
    sensors = [
        {
            "path": "GPU/Intel Iris Xe Graphics/D3D Shared Memory Total",
            "name": "D3D Shared Memory Total",
            "value_raw": "3966.3 MB",
            "sensor_type": "SmallData",
        },
        {
            "path": "GPU/Intel Iris Xe Graphics/D3D Shared Memory Used",
            "name": "D3D Shared Memory Used",
            "value_raw": "922.8 MB",
            "sensor_type": "SmallData",
        },
        {
            "path": "GPU/Intel Iris Xe Graphics/D3D Shared Memory Free",
            "name": "D3D Shared Memory Free",
            "value_raw": "3043.5 MB",
            "sensor_type": "SmallData",
        },
    ]

    gpu = collectors._build_lhm_gpu_info(sensors)[0]
    assert gpu["gpu_memory_type"] == "shared"
    assert gpu["gpu_memory_total_mb"] == 3966.3
    assert gpu["gpu_memory_used_mb"] == 922.8
    assert gpu["gpu_memory_free_mb"] == 3043.5
    assert gpu["gpu_memory_utilization_pct"] == 23.3
    assert gpu["vram_total_mb"] is None
    assert gpu["vram_used_mb"] is None

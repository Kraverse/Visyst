import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intelligence import PerformanceIntelligence


def base_tick():
    return {
        "timestamp": "2027-01-01T00:00:00+00:00",
        "cpu": {"total_usage_pct": 20.0, "logical_cores": 8, "temperature_c": None},
        "ram": {"used_pct": 60.0, "used_mb": 4800, "available_mb": 3200, "total_mb": 8000},
        "gpu": [],
        "temperatures_c": {},
        "storage": {"partitions": []},
        "top_processes": [],
    }


def test_cpu_requires_sustained_warning_duration():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["cpu"]["total_usage_pct"] = 88
    assert engine.analyze(tick, now=0)["issues"] == []
    assert engine.analyze(tick, now=8)["issues"] == []
    result = engine.analyze(tick, now=16)
    assert result["overall_status"] == "warning"
    assert result["issues"][0]["id"] == "cpu"
    assert result["issues"][0]["observed_duration_seconds"] == 16


def test_cpu_critical_uses_its_own_sustained_window():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["cpu"]["total_usage_pct"] = 97
    assert engine.analyze(tick, now=0)["issues"] == []
    result = engine.analyze(tick, now=9)
    assert result["overall_status"] == "critical"
    assert result["issues"][0]["severity"] == "critical"


def test_three_recovery_samples_clear_issue():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["ram"]["used_pct"] = 87
    engine.analyze(tick, now=0)
    result = engine.analyze(tick, now=11)
    assert result["active_issue_count"] == 1
    tick["ram"]["used_pct"] = 70
    engine.analyze(tick, now=12)
    engine.analyze(tick, now=14)
    result = engine.analyze(tick, now=16)
    assert result["overall_status"] == "healthy"
    assert result["issues"] == []


def test_ram_pressure_evidence_includes_available_memory():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["ram"]["used_pct"] = 94
    tick["ram"]["available_mb"] = 240
    engine.analyze(tick, now=0)
    result = engine.analyze(tick, now=9)
    issue = result["issues"][0]
    assert issue["category"] == "Memory"
    assert issue["severity"] == "critical"
    assert issue["evidence"]["available_mb"] == 240


def test_shared_gpu_memory_is_identified_without_fabricating_vram():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["gpu"] = [{
        "name": "Intel Iris Xe Graphics",
        "gpu_memory_type": "shared",
        "gpu_memory_utilization_pct": 91,
        "gpu_memory_used_mb": 3600,
        "gpu_memory_total_mb": 3966,
        "vram_total_mb": None,
    }]
    engine.analyze(tick, now=0)
    result = engine.analyze(tick, now=11)
    issue = next(i for i in result["issues"] if i["category"] == "GPU memory")
    assert issue["severity"] == "warning"
    assert issue["evidence"]["memory_type"] == "shared"
    assert issue["evidence"]["total_mb"] == 3966


def test_gpu_utilization_is_described_as_load_not_proven_bottleneck():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["gpu"] = [{"name": "Test GPU", "gpu_utilization_pct": 96}]
    engine.analyze(tick, now=0)
    result = engine.analyze(tick, now=21)
    issue = next(i for i in result["issues"] if i["id"] == "gpu-utilization-0")
    assert issue["severity"] == "warning"
    assert "does not establish" in issue["recommendation"]


def test_missing_temperature_sensors_do_not_create_zero_or_hot_alerts():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["cpu"]["temperature_c"] = None
    result = engine.analyze(tick, now=100)
    assert not any(i["category"] == "Thermal" for i in result["issues"])


def test_thermal_critical_requires_observed_temperature_sensor():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["temperatures_c"]["cpu_package"] = 93
    engine.analyze(tick, now=0)
    result = engine.analyze(tick, now=6)
    issue = next(i for i in result["issues"] if i["category"] == "Thermal")
    assert issue["severity"] == "critical"
    assert issue["evidence"]["sensor_source"] == "CPU package sensor"


def test_disk_capacity_rule_uses_real_partition_values():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["storage"]["partitions"] = [{
        "mountpoint": "C:\\\\", "used_pct": 98.0, "free_gb": 4.0, "total_gb": 475.0
    }]
    engine.analyze(tick, now=0)
    result = engine.analyze(tick, now=6)
    issue = next(i for i in result["issues"] if i["category"] == "Storage")
    assert issue["severity"] == "critical"
    assert issue["evidence"]["free_gb"] == 4.0


def test_process_analysis_reports_separate_cpu_and_memory_leaders():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["top_processes"] = [
        {"pid": 20, "name": "browser.exe", "cpu_pct": 35.0, "memory_mb": 500.0},
        {"pid": 21, "name": "editor.exe", "cpu_pct": 4.0, "memory_mb": 1800.0},
    ]
    result = engine.analyze(tick, now=1)
    process = result["process_analysis"]
    assert process["top_cpu"]["name"] == "browser.exe"
    assert process["top_memory"]["name"] == "editor.exe"
    assert process["sampled_process_count"] == 2


def test_invalid_and_missing_values_are_ignored():
    engine = PerformanceIntelligence()
    tick = base_tick()
    tick["cpu"]["total_usage_pct"] = float("nan")
    tick["ram"]["used_pct"] = "not-a-number"
    tick["gpu"] = [{"gpu_utilization_pct": None, "gpu_memory_utilization_pct": float("inf")}]
    result = engine.analyze(tick, now=1)
    assert result["issues"] == []
    assert result["overall_status"] == "healthy"

"""Evidence-based, read-only performance intelligence for Visyst.

This module analyses existing telemetry only. It never changes system state.
Rules require sustained observations and use recovery hysteresis to avoid
flickering alerts. Missing or invalid sensor values are treated as unknown.
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional


DEFAULT_THRESHOLDS: Dict[str, Dict[str, Any]] = {
    "cpu": {"warning": 85.0, "critical": 95.0, "warning_seconds": 15.0, "critical_seconds": 8.0},
    "ram": {"warning": 85.0, "critical": 92.0, "warning_seconds": 10.0, "critical_seconds": 8.0},
    "gpu_utilization": {"warning": 90.0, "critical": None, "warning_seconds": 20.0},
    "gpu_memory": {"warning": 85.0, "critical": 95.0, "warning_seconds": 10.0, "critical_seconds": 8.0},
    "cpu_temperature": {"warning": 80.0, "critical": 90.0, "warning_seconds": 8.0, "critical_seconds": 5.0},
    "gpu_temperature": {"warning": 85.0, "critical": 95.0, "warning_seconds": 8.0, "critical_seconds": 5.0},
    "disk_capacity": {"warning": 90.0, "critical": 97.0, "warning_seconds": 5.0, "critical_seconds": 5.0},
}


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _process_entry(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    pid = item.get("pid")
    name = item.get("name")
    cpu = _number(item.get("cpu_pct"))
    memory = _number(item.get("memory_mb"))
    if not isinstance(pid, int) or pid <= 0 or not isinstance(name, str) or not name.strip():
        return None
    return {
        "pid": pid,
        "name": name.strip(),
        "cpu_pct": max(0.0, cpu) if cpu is not None else None,
        "memory_mb": max(0.0, memory) if memory is not None else None,
    }


class PerformanceIntelligence:
    """Stateful threshold analyser; call once for each fresh telemetry tick."""

    def __init__(self, thresholds: Optional[Dict[str, Dict[str, Any]]] = None) -> None:
        self.thresholds = {key: dict(value) for key, value in DEFAULT_THRESHOLDS.items()}
        for key, values in (thresholds or {}).items():
            if key in self.thresholds and isinstance(values, dict):
                self.thresholds[key].update(values)
        self._windows: Dict[str, Dict[str, Any]] = {}

    def _observe(
        self,
        *,
        key: str,
        value: Any,
        threshold_key: str,
        now: float,
        category: str,
        title: str,
        unit: str,
        recommendation: str,
        probable_causes: list[str],
        extra_evidence: Optional[Dict[str, Any]] = None,
        recovery_margin: float = 5.0,
    ) -> Optional[Dict[str, Any]]:
        metric = _number(value)
        config = self.thresholds[threshold_key]
        warning = _number(config.get("warning"))
        critical = _number(config.get("critical"))
        if metric is None or warning is None:
            # A missing sensor must not keep a stale diagnosis visible.
            self._windows.pop(key, None)
            return None

        state = self._windows.setdefault(
            key,
            {"warning_since": None, "critical_since": None, "clear_samples": 0},
        )

        if metric >= warning:
            if state["warning_since"] is None:
                state["warning_since"] = now
            state["clear_samples"] = 0
        elif state["warning_since"] is not None and metric >= warning - recovery_margin:
            # Hysteresis band: tolerate small fluctuations around the threshold.
            state["clear_samples"] = 0
        elif state["warning_since"] is not None:
            state["clear_samples"] += 1
            if state["clear_samples"] >= 3:
                self._windows.pop(key, None)
                return None
        else:
            return None

        if critical is not None and metric >= critical:
            if state["critical_since"] is None:
                state["critical_since"] = now
        else:
            state["critical_since"] = None

        warning_since = state["warning_since"]
        if warning_since is None:
            return None
        warning_duration = max(0.0, now - warning_since)
        critical_since = state["critical_since"]
        critical_duration = (
            max(0.0, now - critical_since) if critical_since is not None else 0.0
        )

        warning_ready = warning_duration >= float(config.get("warning_seconds", 0.0))
        critical_ready = (
            critical is not None
            and metric >= critical
            and critical_since is not None
            and critical_duration >= float(config.get("critical_seconds", config.get("warning_seconds", 0.0)))
        )
        if not warning_ready and not critical_ready:
            return None

        severity = "critical" if critical_ready else "warning"
        observed_duration = critical_duration if critical_ready else warning_duration
        evidence: Dict[str, Any] = {
            "value": round(metric, 1),
            "unit": unit,
            "warning_threshold": warning,
            "critical_threshold": critical,
            "observed_duration_seconds": round(observed_duration, 1),
        }
        if extra_evidence:
            evidence.update(extra_evidence)
        return {
            "id": key,
            "category": category,
            "severity": severity,
            "title": title,
            "evidence": evidence,
            "probable_causes": probable_causes,
            "recommendation": recommendation,
            "observed_duration_seconds": round(observed_duration, 1),
        }

    def _process_analysis(self, tick: Dict[str, Any], issues: list[Dict[str, Any]]) -> Dict[str, Any]:
        raw_processes = tick.get("top_processes")
        if not isinstance(raw_processes, list):
            raw_processes = []
        processes = []
        for raw in raw_processes:
            if isinstance(raw, dict):
                normalized = _process_entry(raw)
                if normalized:
                    processes.append(normalized)

        cpu_leader = max(
            (p for p in processes if p["cpu_pct"] is not None),
            key=lambda p: p["cpu_pct"],
            default=None,
        )
        memory_leader = max(
            (p for p in processes if p["memory_mb"] is not None),
            key=lambda p: p["memory_mb"],
            default=None,
        )
        issue_ids = {issue["id"] for issue in issues}
        ram_total = _number((tick.get("ram") or {}).get("total_mb"))
        notable = []
        for process in processes:
            reasons = []
            if "cpu" in issue_ids and process["cpu_pct"] is not None and process["cpu_pct"] >= 20.0:
                reasons.append("High sampled process CPU while system CPU pressure is active; this is correlation, not proof of causation.")
            if (
                "ram" in issue_ids
                and ram_total
                and process["memory_mb"] is not None
                and process["memory_mb"] / ram_total >= 0.10
            ):
                reasons.append("Process holds at least 10% of physical memory while system memory pressure is active.")
            if reasons:
                notable.append({"pid": process["pid"], "name": process["name"], "cpu_pct": process["cpu_pct"], "memory_mb": process["memory_mb"], "context": reasons})

        return {
            "sampled_process_count": len(processes),
            "ranking_scope": "Top CPU and top memory processes reported by the local collector; not a complete process inventory.",
            "top_cpu": cpu_leader,
            "top_memory": memory_leader,
            "notable_during_pressure": notable[:5],
        }

    def analyze(self, tick: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
        """Return the current intelligence snapshot for one telemetry tick."""
        observed_at = time.monotonic() if now is None else float(now)
        issues: list[Dict[str, Any]] = []

        cpu = tick.get("cpu") if isinstance(tick.get("cpu"), dict) else {}
        ram = tick.get("ram") if isinstance(tick.get("ram"), dict) else {}
        issue = self._observe(
            key="cpu", value=cpu.get("total_usage_pct"), threshold_key="cpu", now=observed_at,
            category="CPU", title="CPU load remains elevated", unit="%",
            recommendation="Check the listed high-CPU processes and close only applications you recognize and no longer need.",
            probable_causes=["A CPU-intensive application, background task, or concurrent workload may be active."],
            extra_evidence={"logical_cores": cpu.get("logical_cores")},
        )
        if issue:
            issues.append(issue)

        issue = self._observe(
            key="ram", value=ram.get("used_pct"), threshold_key="ram", now=observed_at,
            category="Memory", title="System memory pressure is elevated", unit="%",
            recommendation="Review memory-heavy applications, save your work, and close only applications you recognize and no longer need.",
            probable_causes=["Several applications or one memory-intensive workload may be using most available RAM."],
            extra_evidence={"used_mb": ram.get("used_mb"), "available_mb": ram.get("available_mb"), "total_mb": ram.get("total_mb")},
        )
        if issue:
            issues.append(issue)

        gpus = tick.get("gpu") if isinstance(tick.get("gpu"), list) else []
        for index, gpu in enumerate(gpus):
            if not isinstance(gpu, dict):
                continue
            gpu_name = str(gpu.get("name") or f"GPU {index + 1}")
            shared = str(gpu.get("gpu_memory_type") or "").lower() == "shared"
            issue = self._observe(
                key=f"gpu-utilization-{index}", value=gpu.get("gpu_utilization_pct"),
                threshold_key="gpu_utilization", now=observed_at, category="GPU",
                title=f"{gpu_name} is under sustained heavy load", unit="%",
                recommendation="Check whether the graphics workload is expected; high utilization alone does not establish a performance bottleneck.",
                probable_causes=["A game, video, rendering, or other graphics workload may be using the GPU heavily."],
                extra_evidence={"gpu_name": gpu_name, "interpretation": "High utilization alone does not prove a bottleneck."},
            )
            if issue:
                issues.append(issue)

            memory_value = gpu.get("gpu_memory_utilization_pct")
            if memory_value is None:
                memory_value = gpu.get("vram_utilization_pct")
            memory_total = gpu.get("gpu_memory_total_mb") or gpu.get("vram_total_mb")
            memory_used = gpu.get("gpu_memory_used_mb") or gpu.get("vram_used_mb")
            issue = self._observe(
                key=f"gpu-memory-{index}", value=memory_value, threshold_key="gpu_memory",
                now=observed_at, category="GPU memory",
                title=f"{gpu_name} memory usage is high", unit="%",
                recommendation="Reduce the graphics workload or texture/rendering settings if you are experiencing stutter or memory errors.",
                probable_causes=["The graphics workload may be approaching the memory budget exposed by the available sensor."],
                extra_evidence={
                    "gpu_name": gpu_name,
                    "memory_type": "shared" if shared else (gpu.get("gpu_memory_type") or "reported"),
                    "used_mb": memory_used,
                    "total_mb": memory_total,
                },
            )
            if issue:
                issues.append(issue)

            gpu_temp = gpu.get("temperature_c")
            issue = self._observe(
                key=f"gpu-temperature-{index}", value=gpu_temp, threshold_key="gpu_temperature",
                now=observed_at, category="Thermal",
                title=f"{gpu_name} temperature is elevated", unit="°C",
                recommendation="Reduce sustained GPU workload and check that the laptop vents are unobstructed.",
                probable_causes=["Sustained graphics load or restricted cooling airflow may be increasing GPU temperature."],
                extra_evidence={"gpu_name": gpu_name, "sensor_available": True},
            )
            if issue:
                issues.append(issue)

        temperatures = tick.get("temperatures_c") if isinstance(tick.get("temperatures_c"), dict) else {}
        cpu_temp = temperatures.get("cpu_package")
        temp_source = "CPU package sensor"
        if cpu_temp is None:
            cpu_temp = cpu.get("temperature_c")
            temp_source = "CPU temperature sensor"
        issue = self._observe(
            key="cpu-temperature", value=cpu_temp, threshold_key="cpu_temperature",
            now=observed_at, category="Thermal", title="CPU temperature is elevated", unit="°C",
            recommendation="Reduce sustained CPU workload and keep the laptop vents unobstructed; investigate cooling if temperatures remain high.",
            probable_causes=["A sustained CPU workload or restricted cooling airflow may be increasing package temperature."],
            extra_evidence={"sensor_source": temp_source if _number(cpu_temp) is not None else None},
        )
        if issue:
            issues.append(issue)

        storage = tick.get("storage") if isinstance(tick.get("storage"), dict) else {}
        partitions = storage.get("partitions") if isinstance(storage.get("partitions"), list) else []
        for partition in partitions:
            if not isinstance(partition, dict):
                continue
            used_pct = partition.get("used_pct")
            mountpoint = str(partition.get("mountpoint") or partition.get("device") or "volume")
            issue = self._observe(
                key=f"disk-capacity:{mountpoint}", value=used_pct, threshold_key="disk_capacity",
                now=observed_at, category="Storage", title=f"Storage is nearing capacity ({mountpoint})", unit="%",
                recommendation="Review large downloads, temporary files, and applications; remove only files you know are safe to delete.",
                probable_causes=["The volume has limited free capacity remaining."],
                extra_evidence={"mountpoint": mountpoint, "free_gb": partition.get("free_gb"), "total_gb": partition.get("total_gb")},
            )
            if issue:
                issues.append(issue)

        severity_order = {"critical": 0, "warning": 1, "info": 2}
        issues.sort(key=lambda item: (severity_order.get(item["severity"], 3), item["category"], item["id"]))
        status = "critical" if any(i["severity"] == "critical" for i in issues) else (
            "warning" if issues else "healthy"
        )
        summary = (
            f"{len(issues)} sustained performance issue(s) detected."
            if issues else "No sustained performance issues detected from the available telemetry."
        )
        return {
            "overall_status": status,
            "generated_at": tick.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            "summary": summary,
            "active_issue_count": len(issues),
            "issues": issues,
            "process_analysis": self._process_analysis(tick, issues),
        }

"""Read-only system metric collectors for the Visyst Phase 2 agent.

Unavailable sensors are represented as None/empty collections, never as
estimated values. This module only reads telemetry; it never changes fan
speeds, process state, power settings, or other system configuration.
"""
from __future__ import annotations

import logging
import platform
import re
import socket
import time
from typing import Any, Dict, List, Optional, Tuple

import psutil

import gpu_nvml
import lhm_client
import windows_gpu

logger = logging.getLogger("visyst.collectors")
_RUNTIME_PROCESS = psutil.Process()
_NUMBER_RE = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)")
_THOUSANDS_RE = re.compile(r"^[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_GPU_TOKENS = ("gpu", "graphics", "radeon", "geforce", "nvidia", "intel arc", "iris", "uhd graphics")


def _safe(fn, *args, warnings: Optional[List[str]] = None, label: str = "", **kwargs):
    """Call a collector safely; return None and optionally record the error."""
    if fn is None:
        return None
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        message = f"{label or getattr(fn, '__name__', 'call')} failed: {exc}"
        logger.debug(message)
        if warnings is not None:
            warnings.append(message)
        return None


def _number_and_unit(raw: Any) -> Tuple[Optional[float], str]:
    """Parse the first numeric value and its trailing unit from an LHM value."""
    if raw is None:
        return None, ""
    text = str(raw).strip()
    match = _NUMBER_RE.search(text)
    if not match:
        return None, ""
    token = match.group(0)
    if _THOUSANDS_RE.match(token):
        number = float(token.replace(",", ""))
    else:
        number = float(token.replace(",", "."))
    return number, text[match.end():].strip().lower()


def _sensor_type(entry: Dict[str, Any]) -> str:
    return str(entry.get("sensor_type") or "").lower()


def _sensor_text(entry: Dict[str, Any]) -> str:
    return f"{entry.get('path', '')} {entry.get('name', '')}".lower()


def _gpu_utilization_priority(entry: Dict[str, Any]) -> int:
    """Rank only aggregate GPU load sensors; ignore unrelated D3D engines.

    Intel LHM exposes the adapter's main 3D engine as "D3D 3D" (Load).
    Other engines such as Video Decode, Copy and Video Processing are not
    whole-GPU utilization and must never overwrite that reading.
    """
    value, unit = _number_and_unit(entry.get("value_raw"))
    kind = _sensor_type(entry)
    if value is None or not ("load" in kind or "%" in unit):
        return 0

    name = str(entry.get("name") or "").strip().lower()
    path_parts = [part.strip().lower() for part in str(entry.get("path") or "").split("/") if part.strip()]
    # Deliberately exclude the adapter's parent name (e.g. "Intel Iris Xe Graphics"):
    # the word "graphics" there must not make every child engine look like GPU load.
    local_label = " ".join([name, *path_parts[-2:]])
    excluded_engines = (
        "video decode", "video processing", "video encode", "copy",
        "overlay", "gdi render", "shared memory", "other",
    )
    if any(token in local_label for token in excluded_engines):
        return 0

    normalized = re.sub(r"[^a-z0-9]+", " ", local_label).strip()
    if re.search(r"\bd3d\s+3d\b", normalized):
        return 100
    if re.search(r"\b(?:gpu|graphics)\s+(?:core|usage|load)\b", normalized):
        return 80
    if re.search(r"\bcore\s+(?:load|usage)\b", normalized):
        return 70
    if name in {"core", "gpu", "graphics"}:
        return 40
    return 0


def _gpu_group_name(entry: Dict[str, Any]) -> Optional[str]:
    """Return the GPU device ancestor for an LHM sensor, if identifiable."""
    path_parts = [part for part in str(entry.get("path") or "").split("/") if part]
    ancestors = path_parts[:-1]
    # Prefer a named adapter (e.g. AMD Radeon RX...) over a generic GPU node.
    for part in reversed(ancestors):
        low = part.lower()
        if any(token in low for token in _GPU_TOKENS if token not in ("gpu", "graphics")):
            return part
    for part in reversed(ancestors):
        low = part.lower()
        if "gpu" in low or "graphics" in low:
            return part
    name = str(entry.get("name") or "").lower()
    path = str(entry.get("path") or "").lower()
    if any(token in f"{path} {name}" for token in ("gpu core", "gpu memory", "gpu fan", "gpu hot spot")):
        return "GPU"
    return None


def _build_lhm_gpu_info(sensors: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Normalize common LHM AMD/Intel/NVIDIA adapter sensors without guessing."""
    if not sensors:
        return []
    groups: Dict[str, Dict[str, Any]] = {}
    gpu_load_candidates: Dict[str, List[Tuple[int, float]]] = {}
    for entry in sensors:
        device_name = _gpu_group_name(entry)
        if not device_name:
            continue
        record = groups.setdefault(device_name, {
            "name": device_name,
            "source": "LibreHardwareMonitor",
            "gpu_utilization_pct": None,
            "vram_total_mb": None,
            "vram_used_mb": None,
            "vram_free_mb": None,
            "vram_utilization_pct": None,
            "gpu_memory_type": None,
            "gpu_memory_total_mb": None,
            "gpu_memory_used_mb": None,
            "gpu_memory_free_mb": None,
            "gpu_memory_utilization_pct": None,
            "temperature_c": None,
            "hot_spot_temperature_c": None,
            "clock_graphics_mhz": None,
            "clock_memory_mhz": None,
            "power_draw_w": None,
            "fan_rpm": None,
            "sensors": [],
        })
        value, unit = _number_and_unit(entry.get("value_raw"))
        text = _sensor_text(entry)
        kind = _sensor_type(entry)
        record["sensors"].append({
            "name": entry.get("name"),
            "path": entry.get("path"),
            "type": entry.get("sensor_type"),
            "value": entry.get("value_raw"),
        })
        if value is None:
            continue

        if "hot spot" in text and ("temperature" in kind or "°c" in unit or "c" == unit[:1]):
            record["hot_spot_temperature_c"] = value
        elif ("temperature" in kind or "°c" in unit or "°" in unit) and any(k in text for k in ("gpu", "graphics", "junction", "hot spot")):
            record["temperature_c"] = value if record["temperature_c"] is None else record["temperature_c"]
        elif ("fan" in kind or "rpm" in unit) and "fan" in text:
            record["fan_rpm"] = value
        elif ("power" in kind or unit in ("w", "watt", "watts")) and "power" in text:
            record["power_draw_w"] = value
        elif ("clock" in kind or unit in ("mhz", "ghz")) and any(k in text for k in ("clock", "core", "memory")):
            mhz = value * 1000 if unit == "ghz" else value
            if "memory" in text:
                record["clock_memory_mhz"] = mhz
            elif record["clock_graphics_mhz"] is None:
                record["clock_graphics_mhz"] = mhz
        elif _gpu_utilization_priority(entry):
            priority = _gpu_utilization_priority(entry)
            gpu_load_candidates.setdefault(device_name, []).append((priority, value))
        elif ("memory" in text or "vram" in text) and "%" in unit:
            if "shared" in text:
                record["gpu_memory_type"] = "shared"
                record["gpu_memory_utilization_pct"] = value
            elif "dedicated" in text or "vram" in text:
                record["gpu_memory_type"] = "dedicated"
                record["vram_utilization_pct"] = value
                record["gpu_memory_utilization_pct"] = value
            else:
                record["gpu_memory_type"] = record["gpu_memory_type"] or "unknown"
                record["gpu_memory_utilization_pct"] = value
        elif ("memory" in text or "vram" in text) and unit in ("mb", "mib", "gb", "gib"):
            mb = value * 1024 if unit in ("gb", "gib") else value
            if "shared" in text:
                record["gpu_memory_type"] = "shared"
                if any(k in text for k in ("total", "available")):
                    record["gpu_memory_total_mb"] = mb if record["gpu_memory_total_mb"] is None else record["gpu_memory_total_mb"]
                elif "free" in text:
                    record["gpu_memory_free_mb"] = mb
                elif "used" in text:
                    record["gpu_memory_used_mb"] = mb
            elif "dedicated" in text or "vram" in text:
                record["gpu_memory_type"] = "dedicated"
                if any(k in text for k in ("total", "available")):
                    record["vram_total_mb"] = mb if record["vram_total_mb"] is None else record["vram_total_mb"]
                    record["gpu_memory_total_mb"] = mb if record["gpu_memory_total_mb"] is None else record["gpu_memory_total_mb"]
                elif any(k in text for k in ("used", "dedicated")):
                    record["vram_used_mb"] = mb
                    record["gpu_memory_used_mb"] = mb
            else:
                record["gpu_memory_type"] = record["gpu_memory_type"] or "unknown"
                if any(k in text for k in ("total", "available")):
                    record["gpu_memory_total_mb"] = mb if record["gpu_memory_total_mb"] is None else record["gpu_memory_total_mb"]
                elif "free" in text:
                    record["gpu_memory_free_mb"] = mb
                elif "used" in text:
                    record["gpu_memory_used_mb"] = mb

    output = []
    for device_name, record in groups.items():
        candidates = gpu_load_candidates.get(device_name, [])
        if candidates:
            best_priority = max(priority for priority, _ in candidates)
            best_values = [value for priority, value in candidates if priority == best_priority]
            # Multiple copies of the same highest-priority aggregate sensor can
            # occur in some LHM trees; use the strongest sample, never sum engines.
            record["gpu_utilization_pct"] = round(min(max(max(best_values), 0.0), 100.0), 1)

        total = record.get("vram_total_mb")
        used = record.get("vram_used_mb")
        if total is not None and used is not None and total > 0:
            record["vram_free_mb"] = max(total - used, 0)
            if record["vram_utilization_pct"] is None:
                record["vram_utilization_pct"] = round(min(max(used / total * 100, 0), 100), 1)

        memory_total = record.get("gpu_memory_total_mb")
        memory_used = record.get("gpu_memory_used_mb")
        memory_free = record.get("gpu_memory_free_mb")
        if memory_total is not None and memory_total > 0:
            if memory_used is None and memory_free is not None:
                memory_used = max(memory_total - memory_free, 0)
                record["gpu_memory_used_mb"] = memory_used
            if memory_free is None and memory_used is not None:
                memory_free = max(memory_total - memory_used, 0)
                record["gpu_memory_free_mb"] = memory_free
            if memory_used is not None and record["gpu_memory_utilization_pct"] is None:
                record["gpu_memory_utilization_pct"] = round(min(max(memory_used / memory_total * 100, 0), 100), 1)

        output.append(record)
    return output


# CPU -----------------------------------------------------------------------

def get_cpu_info(warnings: List[str], lhm_sensors: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "logical_cores": _safe(psutil.cpu_count, logical=True, warnings=warnings, label="cpu_count(logical)"),
        "physical_cores": _safe(psutil.cpu_count, logical=False, warnings=warnings, label="cpu_count(physical)"),
        "total_usage_pct": _safe(psutil.cpu_percent, interval=None, warnings=warnings, label="cpu_percent"),
        "per_core_usage_pct": _safe(psutil.cpu_percent, interval=None, percpu=True, warnings=warnings, label="cpu_percent(percpu)"),
        "frequency_mhz": None,
        "clock_sensors_mhz": [],
        "temperature_c": None,
    }
    freq = _safe(psutil.cpu_freq, warnings=warnings, label="cpu_freq")
    if freq is not None:
        info["frequency_mhz"] = {
            "current": round(freq.current, 1) if freq.current else None,
            "min": round(freq.min, 1) if freq.min else None,
            "max": round(freq.max, 1) if freq.max else None,
        }

    temps = _safe(getattr(psutil, "sensors_temperatures", None), warnings=None) if hasattr(psutil, "sensors_temperatures") else None
    if temps:
        for _, entries in temps.items():
            for entry in entries:
                name = (entry.label or "").lower()
                if "cpu" in name or "core" in name or "package" in name or not name:
                    info["temperature_c"] = entry.current
                    break
            if info["temperature_c"] is not None:
                break

    if lhm_sensors:
        cpu_temperature_candidates = []
        for entry in lhm_sensors:
            text = _sensor_text(entry)
            kind = _sensor_type(entry)
            value, unit = _number_and_unit(entry.get("value_raw"))
            if value is None or "cpu" not in text:
                continue
            if ("temperature" in kind or "°c" in unit or "°" in unit):
                cpu_temperature_candidates.append(("package" in text, value))
            if ("clock" in kind or unit in ("mhz", "ghz")) and any(k in text for k in ("core", "package", "cpu")):
                mhz = value * 1000 if unit == "ghz" else value
                info["clock_sensors_mhz"].append({"name": entry.get("name"), "mhz": round(mhz, 1)})
        if info["temperature_c"] is None and cpu_temperature_candidates:
            # Prefer an explicitly named package sensor; otherwise expose the first CPU sensor.
            cpu_temperature_candidates.sort(key=lambda item: item[0], reverse=True)
            info["temperature_c"] = cpu_temperature_candidates[0][1]
        if info["frequency_mhz"] is None and info["clock_sensors_mhz"]:
            values = [entry["mhz"] for entry in info["clock_sensors_mhz"]]
            info["frequency_mhz"] = {"current": max(values), "min": None, "max": None, "source": "LibreHardwareMonitor"}
    return info


# RAM -----------------------------------------------------------------------

def get_ram_info(warnings: List[str]) -> Dict[str, Any]:
    vm = _safe(psutil.virtual_memory, warnings=warnings, label="virtual_memory")
    if vm is None:
        return {"total_mb": None, "used_mb": None, "available_mb": None, "used_pct": None}
    return {
        "total_mb": round(vm.total / (1024 ** 2), 1),
        "used_mb": round(vm.used / (1024 ** 2), 1),
        "available_mb": round(vm.available / (1024 ** 2), 1),
        "used_pct": vm.percent,
    }


# GPU -----------------------------------------------------------------------

def get_gpu_info(warnings: List[str], lhm_sensors: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    status = gpu_nvml.nvml_status()
    gpus: List[Dict[str, Any]] = []
    if status["available"]:
        gpus = _safe(gpu_nvml.list_gpus, warnings=warnings, label="nvml_list_gpus") or []
    elif status.get("error"):
        warnings.append(f"NVML unavailable (no NVIDIA GPU or driver/NVML missing): {status['error']}")

    # LibreHardwareMonitor covers Intel/AMD sensors and supplements NVIDIA.
    lhm_gpus = _build_lhm_gpu_info(lhm_sensors)
    for lhm_gpu in lhm_gpus:
        candidate = str(lhm_gpu.get("name") or "").lower()
        matched = None
        for gpu in gpus:
            nv_name = str(gpu.get("name") or "").lower()
            if (candidate == "gpu" and len(gpus) == 1) or (
                candidate != "gpu" and (candidate in nv_name or nv_name in candidate)
            ):
                matched = gpu
                break
        if matched is None:
            gpus.append({"index": len(gpus), **lhm_gpu})
            continue
        for key in (
            "gpu_utilization_pct", "vram_total_mb", "vram_used_mb", "vram_free_mb",
            "vram_utilization_pct", "gpu_memory_type", "gpu_memory_total_mb",
            "gpu_memory_used_mb", "gpu_memory_free_mb", "gpu_memory_utilization_pct",
            "temperature_c", "clock_graphics_mhz", "clock_memory_mhz",
            "power_draw_w", "fan_rpm",
        ):
            if matched.get(key) is None and lhm_gpu.get(key) is not None:
                matched[key] = lhm_gpu[key]
        matched["lhm_sensors"] = lhm_gpu.get("sensors", [])
        matched["telemetry_sources"] = list(dict.fromkeys(
            [*(matched.get("telemetry_sources") or [matched.get("source")]), "LibreHardwareMonitor"]
        ))

    # Windows GPU Engine + Adapter Memory counters provide a fallback for
    # supported Intel/AMD integrated graphics when NVML is not applicable
    # and LHM is unavailable. Shared memory is never labelled as dedicated VRAM.
    windows_result = _safe(windows_gpu.collect_metrics, warnings=warnings, label="windows_gpu_counters") or {}
    windows_rows = windows_result.get("gpus", []) if isinstance(windows_result, dict) else []
    for windows_row in windows_rows:
        matched = gpus[0] if len(gpus) == 1 and len(windows_rows) == 1 else None
        if matched is None:
            row = {"index": len(gpus), **windows_row}
            row["telemetry_sources"] = ["Windows GPU Performance Counters"]
            gpus.append(row)
            continue

        for key in (
            "gpu_utilization_pct", "gpu_memory_type", "gpu_memory_total_mb",
            "gpu_memory_used_mb", "gpu_memory_free_mb", "gpu_memory_utilization_pct",
        ):
            if matched.get(key) is None and windows_row.get(key) is not None:
                matched[key] = windows_row[key]
        matched["windows_gpu_counters_available"] = True
        matched["telemetry_sources"] = list(dict.fromkeys(
            [*(matched.get("telemetry_sources") or [matched.get("source")]), "Windows GPU Performance Counters"]
        ))

    return gpus


# Temperatures ---------------------------------------------------------------

def get_temperatures(warnings: List[str], lhm_sensors: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    temps: Dict[str, Optional[float]] = {}
    psutil_temps = _safe(getattr(psutil, "sensors_temperatures", None), warnings=None) if hasattr(psutil, "sensors_temperatures") else None
    if psutil_temps:
        for chip, entries in psutil_temps.items():
            for entry in entries:
                key = f"{chip}_{entry.label}" if entry.label else chip
                temps[key] = entry.current
    if lhm_sensors:
        wanted = {
            "cpu_package": ["cpu package", "core (tctl", "cpu core"],
            "motherboard": ["motherboard", "system"],
            "gpu_core": ["gpu core", "gpu temperature", "graphics temperature"],
            "gpu_hot_spot": ["gpu hot spot"],
            "vrm": ["vrm"],
        }
        for key, keywords in wanted.items():
            if key in temps and temps[key] is not None:
                continue
            matches = lhm_client.find_by_keyword(lhm_sensors, keywords)
            for match in matches:
                value, unit = _number_and_unit(match.get("value_raw"))
                kind = _sensor_type(match)
                if value is not None and ("temperature" in kind or "°c" in unit or "°" in unit):
                    temps[key] = value
                    break
    if not lhm_sensors:
        warnings.append("LibreHardwareMonitor not reachable; Windows CPU/GPU temperature and fan coverage may be limited.")
    if not temps:
        warnings.append("No temperature sensors available from psutil or LibreHardwareMonitor.")
    return temps


# Fans ----------------------------------------------------------------------

def get_fans(warnings: List[str], lhm_sensors: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    if not lhm_sensors:
        warnings.append("No fan RPM data: LibreHardwareMonitor not reachable; psutil has no cross-platform fan sensor API.")
        return []
    fans = []
    for entry in lhm_sensors:
        value, unit = _number_and_unit(entry.get("value_raw"))
        if value is not None and ("fan" in _sensor_type(entry) or "rpm" in unit) and "fan" in _sensor_text(entry):
            fans.append({"name": entry.get("path") or entry.get("name"), "rpm": value, "source": "LibreHardwareMonitor"})
    if not fans:
        warnings.append("LibreHardwareMonitor is reachable but exposes no fan RPM sensors.")
    return fans


# Storage -------------------------------------------------------------------

def get_storage_info(warnings: List[str]) -> Dict[str, Any]:
    disks = []
    partitions = _safe(psutil.disk_partitions, warnings=warnings, label="disk_partitions") or []
    for part in partitions:
        usage = _safe(psutil.disk_usage, part.mountpoint, warnings=None, label=f"disk_usage({part.mountpoint})")
        disks.append({
            "device": part.device, "mountpoint": part.mountpoint, "filesystem": part.fstype,
            "total_gb": round(usage.total / (1024 ** 3), 2) if usage else None,
            "used_gb": round(usage.used / (1024 ** 3), 2) if usage else None,
            "free_gb": round(usage.free / (1024 ** 3), 2) if usage else None,
            "used_pct": usage.percent if usage else None,
        })
    io = _safe(psutil.disk_io_counters, warnings=warnings, label="disk_io_counters")
    io_dict = None if io is None else {
        "read_mb_total": round(io.read_bytes / (1024 ** 2), 1),
        "write_mb_total": round(io.write_bytes / (1024 ** 2), 1),
        "read_time_ms_total": getattr(io, "read_time", None),
        "write_time_ms_total": getattr(io, "write_time", None),
    }
    return {"partitions": disks, "io_totals": io_dict}


def sample_disk_io_counters(warnings: List[str]) -> Optional[Dict[str, Any]]:
    io = _safe(psutil.disk_io_counters, warnings=warnings, label="disk_io_counters")
    if io is None:
        return None
    return {"read_bytes": io.read_bytes, "write_bytes": io.write_bytes, "timestamp": time.monotonic()}


def compute_disk_throughput(prev: Optional[Dict[str, Any]], curr: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not prev or not curr:
        return {"read_kbps": None, "write_kbps": None, "interval_s": None}
    dt = curr["timestamp"] - prev["timestamp"]
    if dt <= 0:
        return {"read_kbps": None, "write_kbps": None, "interval_s": None}
    read = (curr["read_bytes"] - prev["read_bytes"]) / dt / 1024
    write = (curr["write_bytes"] - prev["write_bytes"]) / dt / 1024
    return {"read_kbps": round(max(read, 0), 2), "write_kbps": round(max(write, 0), 2), "interval_s": round(dt, 3)}


# Network -------------------------------------------------------------------

def sample_network_counters(warnings: List[str]) -> Optional[Dict[str, int]]:
    io = _safe(psutil.net_io_counters, warnings=warnings, label="net_io_counters")
    if io is None:
        return None
    return {"bytes_sent": io.bytes_sent, "bytes_recv": io.bytes_recv, "timestamp": time.monotonic()}


def compute_throughput(prev: Optional[Dict[str, Any]], curr: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not prev or not curr:
        return {"download_kbps": None, "upload_kbps": None, "interval_s": None}
    dt = curr["timestamp"] - prev["timestamp"]
    if dt <= 0:
        return {"download_kbps": None, "upload_kbps": None, "interval_s": None}
    down = (curr["bytes_recv"] - prev["bytes_recv"]) / dt / 1024
    up = (curr["bytes_sent"] - prev["bytes_sent"]) / dt / 1024
    return {"download_kbps": round(max(down, 0), 2), "upload_kbps": round(max(up, 0), 2), "interval_s": round(dt, 3)}


def measure_tcp_connect_latency(
    warnings: Optional[List[str]] = None, host: str = "1.1.1.1", port: int = 443, timeout: float = 0.5
) -> Dict[str, Any]:
    """Measure TCP connection setup time (not ICMP ping/round-trip latency)."""
    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            elapsed = (time.perf_counter() - started) * 1000
        return {"host": host, "port": port, "method": "tcp_connect", "latency_ms": round(elapsed, 2)}
    except OSError as exc:
        message = f"TCP latency probe to {host}:{port} unavailable: {exc}"
        if warnings is not None:
            warnings.append(message)
        return {"host": host, "port": port, "method": "tcp_connect", "latency_ms": None, "error": message}


def get_network_interfaces(warnings: List[str]) -> List[Dict[str, Any]]:
    stats = _safe(psutil.net_if_stats, warnings=warnings, label="net_if_stats") or {}
    return [{"name": name, "is_up": st.isup, "speed_mbps": st.speed if st.speed else None} for name, st in stats.items()]


# Power / battery -----------------------------------------------------------

def get_power_info(warnings: List[str], lhm_sensors: Optional[List[Dict[str, Any]]], gpus: List[Dict[str, Any]]) -> Dict[str, Any]:
    power_sensors = []
    cpu_package_power_w = None
    cpu_power_limit_w = None
    for entry in lhm_sensors or []:
        value, unit = _number_and_unit(entry.get("value_raw"))
        kind = _sensor_type(entry)
        text = _sensor_text(entry)
        if value is None or not ("power" in kind or "power" in text or unit in ("w", "watt", "watts")):
            continue
        watts = value * 1000 if unit in ("mw", "milliwatt", "milliwatts") else value
        sensor = {"name": entry.get("name"), "path": entry.get("path"), "watts": round(watts, 2), "raw": entry.get("value_raw")}
        power_sensors.append(sensor)
        if "cpu" in text and "limit" in text and cpu_power_limit_w is None:
            cpu_power_limit_w = round(watts, 2)
        elif "cpu" in text and cpu_package_power_w is None:
            cpu_package_power_w = round(watts, 2)
    return {
        "cpu_package_power_w": cpu_package_power_w,
        "cpu_power_limit_w": cpu_power_limit_w,
        "lhm_power_sensors": power_sensors,
        "gpu_power_draw_w": [{"name": gpu.get("name"), "watts": gpu.get("power_draw_w")} for gpu in gpus if gpu.get("power_draw_w") is not None],
        "note": "Power limits and draw are reported only when a supported sensor exposes them; missing values are not inferred.",
    }


def get_battery_info(warnings: List[str]) -> Optional[Dict[str, Any]]:
    sensor = getattr(psutil, "sensors_battery", None)
    if sensor is None:
        return None
    battery = _safe(sensor, warnings=warnings, label="sensors_battery")
    if battery is None:
        return None
    return {
        "percent": battery.percent,
        "plugged_in": battery.power_plugged,
        "seconds_left": battery.secsleft if isinstance(battery.secsleft, int) else None,
        "health_pct": None,
        "health_note": "Battery health is not exposed by psutil; no estimate is provided.",
    }


# Runtime overhead ----------------------------------------------------------

def get_runtime_overhead(warnings: List[str]) -> Dict[str, Optional[float]]:
    """Measure this Python service's CPU (one-core equivalent) and resident RAM."""
    try:
        cpu_pct = _RUNTIME_PROCESS.cpu_percent(interval=None)
        memory_mb = _RUNTIME_PROCESS.memory_info().rss / (1024 ** 2)
        return {
            "cpu_pct_single_core": round(max(0.0, float(cpu_pct)), 2),
            "memory_mb": round(max(0.0, float(memory_mb)), 2),
        }
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess) as exc:
        warnings.append(f"Runtime overhead sampling unavailable: {exc}")
        return {"cpu_pct_single_core": None, "memory_mb": None}


# Processes -----------------------------------------------------------------

def get_top_processes(warnings: List[str], top_n: int = 8) -> List[Dict[str, Any]]:
    """Return the union of the top CPU and top memory processes.

    Each process is sampled once. The result may contain up to 2 * top_n
    entries so process intelligence can rank both resources independently.
    """
    procs = []
    # PID 0 / Windows "System Idle Process" represents unused CPU capacity.
    for process in psutil.process_iter(["pid", "name"]):
        try:
            name = process.info.get("name")
            if process.pid == 0 or str(name or "").casefold() == "system idle process":
                continue
            with process.oneshot():
                cpu = process.cpu_percent(interval=None)
                mem = process.memory_info().rss
            procs.append({
                "pid": process.pid,
                "name": name,
                "cpu_pct": cpu,
                "memory_mb": round(mem / (1024 ** 2), 1),
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"process_iter entry failed: {exc}")

    if top_n <= 0:
        return []
    by_cpu = sorted(procs, key=lambda item: item["cpu_pct"] or 0, reverse=True)[:top_n]
    by_memory = sorted(procs, key=lambda item: item["memory_mb"] or 0, reverse=True)[:top_n]
    selected = {item["pid"]: item for item in by_cpu}
    for item in by_memory:
        selected.setdefault(item["pid"], item)
    return sorted(
        selected.values(),
        key=lambda item: (item["cpu_pct"] or 0, item["memory_mb"] or 0),
        reverse=True,
    )


def get_static_system_info(warnings: List[str]) -> Dict[str, Any]:
    return {
        "hostname": _safe(socket.gethostname, warnings=warnings, label="gethostname"),
        "os": platform.platform(),
        "python_version": platform.python_version(),
        "cpu_model": platform.processor() or None,
    }

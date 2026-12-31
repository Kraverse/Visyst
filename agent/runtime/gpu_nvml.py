"""
gpu_nvml.py — read-only NVIDIA GPU telemetry via NVML.

Uses the nvidia-ml-py package (import name: pynvml), a maintained Python
binding for NVIDIA's NVML library. Every function here is read-only: no
clocks, power limits, or fan curves are ever set.

NVML initialization is attempted only once per process. On machines without
an NVIDIA GPU/driver, the failed result is cached so the monitoring loop does
not repeatedly retry initialization or flood logs. Restart Visyst after
installing/changing an NVIDIA driver to retry.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger("visyst.nvml")

try:
    import pynvml  # provided by the nvidia-ml-py package

    _NVML_IMPORT_ERROR: Optional[str] = None
except ImportError as exc:  # pragma: no cover - exercised only when package missing
    pynvml = None  # type: ignore
    _NVML_IMPORT_ERROR = str(exc)

_initialized = False
_init_attempted = False
_init_error: Optional[str] = None


def _ensure_init() -> bool:
    """Attempt NVML initialization once; cache success or failure."""
    global _initialized, _init_attempted, _init_error

    if _init_attempted:
        return _initialized

    # Mark the attempt before calling the driver so even repeated failures
    # (including a missing shared library) are cached for this process.
    _init_attempted = True

    if pynvml is None:
        _init_error = _NVML_IMPORT_ERROR or "pynvml is unavailable"
        logger.debug("NVML unavailable: %s", _init_error)
        return False

    try:
        pynvml.nvmlInit()
        _initialized = True
        _init_error = None
        return True
    except Exception as exc:  # noqa: BLE001
        _init_error = str(exc)
        logger.info(
            "NVML unavailable; NVIDIA-only telemetry disabled for this process: %s",
            exc,
        )
        return False


def nvml_status() -> Dict[str, Any]:
    """Report whether NVML is usable and why, without raising."""
    ok = _ensure_init()
    return {"available": ok, "error": None if ok else _init_error}


def _safe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        logger.debug("NVML call %s failed: %s", getattr(fn, "__name__", fn), exc)
        return None


def list_gpus() -> List[Dict[str, Any]]:
    """
    Return a list of dictionaries, one per detected NVIDIA GPU, with whatever
    fields NVML could read. Unsupported fields are None. Returns an empty
    list if NVML is unavailable or no NVIDIA GPU is detected.
    """
    if not _ensure_init():
        return []

    gpus: List[Dict[str, Any]] = []
    device_count = _safe(pynvml.nvmlDeviceGetCount) or 0

    for i in range(device_count):
        handle = _safe(pynvml.nvmlDeviceGetHandleByIndex, i)
        if handle is None:
            continue

        name = _safe(pynvml.nvmlDeviceGetName, handle)
        if isinstance(name, bytes):
            name = name.decode(errors="replace")

        mem = _safe(pynvml.nvmlDeviceGetMemoryInfo, handle)
        util = _safe(pynvml.nvmlDeviceGetUtilizationRates, handle)
        temp = _safe(
            pynvml.nvmlDeviceGetTemperature, handle, pynvml.NVML_TEMPERATURE_GPU
        )
        power_mw = _safe(pynvml.nvmlDeviceGetPowerUsage, handle)
        power_limit_mw = _safe(pynvml.nvmlDeviceGetEnforcedPowerLimit, handle)
        clock_graphics = _safe(
            pynvml.nvmlDeviceGetClockInfo, handle, pynvml.NVML_CLOCK_GRAPHICS
        )
        clock_mem = _safe(pynvml.nvmlDeviceGetClockInfo, handle, pynvml.NVML_CLOCK_MEM)
        fan_speed_pct = _safe(pynvml.nvmlDeviceGetFanSpeed, handle)

        gpus.append(
            {
                "index": i,
                "name": name,
                "source": "NVIDIA NVML",
                "vram_total_mb": round(mem.total / (1024 ** 2), 1) if mem else None,
                "vram_used_mb": round(mem.used / (1024 ** 2), 1) if mem else None,
                "vram_free_mb": round(mem.free / (1024 ** 2), 1) if mem else None,
                "gpu_memory_type": "dedicated" if mem else None,
                "gpu_memory_total_mb": round(mem.total / (1024 ** 2), 1) if mem else None,
                "gpu_memory_used_mb": round(mem.used / (1024 ** 2), 1) if mem else None,
                "gpu_memory_free_mb": round(mem.free / (1024 ** 2), 1) if mem else None,
                "gpu_utilization_pct": util.gpu if util else None,
                "vram_utilization_pct": util.memory if util else None,
                "gpu_memory_utilization_pct": util.memory if util else None,
                "temperature_c": temp,
                "power_draw_w": round(power_mw / 1000, 1) if power_mw is not None else None,
                "power_limit_w": round(power_limit_mw / 1000, 1)
                if power_limit_mw is not None
                else None,
                "clock_graphics_mhz": clock_graphics,
                "clock_memory_mhz": clock_mem,
                # NVML fan speed is a percentage, not RPM. Unsupported is None.
                "fan_speed_pct": fan_speed_pct,
            }
        )

    return gpus

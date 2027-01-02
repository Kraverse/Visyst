"""Read-only Windows GPU telemetry using built-in Performance Counters.

GPU Engine counters provide utilization; GPU Adapter Memory counters provide
shared-memory usage/limit for integrated GPUs. This is a fallback, not a
temperature provider. Results are cached to avoid launching PowerShell every
telemetry tick.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Any] = {"available": False, "gpus": [], "error": "Not sampled yet"}
_CACHE_AT = 0.0
_SUCCESS_TTL_SECONDS = 10.0
_FAILURE_TTL_SECONDS = 15.0
_MIB = 1024.0 * 1024.0
_LUID_RE = re.compile(r"luid_(0x[0-9a-f]+_0x[0-9a-f]+)(?:_phys_(\d+))?", re.IGNORECASE)
_ENGINE_RE = re.compile(r"(?:eng|engtype)_([^_)]+)", re.IGNORECASE)

_POWERSHELL_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$records = @()
$queries = @(
  @{ Kind = 'engine'; Path = '\GPU Engine(*)\Utilization Percentage' },
  @{ Kind = 'shared_usage'; Path = '\GPU Adapter Memory(*)\Shared Usage' },
  @{ Kind = 'dedicated_usage'; Path = '\GPU Adapter Memory(*)\Dedicated Usage' },
  @{ Kind = 'committed'; Path = '\GPU Adapter Memory(*)\Total Committed' }
)
foreach ($query in $queries) {
  try {
    $set = Get-Counter -Counter $query.Path -ErrorAction Stop
    foreach ($sample in $set.CounterSamples) {
      $records += [pscustomobject]@{
        Kind = $query.Kind
        Path = [string]$sample.Path
        Value = [double]$sample.CookedValue
      }
    }
  } catch {
    # Some driver versions expose only a subset of GPU counter categories.
  }
}
ConvertTo-Json -InputObject @($records) -Compress -Depth 3
"""


def _finite_number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _adapter_key(path: str) -> Optional[str]:
    match = _LUID_RE.search(path or "")
    return match.group(1).lower() if match else None


def normalize_counter_samples(samples: Any) -> Dict[str, Any]:
    """Normalize raw PowerShell samples into per-adapter GPU metrics."""
    if isinstance(samples, dict):
        samples = [samples]
    if not isinstance(samples, list):
        samples = []

    adapters: Dict[str, Dict[str, Any]] = {}
    seen: set[tuple[str, str]] = set()

    for sample in samples:
        if not isinstance(sample, dict):
            continue
        path = str(sample.get("Path") or sample.get("path") or "")
        kind = str(sample.get("Kind") or sample.get("kind") or "").lower()
        value = _finite_number(sample.get("Value", sample.get("value")))
        adapter = _adapter_key(path)
        if adapter is None or value is None or value < 0:
            continue

        identity = (kind, path.casefold())
        if identity in seen:
            continue
        seen.add(identity)

        row = adapters.setdefault(adapter, {
            "adapter_id": adapter,
            "name": "Windows GPU",
            "source": "Windows GPU Performance Counters",
            "gpu_utilization_pct": None,
            "gpu_memory_type": None,
            "gpu_memory_total_mb": None,
            "gpu_memory_used_mb": None,
            "gpu_memory_free_mb": None,
            "gpu_memory_utilization_pct": None,
            "gpu_memory_shared_used_mb": None,
            "gpu_memory_dedicated_used_mb": None,
            "_engine_totals": {},
        })

        if kind == "engine":
            engine_match = _ENGINE_RE.search(path)
            engine = engine_match.group(1).lower() if engine_match else "unknown"
            totals = row["_engine_totals"]
            totals[engine] = totals.get(engine, 0.0) + value
        elif kind == "shared_usage":
            row["gpu_memory_shared_used_mb"] = value / _MIB
        elif kind == "dedicated_usage":
            row["gpu_memory_dedicated_used_mb"] = value / _MIB
        elif kind == "committed":
            row["gpu_memory_used_mb"] = value / _MIB

    output: List[Dict[str, Any]] = []
    for row in adapters.values():
        engine_totals = row.pop("_engine_totals", {})
        if engine_totals:
            # Windows represents overall GPU load using its busiest engine.
            measured = max(engine_totals.values())
            row["gpu_utilization_pct"] = round(min(max(measured, 0.0), 100.0), 1)

        committed = row.get("gpu_memory_used_mb")
        shared = row.get("gpu_memory_shared_used_mb")
        dedicated = row.get("gpu_memory_dedicated_used_mb")
        if committed is None:
            if shared is not None and dedicated is not None:
                committed = shared + dedicated
            elif shared is not None:
                committed = shared
            elif dedicated is not None:
                committed = dedicated
        row["gpu_memory_used_mb"] = committed

        if shared is not None and (dedicated is None or dedicated == 0):
            row["gpu_memory_type"] = "shared"
        elif shared is not None and dedicated is not None and dedicated > 0:
            row["gpu_memory_type"] = "mixed"
        elif dedicated is not None:
            row["gpu_memory_type"] = "dedicated"

        if row.get("gpu_utilization_pct") is not None or row.get("gpu_memory_used_mb") is not None:
            row["windows_gpu_counters_available"] = True
            row["index"] = len(output)
            output.append(row)

    return {
        "available": bool(output),
        "gpus": output,
        "error": None if output else "Windows GPU counters did not expose engine or shared-memory samples.",
    }


def _sample_windows_counters() -> Dict[str, Any]:
    if os.name != "nt":
        return {"available": False, "gpus": [], "error": "Windows GPU counters are only available on Windows."}

    executable = shutil.which("powershell.exe")
    if not executable:
        return {"available": False, "gpus": [], "error": "Windows PowerShell was not found."}

    try:
        completed = subprocess.run(
            [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _POWERSHELL_SCRIPT],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.0,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"available": False, "gpus": [], "error": "Windows GPU counter query timed out."}
    except OSError as exc:
        return {"available": False, "gpus": [], "error": f"Could not start Windows GPU counter query: {exc}"}

    if completed.returncode != 0:
        message = (completed.stderr or "").strip()
        return {"available": False, "gpus": [], "error": message[:240] or "Windows GPU counter query failed."}

    output = (completed.stdout or "").strip()
    if not output:
        return {"available": False, "gpus": [], "error": "Windows GPU counters returned no samples."}
    try:
        samples = json.loads(output)
    except json.JSONDecodeError:
        return {"available": False, "gpus": [], "error": "Windows GPU counter output was not valid JSON."}
    return normalize_counter_samples(samples)


def collect_metrics(force: bool = False) -> Dict[str, Any]:
    """Return cached counter values so PowerShell is not launched every tick."""
    global _CACHE, _CACHE_AT
    with _CACHE_LOCK:
        now = time.monotonic()
        ttl = _SUCCESS_TTL_SECONDS if _CACHE.get("available") else _FAILURE_TTL_SECONDS
        if not force and _CACHE_AT and now - _CACHE_AT < ttl:
            return copy.deepcopy(_CACHE)
        _CACHE = _sample_windows_counters()
        _CACHE_AT = time.monotonic()
        return copy.deepcopy(_CACHE)

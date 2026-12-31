"""
lhm_client.py — read-only HTTP client for LibreHardwareMonitor (LHM).

LibreHardwareMonitor (https://github.com/LibreHardwareMonitor/LibreHardwareMonitor)
can expose a local web server that serves a JSON tree of every sensor it finds
(temperatures, fan RPM, clocks, voltages, power, etc.), typically at
http://localhost:8085/data.json once "Remote Web Server" is enabled in
LHM's Options menu.

This module ONLY reads that JSON tree over HTTP GET. It never calls any
control/write endpoint and never changes a fan curve or any other setting.
If LHM is not running, not installed, or the web server isn't enabled,
every call here fails fast and the caller is expected to treat the data
as unavailable (null), never fabricate values.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger("visyst.lhm")

try:
    import requests
except ImportError:  # requests not installed
    requests = None  # type: ignore


DEFAULT_LHM_URL = "http://localhost:8085/data.json"
DEFAULT_TIMEOUT_SECONDS = 1.5


class LHMUnavailable(Exception):
    """Raised when LibreHardwareMonitor's web server cannot be reached or parsed."""


def _flatten(node: Dict[str, Any], path: List[str], out: List[Dict[str, Any]]) -> None:
    """
    LHM's data.json is a recursive tree of {Text, Children, SensorId?, Value?, Min?, Max?}.
    Leaf nodes (no Children, or empty Children) with a "Value" are the actual sensor readings.
    We flatten it into a list of {path, name, value, sensor_id} entries.
    """
    name = node.get("Text", "")
    children = node.get("Children") or []
    current_path = path + [name] if name else path

    if children:
        for child in children:
            _flatten(child, current_path, out)
    else:
        # Leaf node. LHM leaves typically have "Value" like "45.0 °C" or "1234 RPM".
        if "Value" in node and node.get("Value") not in (None, "", "-"):
            out.append(
                {
                    "path": "/".join(current_path),
                    "name": name,
                    "value_raw": node.get("Value"),
                    "min_raw": node.get("Min"),
                    "max_raw": node.get("Max"),
                    "sensor_id": node.get("SensorId"),
                    "sensor_type": node.get("Type") or node.get("SensorType"),
                }
            )


def fetch_sensors(
    url: str = DEFAULT_LHM_URL, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> List[Dict[str, Any]]:
    """
    Fetch and flatten all sensors currently reported by LibreHardwareMonitor.

    Returns a list of leaf sensor dicts. Raises LHMUnavailable on any failure
    (connection refused, timeout, bad JSON, etc.) — callers must catch this
    and fall back to null, never invent a value.
    """
    if requests is None:
        raise LHMUnavailable("The 'requests' package is not installed")

    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        tree = resp.json()
    except Exception as exc:  # noqa: BLE001 - we deliberately catch everything here
        raise LHMUnavailable(f"Could not reach LibreHardwareMonitor at {url}: {exc}") from exc

    flattened: List[Dict[str, Any]] = []
    try:
        _flatten(tree, [], flattened)
    except Exception as exc:  # noqa: BLE001
        raise LHMUnavailable(f"Could not parse LibreHardwareMonitor response: {exc}") from exc

    return flattened


def is_available(url: str = DEFAULT_LHM_URL, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> bool:
    try:
        fetch_sensors(url=url, timeout=timeout)
        return True
    except LHMUnavailable:
        return False


def find_by_keyword(
    sensors: List[Dict[str, Any]], keywords: List[str]
) -> List[Dict[str, Any]]:
    """Case-insensitive filter of flattened sensors whose path/name contains any keyword."""
    out = []
    lowered = [k.lower() for k in keywords]
    for s in sensors:
        haystack = f"{s.get('path','')} {s.get('name','')}".lower()
        if any(k in haystack for k in lowered):
            out.append(s)
    return out

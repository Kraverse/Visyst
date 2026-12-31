"""Tests for the Phase 3 local telemetry HTTP and WebSocket API."""
import os
import sys
import time

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402


def _fake_tick(*, prev_net_sample, lhm_url, use_lhm, top_n,
               prev_disk_sample=None, latency_result=None):
    sequence = int(time.monotonic() * 1000) % 100000
    tick = {
        "timestamp": "2026-12-31T00:00:00+00:00",
        "cpu": {"total_usage_pct": 12.5},
        "ram": {"used_pct": 55.0},
        "gpu": [{"name": "Test GPU", "gpu_utilization_pct": 3.0}],
        "temperatures_c": {"cpu_package": 48.0},
        "network": {"throughput": {"download_kbps": 1.25, "upload_kbps": 0.5}},
        "sources": {"lhm_available": use_lhm, "lhm_gpu_count": 1 if use_lhm else 0},
        "sequence": sequence,
    }
    return tick, {"bytes_sent": sequence, "bytes_recv": sequence, "timestamp": time.monotonic()}, None


def test_health_and_latest_telemetry(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    app = server.create_app(interval_seconds=0.02, use_lhm=False)

    with TestClient(app) as client:
        deadline = time.monotonic() + 2
        response = client.get("/api/telemetry")
        while response.status_code == 503 and time.monotonic() < deadline:
            time.sleep(0.01)
            response = client.get("/api/telemetry")

        assert response.status_code == 200
        payload = response.json()
        assert payload["cpu"]["total_usage_pct"] == 12.5
        assert payload["gpu"][0]["name"] == "Test GPU"

        health = client.get("/health").json()
        assert health["status"] == "ok"
        assert health["telemetry_available"] is True
        assert health["lhm_available"] is False


def test_websocket_streams_latest_and_new_ticks(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    app = server.create_app(interval_seconds=0.02, use_lhm=False)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/telemetry") as websocket:
            first = websocket.receive_json()
            second = websocket.receive_json()
            assert first["cpu"]["total_usage_pct"] == 12.5
            assert second["cpu"]["total_usage_pct"] == 12.5
            assert first["sequence"] != second["sequence"]


def test_create_app_rejects_invalid_sampling_interval():
    try:
        server.create_app(interval_seconds=0)
    except ValueError as exc:
        assert "greater than zero" in str(exc)
    else:
        raise AssertionError("Expected invalid interval to be rejected")

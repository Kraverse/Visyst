"""Tests for the Phase 3 local telemetry HTTP and WebSocket API."""
import os
import sys
import time

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402


def _fake_tick(*, prev_net_sample, lhm_url, use_lhm, top_n,
               prev_disk_sample=None, latency_result=None, top_processes_snapshot=None):
    sequence = int(time.monotonic() * 1000) % 100000
    tick = {
        "timestamp": "2026-12-31T00:00:00+00:00",
        "cpu": {"total_usage_pct": 12.5},
        "ram": {"used_pct": 55.0},
        "gpu": [{"name": "Test GPU", "gpu_utilization_pct": 3.0}],
        "temperatures_c": {"cpu_package": 48.0},
        "network": {
            "throughput": {"download_kbps": 1.25, "upload_kbps": 0.5},
            "latency": latency_result or {
                "host": None, "port": None, "method": None, "latency_ms": None
            },
        },
        "top_processes": top_processes_snapshot if top_processes_snapshot is not None else [],
        "sources": {"lhm_available": use_lhm, "lhm_gpu_count": 1 if use_lhm else 0},
        "sequence": sequence,
    }
    return tick, {"bytes_sent": sequence, "bytes_recv": sequence, "timestamp": time.monotonic()}, None


def test_health_and_latest_telemetry(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    monkeypatch.setattr(
        server.collectors, "measure_tcp_connect_latency",
        lambda **kwargs: {
            "host": kwargs["host"], "port": kwargs["port"],
            "method": "tcp_connect", "latency_ms": 14.2,
        },
    )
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
        assert payload["network"]["latency"]["latency_ms"] == 14.2

        health = client.get("/health").json()
        assert health["status"] == "ok"
        assert health["telemetry_available"] is True
        assert health["lhm_available"] is False


def test_websocket_streams_latest_and_new_ticks(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    monkeypatch.setattr(
        server.collectors, "measure_tcp_connect_latency",
        lambda **kwargs: {
            "host": kwargs["host"], "port": kwargs["port"],
            "method": "tcp_connect", "latency_ms": 12.0,
        },
    )
    app = server.create_app(interval_seconds=0.02, use_lhm=False)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/telemetry") as websocket:
            first = websocket.receive_json()
            second = websocket.receive_json()
            # A sampler tick can race with subscription and duplicate the
            # initial snapshot in the one-slot queue. Ignore duplicates until
            # the next genuinely new sample arrives.
            deadline = time.monotonic() + 1.0
            while second["sequence"] == first["sequence"] and time.monotonic() < deadline:
                second = websocket.receive_json()
            assert first["cpu"]["total_usage_pct"] == 12.5
            assert second["cpu"]["total_usage_pct"] == 12.5
            assert second["sequence"] != first["sequence"]


def test_latency_probe_runs_once_per_configured_interval(monkeypatch):
    calls = []

    def fake_latency_probe(**kwargs):
        calls.append(time.monotonic())
        return {
            "host": kwargs["host"],
            "port": kwargs["port"],
            "method": "tcp_connect",
            "latency_ms": 18.5,
        }

    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    monkeypatch.setattr(server.collectors, "measure_tcp_connect_latency", fake_latency_probe)
    app = server.create_app(
        interval_seconds=0.02,
        latency_interval_seconds=30.0,
        use_lhm=False,
    )

    with TestClient(app) as client:
        deadline = time.monotonic() + 2
        response = client.get("/api/telemetry")
        while response.status_code == 503 and time.monotonic() < deadline:
            time.sleep(0.01)
            response = client.get("/api/telemetry")

        time.sleep(0.08)
        latest = client.get("/api/telemetry").json()
        assert latest["network"]["latency"]["latency_ms"] == 18.5
        assert len(calls) == 1


def test_create_app_rejects_invalid_sampling_interval():
    try:
        server.create_app(interval_seconds=0)
    except ValueError as exc:
        assert "greater than zero" in str(exc)
    else:
        raise AssertionError("Expected invalid interval to be rejected")


def test_create_app_rejects_invalid_latency_interval():
    try:
        server.create_app(latency_interval_seconds=0)
    except ValueError as exc:
        assert "greater than zero" in str(exc)
    else:
        raise AssertionError("Expected invalid latency interval to be rejected")



def test_telemetry_includes_live_intelligence_snapshot(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    monkeypatch.setattr(
        server.collectors, "measure_tcp_connect_latency",
        lambda **kwargs: {
            "host": kwargs["host"], "port": kwargs["port"],
            "method": "tcp_connect", "latency_ms": 11.0,
        },
    )
    app = server.create_app(interval_seconds=0.02, use_lhm=False)

    with TestClient(app) as client:
        deadline = time.monotonic() + 2
        response = client.get("/api/telemetry")
        while response.status_code == 503 and time.monotonic() < deadline:
            time.sleep(0.01)
            response = client.get("/api/telemetry")
        assert response.status_code == 200
        intelligence = response.json()["intelligence"]
        assert intelligence["overall_status"] == "healthy"
        assert intelligence["active_issue_count"] == 0
        assert intelligence["issues"] == []
        assert intelligence["process_analysis"]["sampled_process_count"] == 0



def test_ai_status_and_chat_endpoint_use_latest_telemetry(monkeypatch):
    class FakeAssistant:
        is_configured = True
        model = "test-model"

        async def chat(self, message, history, telemetry):
            assert message == "Explain the current memory reading"
            assert telemetry["ram"]["used_pct"] == 55.0
            assert history == []
            return {
                "answer": "RAM usage is 55% in the latest sample.",
                "model": self.model,
                "tools_used": ["get_current_metrics"],
            }

    monkeypatch.setattr(server.ai_assistant, "GroqAssistant", lambda **kwargs: FakeAssistant())
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    monkeypatch.setattr(
        server.collectors, "measure_tcp_connect_latency",
        lambda **kwargs: {
            "host": kwargs["host"], "port": kwargs["port"],
            "method": "tcp_connect", "latency_ms": 9.0,
        },
    )
    app = server.create_app(interval_seconds=0.02, use_lhm=False, groq_api_key="test-key")

    with TestClient(app) as client:
        deadline = time.monotonic() + 2
        response = client.get("/api/telemetry")
        while response.status_code == 503 and time.monotonic() < deadline:
            time.sleep(0.01)
            response = client.get("/api/telemetry")
        assert response.status_code == 200
        status = client.get("/api/ai/status")
        assert status.status_code == 200
        assert status.json()["configured"] is True
        chat = client.post("/api/ai/chat", json={"message": "Explain the current memory reading"})
        assert chat.status_code == 200
        assert chat.json()["answer"].startswith("RAM usage is 55%")
        assert chat.json()["tools_used"] == ["get_current_metrics"]


def test_ai_chat_fails_clearly_when_groq_key_is_missing(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    app = server.create_app(interval_seconds=0.02, use_lhm=False, groq_api_key="")

    with TestClient(app) as client:
        status = client.get("/api/ai/status")
        assert status.status_code == 200
        assert status.json()["configured"] is False
        response = client.post("/api/ai/chat", json={"message": "How is my PC?"})
        assert response.status_code == 503
        assert "GROQ_API_KEY" in response.json()["detail"]



def test_optimization_mutations_require_explicit_local_approval_header(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    app = server.create_app(
        interval_seconds=0.02,
        use_lhm=False,
        optimization_manager=server.optimization.OptimizationManager(is_windows=False),
    )

    with TestClient(app) as client:
        status = client.get("/api/optimization/status")
        assert status.status_code == 200
        assert status.json()["approval_required"] is True
        assert status.json()["supported"] is False

        response = client.post(
            "/api/optimization/proposals",
            json={"pid": 1234, "action": "request_close"},
        )
        assert response.status_code == 403
        assert "explicit-approval" in response.json()["detail"]


def test_optimization_api_reports_unsupported_actions_on_non_windows(monkeypatch):
    monkeypatch.setattr(server.monitor_agent, "build_tick", _fake_tick)
    app = server.create_app(
        interval_seconds=0.02,
        use_lhm=False,
        optimization_manager=server.optimization.OptimizationManager(is_windows=False),
    )

    with TestClient(app) as client:
        deadline = time.monotonic() + 2
        while client.get("/api/telemetry").status_code == 503 and time.monotonic() < deadline:
            time.sleep(0.01)
        response = client.post(
            "/api/optimization/proposals",
            headers={"X-Visyst-Local-Action": server.optimization.APPROVAL_HEADER_VALUE},
            json={"pid": 1234, "action": "request_close"},
        )
        assert response.status_code == 501
        assert "only on Windows" in response.json()["detail"]

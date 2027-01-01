"""Phase 7 regression tests: persisted history, verification and scan cadence."""
import os
import sys
import time

import psutil
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import monitor_agent  # noqa: E402
import server  # noqa: E402
from optimization import (  # noqa: E402
    NORMAL_PRIORITY_CLASS,
    OptimizationManager,
    VERIFICATION_DELAY_SECONDS,
)


class FakeProcess:
    def __init__(self):
        self.pid = 1234
        self.priority = NORMAL_PRIORITY_CLASS
        self.created = 123.0
        self.running = True

    def name(self): return "editor.exe"
    def username(self): return "katke"
    def create_time(self): return self.created
    def is_running(self): return self.running
    def nice(self, value=None):
        if value is not None:
            self.priority = int(value)
        return self.priority


def _manager(db_path, proc, now):
    return OptimizationManager(
        is_windows=True,
        process_factory=lambda pid: proc if pid == 1234 else (_ for _ in ()).throw(psutil.NoSuchProcess(pid)),
        current_pid=999,
        current_user="katke",
        clock=lambda: now[0],
        history_db_path=str(db_path),
    )


def test_action_history_and_before_after_evidence_survive_restart(tmp_path):
    db_path = tmp_path / "visyst-actions.sqlite3"
    now = [1000.0]
    proc = FakeProcess()
    manager = _manager(db_path, proc, now)
    proposal = manager.create_proposal(
        pid=1234,
        action="lower_priority",
        sampled_processes=[{"pid": 1234, "name": "editor.exe", "cpu_pct": 20, "memory_mb": 500}],
        baseline_metrics={"cpu_pct": 38.0, "ram_used_pct": 82.0, "cpu_temp_c": 72.0},
    )
    action = manager.approve(proposal["proposal_id"])

    restarted = _manager(db_path, proc, now)
    assert restarted.list_history()[0]["action_id"] == action["action_id"]
    now[0] += VERIFICATION_DELAY_SECONDS + 1
    assert restarted.record_verification_sample({
        "cpu_pct": 21.0, "ram_used_pct": 76.0, "cpu_temp_c": 65.0,
    }) == 1

    restored = restarted.restore_priority(action["action_id"])
    assert restored["status"] == "restored"
    final_record = _manager(db_path, proc, now).list_history()[0]
    assert final_record["verification_status"] == "complete"
    assert final_record["metric_changes"]["cpu_pct"] == -17.0
    assert final_record["metric_changes"]["ram_used_pct"] == -6.0
    assert final_record["status"] == "restored"


def test_verification_does_not_claim_causation(tmp_path):
    now = [50.0]
    proc = FakeProcess()
    manager = _manager(tmp_path / "history.sqlite3", proc, now)
    proposal = manager.create_proposal(
        pid=1234, action="lower_priority",
        sampled_processes=[{"pid": 1234, "name": "editor.exe"}],
        baseline_metrics={"cpu_pct": 30.0},
    )
    manager.approve(proposal["proposal_id"])
    now[0] += VERIFICATION_DELAY_SECONDS + 1
    manager.record_verification_sample({"cpu_pct": 15.0})
    record = manager.list_history()[0]
    assert "not proof" in record["verification_note"]


def test_cached_process_snapshot_skips_process_enumeration(monkeypatch):
    monkeypatch.setattr(
        monitor_agent.collectors, "get_top_processes",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("unexpected process scan")),
    )
    cached = [{"pid": 12, "name": "cached.exe", "cpu_pct": 1.0, "memory_mb": 2.0}]
    tick, _, _ = monitor_agent.build_tick(
        prev_net_sample=None, lhm_url="http://unused", use_lhm=False,
        top_n=8, top_processes_snapshot=cached,
    )
    assert tick["top_processes"] is cached


def test_server_process_scan_uses_configured_slower_cadence(monkeypatch):
    seen = []

    def fake_tick(*, prev_net_sample, lhm_url, use_lhm, top_n,
                  prev_disk_sample=None, latency_result=None, top_processes_snapshot=None):
        seen.append(top_processes_snapshot)
        processes = [{"pid": 88, "name": "sampled.exe"}] if top_processes_snapshot is None else top_processes_snapshot
        return ({
            "timestamp": "2027-01-01T00:00:00+00:00",
            "cpu": {"total_usage_pct": 10.0},
            "ram": {"used_pct": 50.0},
            "gpu": [],
            "temperatures_c": {},
            "top_processes": processes,
            "network": {"throughput": {}, "latency": latency_result or {}},
            "sources": {"lhm_available": False, "lhm_gpu_count": 0},
        }, None, None)

    monkeypatch.setattr(server.monitor_agent, "build_tick", fake_tick)
    app = server.create_app(
        interval_seconds=0.01,
        process_interval_seconds=0.05,
        use_lhm=False,
        optimization_manager=server.optimization.OptimizationManager(history_db_path=":memory:"),
    )
    with TestClient(app):
        time.sleep(0.14)

    assert len(seen) >= 5
    assert seen[0] is None
    assert any(item == [{"pid": 88, "name": "sampled.exe"}] for item in seen[1:])
    assert sum(item is None for item in seen) >= 2



def test_cooling_ui_does_not_advertise_inert_fan_controls():
    from pathlib import Path

    project_root = Path(__file__).resolve().parents[3]
    markup = (project_root / "src" / "renderer" / "index.html").read_text(encoding="utf-8")
    renderer = (project_root / "src" / "renderer" / "renderer.js").read_text(encoding="utf-8")

    assert 'id="tabFan">Cooling' in markup
    assert "Manual fan override" in markup
    assert 'id="coolingCpuTemp"' in markup
    assert "zone-slider" not in markup
    assert 'id="modeManual"' not in markup
    assert "renderCoolingStatus(tick)" in renderer

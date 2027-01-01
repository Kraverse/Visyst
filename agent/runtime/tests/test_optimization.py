import os
import sys

import psutil
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from optimization import (ABOVE_NORMAL_PRIORITY_CLASS, BELOW_NORMAL_PRIORITY_CLASS, NORMAL_PRIORITY_CLASS, OptimizationError, OptimizationManager)


class FakeProcess:
    def __init__(self, pid=1234, name="editor.exe", username="katke", priority=None):
        self.pid = pid
        self._name = name
        self._username = username
        self.priority = int(NORMAL_PRIORITY_CLASS if priority is None else priority)
        self.created = 1000.0
        self.running = True

    def name(self):
        return self._name

    def username(self):
        return self._username

    def create_time(self):
        return self.created

    def is_running(self):
        return self.running

    def nice(self, value=None):
        if value is not None:
            self.priority = int(value)
        return self.priority


def setup_manager(close_request=lambda pid: 1):
    proc = FakeProcess()
    manager = OptimizationManager(
        is_windows=True,
        process_factory=lambda pid: proc if pid == proc.pid else (_ for _ in ()).throw(psutil.NoSuchProcess(pid)),
        close_request=close_request,
        current_pid=999,
        current_user="katke",
        history_db_path=":memory:",
    )
    samples = [{"pid": 1234, "name": "editor.exe", "cpu_pct": 25, "memory_mb": 800}]
    return manager, proc, samples


def test_actions_are_disabled_off_windows():
    manager = OptimizationManager(is_windows=False)
    assert manager.supported_actions == []
    with pytest.raises(OptimizationError) as exc:
        manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=[])
    assert exc.value.status_code == 501


def test_proposal_does_not_change_process_before_approval():
    manager, proc, samples = setup_manager()
    old_priority = proc.priority
    proposal = manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=samples)
    assert proposal["status"] == "pending_approval"
    assert proc.priority == old_priority
    assert manager.list_history() == []


def test_lower_priority_requires_approval_then_is_restorable():
    manager, proc, samples = setup_manager()
    proposal = manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=samples)
    result = manager.approve(proposal["proposal_id"])
    assert proc.priority == int(BELOW_NORMAL_PRIORITY_CLASS)
    assert result["status"] == "applied"
    assert result["restorable"] is True
    restored = manager.restore_priority(result["action_id"])
    assert proc.priority == int(NORMAL_PRIORITY_CLASS)
    assert restored["status"] == "restored"
    assert restored["restorable"] is False


def test_process_close_only_sends_window_close_request_no_force_kill():
    calls = []
    manager, proc, samples = setup_manager(lambda pid: calls.append(pid) or 1)
    proposal = manager.create_proposal(pid=1234, action="request_close", sampled_processes=samples)
    assert proc.running is True
    result = manager.approve(proposal["proposal_id"])
    assert calls == [1234]
    assert result["status"] == "close_requested"
    assert "will not force-close" in result["message"]


def test_proposal_can_be_cancelled_and_can_only_be_approved_once():
    manager, _, samples = setup_manager()
    cancelled = manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=samples)
    manager.cancel(cancelled["proposal_id"])
    with pytest.raises(OptimizationError):
        manager.approve(cancelled["proposal_id"])
    proposal = manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=samples)
    manager.approve(proposal["proposal_id"])
    with pytest.raises(OptimizationError):
        manager.approve(proposal["proposal_id"])


def test_expired_proposal_cannot_be_approved():
    current = [100.0]
    manager, _, samples = setup_manager()
    manager.clock = lambda: current[0]
    proposal = manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=samples)
    current[0] += 121
    with pytest.raises(OptimizationError) as exc:
        manager.approve(proposal["proposal_id"])
    assert exc.value.status_code == 410


def test_protected_or_unowned_process_is_rejected():
    manager, proc, samples = setup_manager()
    proc._name = "services.exe"
    with pytest.raises(OptimizationError):
        manager.create_proposal(pid=1234, action="request_close", sampled_processes=samples)
    proc._name = "editor.exe"
    proc._username = "SYSTEM"
    with pytest.raises(OptimizationError):
        manager.create_proposal(pid=1234, action="request_close", sampled_processes=samples)


def test_pid_not_in_latest_sample_is_rejected():
    manager, _, samples = setup_manager()
    with pytest.raises(OptimizationError):
        manager.create_proposal(pid=9876, action="request_close", sampled_processes=samples)


def test_pid_reuse_is_detected_before_approval():
    manager, proc, samples = setup_manager()
    proposal = manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=samples)
    proc.created = 2000.0
    with pytest.raises(OptimizationError) as exc:
        manager.approve(proposal["proposal_id"])
    assert exc.value.status_code == 409



def test_memory_compression_and_wmi_provider_are_protected():
    manager, proc, samples = setup_manager()
    for protected_name in ("MemCompression", "WmiPrvSE.exe"):
        proc._name = protected_name
        samples[0]["name"] = protected_name
        with pytest.raises(OptimizationError):
            manager.create_proposal(pid=1234, action="lower_priority", sampled_processes=samples)

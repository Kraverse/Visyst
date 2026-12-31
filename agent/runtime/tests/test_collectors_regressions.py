"""Regression tests for collector behavior discovered on Windows hardware."""

from contextlib import nullcontext
from types import SimpleNamespace

import collectors


class FakeProcess:
    def __init__(self, pid, name, cpu, rss):
        self.pid = pid
        self.info = {"pid": pid, "name": name}
        self._cpu = cpu
        self._rss = rss

    def oneshot(self):
        return nullcontext()

    def cpu_percent(self, interval=None):
        return self._cpu

    def memory_info(self):
        return SimpleNamespace(rss=self._rss)


def test_top_processes_excludes_windows_system_idle_process(monkeypatch):
    idle = FakeProcess(0, "System Idle Process", 685.9, 1024)
    app = FakeProcess(4242, "python.exe", 28.5, 50 * 1024 * 1024)

    def fake_process_iter(attrs):
        assert attrs == ["pid", "name"]  # no unused username enumeration
        return [idle, app]

    monkeypatch.setattr(collectors.psutil, "process_iter", fake_process_iter)

    results = collectors.get_top_processes(warnings=[], top_n=8)

    assert len(results) == 1
    assert results[0]["pid"] == 4242
    assert results[0]["name"] == "python.exe"
    assert results[0]["cpu_pct"] == 28.5

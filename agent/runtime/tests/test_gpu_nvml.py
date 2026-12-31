"""Regression tests for one-time NVML initialization."""
import logging

import gpu_nvml


class _FakePynvml:
    def __init__(self):
        self.init_calls = 0

    def nvmlInit(self):
        self.init_calls += 1
        raise OSError("NVML Shared Library Not Found")


def test_failed_nvml_initialization_is_cached(monkeypatch, caplog):
    fake = _FakePynvml()
    monkeypatch.setattr(gpu_nvml, "pynvml", fake)
    monkeypatch.setattr(gpu_nvml, "_initialized", False)
    monkeypatch.setattr(gpu_nvml, "_init_attempted", False)
    monkeypatch.setattr(gpu_nvml, "_init_error", None)

    with caplog.at_level(logging.INFO, logger="visyst.nvml"):
        first_status = gpu_nvml.nvml_status()
        assert gpu_nvml.list_gpus() == []
        second_status = gpu_nvml.nvml_status()
        assert gpu_nvml.list_gpus() == []

    assert first_status["available"] is False
    assert second_status["available"] is False
    assert "NVML Shared Library Not Found" in first_status["error"]
    assert fake.init_calls == 1
    assert sum("NVML unavailable" in record.message for record in caplog.records) == 1


def test_successful_nvml_initialization_is_cached(monkeypatch):
    class WorkingPynvml:
        def __init__(self):
            self.init_calls = 0

        def nvmlInit(self):
            self.init_calls += 1

    fake = WorkingPynvml()
    monkeypatch.setattr(gpu_nvml, "pynvml", fake)
    monkeypatch.setattr(gpu_nvml, "_initialized", False)
    monkeypatch.setattr(gpu_nvml, "_init_attempted", False)
    monkeypatch.setattr(gpu_nvml, "_init_error", None)

    assert gpu_nvml.nvml_status()["available"] is True
    assert gpu_nvml.nvml_status()["available"] is True
    assert fake.init_calls == 1

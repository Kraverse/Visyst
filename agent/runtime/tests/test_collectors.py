"""Core unit tests for metric parsing and throughput calculations."""

import collectors


def test_number_and_unit_parses_decimal_and_unit():
    assert collectors._number_and_unit("4.6 %") == (4.6, "%")
    assert collectors._number_and_unit("0,25 GHz") == (0.25, "ghz")


def test_number_and_unit_parses_thousands_separator():
    assert collectors._number_and_unit("3,966.3 MB") == (3966.3, "mb")


def test_network_throughput_uses_counter_deltas():
    previous = {"bytes_sent": 1024, "bytes_recv": 2048, "timestamp": 10.0}
    current = {"bytes_sent": 3072, "bytes_recv": 6144, "timestamp": 12.0}

    result = collectors.compute_throughput(previous, current)

    assert result["download_kbps"] == 2.0
    assert result["upload_kbps"] == 1.0
    assert result["interval_s"] == 2.0


def test_disk_throughput_clamps_counter_resets_to_zero():
    previous = {"read_bytes": 4096, "write_bytes": 4096, "timestamp": 10.0}
    current = {"read_bytes": 1024, "write_bytes": 8192, "timestamp": 12.0}

    result = collectors.compute_disk_throughput(previous, current)

    assert result["read_kbps"] == 0
    assert result["write_kbps"] == 2.0


def test_throughput_rejects_non_positive_intervals():
    sample = {"bytes_sent": 1, "bytes_recv": 1, "timestamp": 10.0}

    result = collectors.compute_throughput(sample, sample)

    assert result["download_kbps"] is None
    assert result["upload_kbps"] is None
    assert result["interval_s"] is None

import sysinfo


def test_clock_offset_server_ahead():
    times = iter([1000.0, 1000.2])  # 요청 보낸 시각, 받은 시각 → 가운데 1000.1
    header = "Thu, 01 Jan 1970 00:16:42 GMT"  # 1002초 (+0.5초 보정 → 1002.5)
    offset = sysinfo.clock_offset_ms(fetch=lambda url: header, now=lambda: next(times))
    assert offset == 2400


def test_clock_offset_fails_quietly():
    def broken(url):
        raise OSError("network")

    assert sysinfo.clock_offset_ms(fetch=broken) is None


def test_cpu_and_memory_none_off_windows(monkeypatch):
    monkeypatch.setattr(sysinfo.sys, "platform", "linux")
    assert sysinfo.CpuMeter().percent() is None
    assert sysinfo.bot_memory_mb() is None

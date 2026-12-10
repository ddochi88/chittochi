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


def ntp_reply(server_receive, server_send):
    import struct
    def pack(t):
        t += sysinfo.NTP_EPOCH
        return struct.pack("!II", int(t), int((t % 1) * 2**32))
    data = bytearray(48)
    data[1] = 2  # stratum
    data[32:40], data[40:48] = pack(server_receive), pack(server_send)
    return bytes(data)


def test_ntp_offset_subtracts_round_trip():
    # PC 1000.0초에 보내고 1000.2초에 받음, 서버는 1001.6에 받아 1001.6에 보냄 → 서버가 1.5초 빠름
    times = iter([1000.0, 1000.2])
    reply = ntp_reply(1001.6, 1001.6)
    offset = sysinfo.ntp_offset_ms("x", now=lambda: next(times), connect=lambda h: (lambda b: None, lambda: reply))
    assert offset == 1500


def test_ntp_kiss_of_death_and_errors_are_none():
    dead = bytes(48)  # stratum 0
    assert sysinfo.ntp_offset_ms("x", connect=lambda h: (lambda b: None, lambda: dead)) is None

    def broken(host):
        raise OSError("blocked")
    assert sysinfo.ntp_offset_ms("x", connect=broken) is None


def test_measure_falls_back_to_naver():
    assert sysinfo.measure_offset_ms(servers=("a", "b"), ntp=lambda h: None, http=lambda: -300) == (-300, "naver.com")
    assert sysinfo.measure_offset_ms(servers=("a",), ntp=lambda h: 42, http=lambda: 0) == (42, "a")
    assert sysinfo.measure_offset_ms(servers=(), ntp=lambda h: None, http=lambda: None) == (None, "")

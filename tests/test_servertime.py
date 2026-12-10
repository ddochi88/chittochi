from datetime import datetime

import servertime


def test_offset_moves_clock_and_bad_values_are_ignored():
    servertime.reset()
    assert not servertime.synced() and servertime.offset_ms() == 0
    assert servertime.set_offset_ms(1500)
    assert servertime.synced() and servertime.offset_ms() == 1500
    gap = (servertime.now() - datetime.now()).total_seconds()
    assert 1.4 < gap < 1.6
    assert not servertime.set_offset_ms(None)
    assert not servertime.set_offset_ms(10 * 3600 * 1000)  # 10시간 차이는 잘못 잰 것
    assert servertime.offset_ms() == 1500
    servertime.reset()

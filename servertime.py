"""서버 기준 시각

PC 시계는 조금씩 느려지거나 빨라집니다. sysinfo.measure_offset_ms()로 잰 '서버 - PC' 차이를
여기에 넣어 두면, 발매 시각 계산(집중 확인 시작)·Task 로그·화면 시계가 모두 서버 시각을 따릅니다.
차이를 아직 못 쟀으면 PC 시각 그대로입니다.
"""

import threading
import time
from datetime import datetime, timedelta

_lock = threading.Lock()
_offset_s = 0.0  # 서버 - PC (초). +면 PC가 느림
_measured_at = None  # 마지막으로 잰 시각 (time.monotonic)
MAX_OFFSET_S = 6 * 3600  # 이보다 큰 차이는 잘못 잰 것으로 보고 버립니다


def set_offset_ms(offset_ms) -> bool:
    """잰 차이(밀리초)를 적용합니다. None이거나 말이 안 되는 값이면 무시하고 False."""
    global _offset_s, _measured_at
    if offset_ms is None or abs(offset_ms) > MAX_OFFSET_S * 1000:
        return False
    with _lock:
        _offset_s = offset_ms / 1000
        _measured_at = time.monotonic()
    return True


def offset_ms() -> int:
    with _lock:
        return round(_offset_s * 1000)


def synced() -> bool:
    with _lock:
        return _measured_at is not None


def now() -> datetime:
    """서버 기준 지금 (datetime.now()와 같은 꼴, 시간대 없음)"""
    with _lock:
        offset = _offset_s
    return datetime.now() + timedelta(seconds=offset)


def timestamp() -> float:
    """서버 기준 time.time()"""
    with _lock:
        offset = _offset_s
    return time.time() + offset


def reset() -> None:
    """테스트용"""
    global _offset_s, _measured_at
    with _lock:
        _offset_s, _measured_at = 0.0, None

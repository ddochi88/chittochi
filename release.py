"""발매 예정시간 처리: 10분 전·1분 전 알림, 발매 시각 즉시 확인"""

import math
from datetime import datetime, timedelta

FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")
DISPLAY_FORMAT = "%Y-%m-%d %H:%M"
# (이름, 발매 몇 초 전) — 앞에서부터 시간 순서
REMINDERS = (("10m", 600), ("1m", 60), ("release", 0))
LATE = timedelta(minutes=10)  # 발매 후 이 시간이 지나 켜면 알림을 보내지 않습니다


def parse_release(text: str):
    """비어 있으면 None, 형식이 틀리면 ValueError."""
    text = (text or "").strip()
    if not text:
        return None
    for fmt in FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"발매 예정시간 형식 오류: {text}")


def format_release(release: datetime) -> str:
    fmt = DISPLAY_FORMAT if release.second == 0 else FORMATS[0]
    return release.strftime(fmt)


def reminder_time(release: datetime, key: str) -> datetime:
    return release - timedelta(seconds=dict(REMINDERS)[key])


def due_reminder(release: datetime, now: datetime, sent: set):
    """(지금 보낼 알림 이름 또는 None, 보낸 것으로 처리할 이름 목록)을 돌려줍니다.

    여러 알림 시각이 한꺼번에 지났으면 가장 늦은 것 하나만 보냅니다.
    (예: 발매 30초 전에 켜면 '10분 전'은 건너뛰고 '1분 전'만 보냄)
    """
    pending = [key for key, _ in REMINDERS if key not in sent]
    if now > release + LATE:
        return None, pending
    passed = [key for key in pending if now >= reminder_time(release, key)]
    return (passed[-1] if passed else None), passed


def next_time(release: datetime, sent: set):
    times = [reminder_time(release, key) for key, _ in REMINDERS if key not in sent]
    return min(times) if times else None


def time_left(release: datetime, now: datetime) -> str:
    seconds = (release - now).total_seconds()
    if seconds <= 0:
        return "발매 시각"
    return f"발매 약 {math.ceil(seconds / 60)}분 전"

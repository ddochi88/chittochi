from datetime import datetime, timedelta

import pytest

import release as rel

R = datetime(2026, 12, 1, 10, 0)


def test_parse_formats():
    assert rel.parse_release("") is None
    assert rel.parse_release("  ") is None
    assert rel.parse_release("2026-12-01 10:00") == R
    assert rel.parse_release("2026-12-01 10:00:30") == R.replace(second=30)
    assert rel.format_release(R) == "2026-12-01 10:00"
    assert rel.format_release(R.replace(second=30)) == "2026-12-01 10:00:30"


@pytest.mark.parametrize("bad", ["2026/12/01 10:00", "내일 10시", "2026-13-01 10:00"])
def test_parse_rejects_bad(bad):
    with pytest.raises(ValueError):
        rel.parse_release(bad)


def test_nothing_due_long_before():
    assert rel.due_reminder(R, R - timedelta(hours=1), set()) == (None, [])
    assert rel.next_time(R, set()) == R - timedelta(minutes=10)


def test_normal_sequence():
    sent = set()
    for now, expected in [
        (R - timedelta(minutes=10), "10m"),
        (R - timedelta(minutes=1), "1m"),
        (R, "release"),
    ]:
        key, passed = rel.due_reminder(R, now, sent)
        assert key == expected and passed == [expected]
        sent.update(passed)
    assert rel.next_time(R, sent) is None


def test_started_late_sends_only_latest():
    key, passed = rel.due_reminder(R, R - timedelta(seconds=30), set())
    assert key == "1m" and passed == ["10m", "1m"]


def test_started_just_after_release_triggers_check():
    key, passed = rel.due_reminder(R, R + timedelta(minutes=3), set())
    assert key == "release" and set(passed) == {"10m", "1m", "release"}


def test_started_long_after_release_sends_nothing():
    key, passed = rel.due_reminder(R, R + timedelta(hours=1), set())
    assert key is None and set(passed) == {"10m", "1m", "release"}


def test_time_left_text():
    assert rel.time_left(R, R - timedelta(minutes=10)) == "발매 약 10분 전"
    assert rel.time_left(R, R - timedelta(seconds=61)) == "발매 약 2분 전"
    assert rel.time_left(R, R - timedelta(seconds=59)) == "발매 약 1분 전"
    assert rel.time_left(R, R) == "발매 시각"

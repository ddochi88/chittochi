from datetime import datetime

from logbook import LogBook


def test_writes_daily_file(tmp_path):
    times = iter([datetime(2026, 11, 29, 23, 59, 59), datetime(2026, 11, 30, 0, 0, 1)])
    book = LogBook(tmp_path / "logs", clock=lambda: next(times))
    assert book.write("품절") == "[23:59:59] 품절"
    book.write("구매 가능")
    assert (tmp_path / "logs" / "2026-11-29.log").read_text(encoding="utf-8") == "[23:59:59] 품절\n"
    assert (tmp_path / "logs" / "2026-11-30.log").read_text(encoding="utf-8") == "[00:00:01] 구매 가능\n"


def test_unwritable_folder_still_returns_line(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    book = LogBook(blocker / "logs")  # 파일 아래에는 폴더를 만들 수 없음
    assert book.write("x").endswith("] x")

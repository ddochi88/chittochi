from datetime import datetime
from types import SimpleNamespace

import history

TASK = {"site": "playshop", "name": "PS5, 2TB \"Pro\"", "url": "https://playshop.co.kr/p/1"}


def runner(result, **values):
    base = dict(result=result, reached="order", reason="", order="", found_to_pay=None, duration=12.5)
    base.update(values)
    return SimpleNamespace(**base)


def test_record_and_load_round_trip(tmp_path):
    row = history.make_row(TASK, "user@x", runner("complete", order="A-1", found_to_pay=2.345),
                           ended_at=datetime(2026, 12, 10, 10, 0, 1))
    history.record(tmp_path, row)
    history.record(tmp_path, history.make_row(TASK, "u2", runner("decline", reason="잔액이\n부족", reached="order")))
    raw = (tmp_path / "history.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and raw.count(b"\xef\xbb\xbf") == 1  # 엑셀용 BOM은 맨 앞에 한 번만
    rows = history.load(tmp_path)
    assert [r["result"] for r in rows] == ["complete", "decline"]
    assert rows[0]["product"] == TASK["name"] and rows[0]["found_to_pay_s"] == "2.35"
    assert rows[0]["ended_at"] == "2026-12-10 10:00:01"
    assert rows[1]["reason"] == "잔액이 부족"  # 줄바꿈은 한 줄로
    assert history.load(tmp_path, limit=1) == rows[1:]


def test_load_missing_or_broken_file(tmp_path):
    assert history.load(tmp_path) == []
    (tmp_path / "history.csv").write_text("ended_at,result\n2026-01-01,complete\n,???\n", encoding="utf-8")
    assert len(history.load(tmp_path)) == 1


def test_summarize_per_site_and_total():
    rows = [
        {"site": "playshop", "result": "complete", "found_to_pay_s": "3.0"},
        {"site": "playshop", "result": "decline", "found_to_pay_s": "5.0"},
        {"site": "playshop", "result": "stopped", "found_to_pay_s": ""},
        {"site": "kream", "result": "stopped", "found_to_pay_s": ""},
    ]
    summary = history.summarize(rows)
    shop = summary["playshop"]
    assert (shop["total"], shop["complete"], shop["decline"], shop["stopped"]) == (3, 1, 1, 1)
    assert shop["rate"] == 0.5 and shop["pay_median"] == 4.0 and shop["pay_best"] == 3.0
    assert summary["kream"]["rate"] is None and summary["kream"]["pay_median"] is None
    assert summary["*"]["total"] == 4


def test_row_points_to_task_log_file(tmp_path):
    log = tmp_path / "logs" / "tasks" / "2026-12-10" / "235959_playshop_u_PS5_complete.log"
    row = history.make_row(TASK, "u", runner("complete"), log)
    assert row["log"] == "2026-12-10/235959_playshop_u_PS5_complete.log"

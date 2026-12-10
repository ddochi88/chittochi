"""구매 기록 — Task가 끝날 때마다 결과 한 줄을 logs/history.csv에 쌓습니다.

엑셀에서 바로 열 수 있게 UTF-8(BOM) CSV로 저장합니다. Task 로그 파일(logs/tasks/)은 자세한 진행 기록이고,
이 파일은 '언제·어느 스토어·어떤 결과·어디까지·몇 초'만 모은 요약입니다. 기록 창(Tasks → 📊 기록)이 읽습니다.
"""
from __future__ import annotations

import csv
import statistics
from datetime import datetime
from pathlib import Path

FILE_NAME = "history.csv"
FIELDS = ("ended_at", "site", "product", "account", "result", "reached", "reason", "order",
          "found_to_pay_s", "duration_s", "url", "log")
RESULTS = ("complete", "decline", "stopped")


def path_in(logs: Path) -> Path:
    return Path(logs) / FILE_NAME


def _seconds(value) -> str:
    return "" if value is None else f"{float(value):.2f}"


def make_row(task: dict, account_id: str, runner, log_path: Path | None = None,
             ended_at: datetime | None = None) -> dict:
    """TaskRunner 결과를 기록 한 줄로."""
    return {
        "ended_at": f"{ended_at or datetime.now():%Y-%m-%d %H:%M:%S}",
        "site": task.get("site", ""),
        "product": task.get("name", ""),
        "account": account_id,
        "result": runner.result,
        "reached": getattr(runner, "reached", "") or "",
        "reason": " ".join(str(getattr(runner, "reason", "") or "").split())[:300],
        "order": getattr(runner, "order", "") or "",
        "found_to_pay_s": _seconds(getattr(runner, "found_to_pay", None)),
        "duration_s": _seconds(getattr(runner, "duration", None)),
        "url": task.get("url", ""),
        "log": f"{log_path.parent.name}/{log_path.name}" if log_path else "",  # logs/tasks/ 아래 위치
    }


def record(logs: Path, row: dict) -> Path:
    """한 줄을 덧붙입니다. 파일이 없으면 머리줄과 함께 만듭니다."""
    path = path_in(logs)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    # BOM은 파일 맨 앞에 한 번만 (덧붙일 때 utf-8-sig를 쓰면 중간에 BOM이 끼어듭니다)
    with path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
        if new:
            writer.writeheader()
        writer.writerow({key: row.get(key, "") for key in FIELDS})
    return path


def load(logs: Path, limit: int | None = None) -> list[dict]:
    """기록을 오래된 것부터. limit이면 최근 limit개만. 깨진 줄은 건너뜁니다."""
    path = path_in(logs)
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            if row.get("result") in RESULTS and row.get("ended_at"):
                rows.append({key: (row.get(key) or "") for key in FIELDS})
    return rows[-limit:] if limit else rows


def _float(text: str) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def summarize(rows: list[dict]) -> dict:
    """스토어별·전체 요약. {키: {total, complete, decline, stopped, rate, pay_median, pay_best}}
    rate는 끝까지 간 것(complete+decline) 중 complete 비율 (정지는 빼고), 값이 없으면 None."""
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["site"], []).append(row)
    summary = {site: _summary(items) for site, items in groups.items()}
    summary["*"] = _summary(rows)
    return summary


def _summary(rows: list[dict]) -> dict:
    counts = {key: sum(1 for row in rows if row["result"] == key) for key in RESULTS}
    finished = counts["complete"] + counts["decline"]
    pays = [value for value in (_float(row["found_to_pay_s"]) for row in rows) if value is not None]
    return {
        "total": len(rows), **counts,
        "rate": counts["complete"] / finished if finished else None,
        "pay_median": statistics.median(pays) if pays else None,
        "pay_best": min(pays) if pays else None,
    }

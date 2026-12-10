"""구매 기록 창 (Tasks → 📊 기록): logs/history.csv를 읽어 스토어별 요약과 최근 Task 결과를 보여 줍니다.

App(ui.py)에 섞어 쓰는 클래스입니다. self는 App입니다.
"""

import os
import tkinter as tk
from tkinter import messagebox, ttk

import accounts as acc
import config as cfg
import history

from ui_common import C, Dialog, LOGS, label, make_tree

RECENT = 300  # 기록 창에 보여 줄 최근 줄 수
ALL = "전체 스토어"
RESULT_VIEW = {"complete": ("✔ Complete", "done"), "decline": ("✕ Decline", "fail"), "stopped": ("■ 정지", "idle")}
REACHED_VIEW = {"": "-", "check": "로그인 확인", "login": "로그인", "monitor": "감시", "cart": "Add to cart",
                "order": "Processing order"}
SUMMARY_COLUMNS = (("site", "스토어", 110), ("total", "전체", 60), ("complete", "Complete", 80),
                   ("decline", "Decline", 70), ("stopped", "정지", 60), ("rate", "성공률", 70),
                   ("median", "결제창까지 (중앙)", 130), ("best", "가장 빠름", 90))
RECENT_COLUMNS = (("ended", "끝난 시각", 140), ("site", "스토어", 80), ("product", "상품", 190),
                  ("account", "계정", 120), ("result", "결과", 100), ("reached", "어디까지", 120),
                  ("pay", "결제창까지", 80), ("detail", "이유 · 주문번호", 260))


def seconds(value) -> str:
    return "-" if value is None else f"{value:.2f}초"


def percent(value) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


class HistoryWindow:

    def account_label(self, site, user_id):
        found = next((a for a in self.accounts.get(site, []) if a["id"] == user_id), None)
        return acc.display_name(found) if found else user_id

    def open_history(self):
        rows = history.load(LOGS, RECENT * 10)  # 요약은 넉넉히, 표는 최근 RECENT줄
        dialog = Dialog(self, "구매 기록", "📊")
        inner = tk.Frame(dialog.body, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=20, pady=16)

        top = tk.Frame(inner, bg=C["panel"])
        top.pack(fill="x")
        label(top, "Task가 끝날 때마다 한 줄씩 쌓입니다 · 성공률은 정지한 Task를 빼고 계산",
              "muted").pack(side="left")
        sites = [ALL] + [cfg.site_title(key) for key in cfg.SITES if any(r["site"] == key for r in rows)]
        choice = tk.StringVar(value=ALL)
        picker = ttk.Combobox(top, textvariable=choice, values=sites, state="readonly", width=14)
        picker.pack(side="right")

        label(inner, "스토어별 요약", "caps").pack(anchor="w", pady=(14, 6))
        box, summary_tree = make_tree(inner, SUMMARY_COLUMNS, 4, self.theme, bg=C["panel"])
        box.pack(fill="x")
        label(inner, f"최근 기록 (최대 {RECENT}개 · 더블클릭하면 그 Task 로그 파일을 엽니다)", "caps").pack(
            anchor="w", pady=(14, 6))
        box, recent_tree = make_tree(inner, RECENT_COLUMNS, 12, self.theme, bg=C["panel"])
        box.pack(fill="both", expand=True)
        for tag, color in (("done", C["ok"]), ("fail", C["bad"]), ("idle", C["muted"])):
            recent_tree.tag_configure(tag, foreground=color)

        bottom = tk.Frame(inner, bg=C["panel"])
        bottom.pack(fill="x", pady=(12, 0))
        note = label(bottom, "", "muted")
        note.pack(side="left")
        ttk.Button(bottom, text="닫기", command=dialog.win.destroy).pack(side="right")
        ttk.Button(bottom, text="CSV 열기 (엑셀)", command=lambda: self.open_history_file(dialog.win)).pack(
            side="right", padx=(0, 8))
        shown: dict[str, dict] = {}

        def fill(_event=None):
            title = choice.get()
            key = next((k for k in cfg.SITES if cfg.site_title(k) == title), None)
            chosen = [r for r in rows if key is None or r["site"] == key]
            summary = history.summarize(chosen)
            summary_tree.delete(*summary_tree.get_children())
            order = [k for k in cfg.SITES if k in summary] + [k for k in summary if k not in cfg.SITES and k != "*"]
            lines = order + (["*"] if len(order) > 1 else [])  # 스토어가 하나면 '합계' 줄은 같은 값이라 뺍니다
            summary_tree.configure(height=max(1, min(len(lines), len(cfg.SITES) + 1)))
            for site in lines:
                s = summary[site]
                summary_tree.insert("", "end", values=(
                    "합계" if site == "*" else cfg.site_title(site), s["total"], s["complete"], s["decline"],
                    s["stopped"], percent(s["rate"]), seconds(s["pay_median"]), seconds(s["pay_best"])))
            recent_tree.delete(*recent_tree.get_children())
            shown.clear()
            for number, row in enumerate(reversed(chosen[-RECENT:])):
                result, tag = RESULT_VIEW[row["result"]]
                detail = f"주문번호 {row['order']}" if row["order"] else row["reason"]
                pay = f"{float(row['found_to_pay_s']):.2f}초" if row["found_to_pay_s"] else "-"
                item = recent_tree.insert("", "end", tags=(tag, "odd" if number % 2 else "even"), values=(
                    row["ended_at"], cfg.site_title(row["site"]), row["product"],
                    self.account_label(row["site"], row["account"]), result,
                    REACHED_VIEW.get(row["reached"], row["reached"]), pay, detail))
                shown[item] = row
            note.configure(text=f"{len(chosen)}개 기록" if chosen else
                           "아직 기록이 없습니다. Task가 끝나면(Complete·Decline·정지) 여기에 쌓입니다.")

        def open_log(_event):
            item = recent_tree.focus()
            row = shown.get(item)
            if not row or not row["log"]:
                return
            path = LOGS / "tasks" / row["log"]
            if not path.exists():
                messagebox.showinfo("구매 기록", f"로그 파일이 없습니다 (지워졌거나 옮겨짐).\n{path.name}", parent=dialog.win)
                return
            os.startfile(path)

        picker.bind("<<ComboboxSelected>>", fill)
        recent_tree.bind("<Double-1>", open_log)
        fill()
        dialog.present()

    def open_history_file(self, parent):
        path = history.path_in(LOGS)
        if not path.exists():
            messagebox.showinfo("구매 기록", "아직 기록 파일이 없습니다.", parent=parent)
            return
        os.startfile(path)

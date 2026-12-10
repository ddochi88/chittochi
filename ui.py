"""치또치 화면

맨 왼쪽 아이콘 메뉴로 네 화면을 오갑니다.
- Tasks: 그룹 목록, Task 표(스토어·상품 링크·계정·발매 예정·상태·동작), 검색, Task별 시작/정지/수정/삭제,
  Start/Stop All, New Task 창. 진행 기록은 Task가 끝나면 logs/tasks/에 파일로 저장됩니다.
- Account: 스토어 목록 → 스토어별 계정(아이디:비밀번호) 관리, 계정 창 열기·로그인
- Proxy: 프록시 목록·테스트 (Task마다 골라 씀)
- Setting: 네이버페이 계정(네이버 로그인), 봇 정보, Task 웹훅·구매 성공 웹훅

화면별 코드: ui_tasks.py · ui_accounts.py · ui_proxies.py · ui_settings.py · ui_history.py(구매 기록), 공통은 ui_common.py
"""

import queue
import threading
import tkinter as tk
import uuid
from tkinter import messagebox, ttk

import accounts as acc
import config as cfg
import proxies as px
from engine import Engine
from logbook import LogBook
from notify import Notifier
from sound import fanfare, ring
import servertime
import sysinfo
import ai

from ui_common import (
    BASE, BELL, C, CONFIG, DEFAULT_EXTENSION, FANFARE, FONT, LOGS, MONO, NAV, POLL_MS, STATUS_MS, SYNC_MINUTES,
    Theme, Tooltip, apply_theme, checker_strip, label,
)
from ui_accounts import AccountsPage
from ui_history import HistoryWindow
from ui_proxies import ProxiesPage
from ui_settings import SettingsPage
from ui_tasks import TasksPage


class App(TasksPage, AccountsPage, ProxiesPage, SettingsPage, HistoryWindow):
    def __init__(self, root):
        self.root = root
        self.config = cfg.load_config(CONFIG)
        apply_theme(self.config.get("ui_theme", "dark_mint"))  # 색은 화면을 만들기 전에 정합니다
        self.theme = Theme(root)
        self.messages = queue.Queue()
        self.logbook = LogBook(LOGS)
        self.notifier = Notifier(log=self.log)
        self.engine = Engine(BASE, emit=self.emit, log=self.log)
        self.engine.notifier = self.notifier
        self.accounts = acc.load(BASE)  # 사이트 → 계정 목록
        self.proxies = px.load(BASE)  # 프록시 목록 (proxies.json)
        self.proxy_checks = {}  # 프록시 id → 마지막 테스트 결과
        self.account_status = {}  # (사이트, 아이디) → 로그인 상태
        self.task_stage = {}  # Task id → (단계, 메모)
        self.task_logs = {}  # Task id → 마지막 진행 기록 파일
        self.active = set()  # 실행 중인 Task id
        self.group = None  # Tasks 화면에서 고른 그룹 (None = All)
        self.store = next(iter(cfg.SITES))  # Account 화면에서 고른 스토어
        self.checked = set()  # 체크한 Task id
        self.fields, self.pages, self.nav = {}, {}, {}
        self.account_views, self.store_items = {}, {}
        changed = self.assign_ids()
        default = BASE.parent / DEFAULT_EXTENSION
        if not self.config.get("extensions_set") and (default / "manifest.json").exists():
            self.config["extensions"] = [str(default)]
            self.config["extensions_set"] = True
            changed = True
        if changed:
            self.save()
        self.engine.run(self.engine.set_accounts(self.accounts))
        self.engine.run(self.engine.set_extensions(self.config["extensions"]))
        self.engine.set_clean_interval(self.config["clean_interval_hours"])
        self.engine.set_stealth(self.config["stealth"])
        ai.configure(self.config["ai"])
        secrets = cfg.load_secrets(BASE)
        self.engine.set_extension_auth(secrets["extension_license"], secrets["npay_pin"])
        self.notifier.configure(secrets["monitor_webhook"], secrets["purchase_webhook"])

        scale = self.theme.px
        root.title(f"{cfg.APP_NAME} {cfg.APP_VERSION}")
        root.geometry(f"{scale(1360)}x{scale(900)}")
        root.minsize(scale(1180), scale(640))
        root.configure(bg=C["bg"])
        root.columnconfigure(2, weight=1)
        root.rowconfigure(0, weight=1)

        self.build_rail()
        tk.Frame(root, bg=C["line"], width=1).grid(row=0, column=1, sticky="ns")
        main = tk.Frame(root, bg=C["bg"])
        main.grid(row=0, column=2, sticky="nsew")
        main.rowconfigure(2, weight=1)
        main.columnconfigure(0, weight=1)
        self.build_status_bar(main)
        tk.Frame(main, bg=C["line"], height=1).grid(row=1, column=0, sticky="ew")
        self.build_tasks_page(main)
        self.build_accounts_page(main)
        self.build_proxies_page(main)
        self.build_settings_page(main, secrets)
        self.show("tasks")
        self.refresh_tasks()
        self.set_naver_state(self.engine.naver_state())
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.poll()
        self.tick()
        self.sync_clock()
        if self.config["auto_update"]:
            self.root.after(1500, self.check_update)  # 켤 때 한 번 (Task 시작 전)

    def assign_ids(self) -> bool:
        """Task마다 고유 id를 붙입니다. (실행·상태 표시에 씀)"""
        changed = False
        for _, _, product in self.all_tasks():
            if not product.get("id"):
                product["id"] = uuid.uuid4().hex[:8]
                changed = True
        return changed

    # ── 뼈대 ────────────────────────────────────────────────────

    def build_rail(self):
        """맨 왼쪽 아이콘 메뉴"""
        rail = tk.Frame(self.root, bg=C["rail"], width=self.theme.px(58))
        rail.grid(row=0, column=0, sticky="ns")
        rail.pack_propagate(False)
        for index, (key, title, icon) in enumerate(NAV):
            if index in (1, len(NAV) - 1):
                tk.Frame(rail, bg=C["line"], height=1).pack(fill="x", padx=14, pady=(8, 8))
            item = tk.Label(rail, text=icon, font=(FONT, 13), fg=C["muted"], bg=C["rail"], cursor="hand2",
                            width=3, pady=6)
            item.pack(pady=(18 if index == 0 else 4, 0))
            item.bind("<Button-1>", lambda _e, k=key: self.show(k))
            item.bind("<Enter>", lambda _e, k=key: self.hover(k, True))
            item.bind("<Leave>", lambda _e, k=key: self.hover(k, False))
            Tooltip(item, title)
            self.nav[key] = item

        foot = tk.Frame(rail, bg=C["rail"])
        foot.pack(side="bottom", pady=14)
        self.dot = tk.Label(foot, text="● ●", font=(FONT, 6), bg=C["rail"])
        self.dot.pack()
        tk.Label(foot, text=cfg.APP_VERSION, font=(MONO, 7), fg=C["faint"], bg=C["rail"]).pack(pady=(4, 0))

    def build_status_bar(self, parent):
        """맨 위 상태줄: CPU · MEM · 시계 · 서버 시각 동기화 · running · actionable"""
        bar = tk.Frame(parent, bg=C["rail"], height=self.theme.px(34))
        bar.grid(row=0, column=0, sticky="ew")
        bar.pack_propagate(False)
        mono = (MONO, 9)
        self.status = {}
        if checker_strip(bar, C["rail"]) is not None:  # 레이싱 테마: 상태줄 아래 빨간 줄 하나
            tk.Frame(bar, bg=C["accent"], height=self.theme.px(3)).pack(side="bottom", fill="x")

        def item(key, fg=C["muted"], dot=None, sep=True):
            if sep and self.status:
                tk.Frame(bar, bg=C["line"], width=1).pack(side="left", fill="y", pady=9, padx=(12, 0))
            if dot:
                self.status[key + "_dot"] = tk.Label(bar, text="●", font=(FONT, 7), fg=dot, bg=C["rail"])
                self.status[key + "_dot"].pack(side="left", padx=(12, 0))
            self.status[key] = tk.Label(bar, text="", font=mono, fg=fg, bg=C["rail"])
            self.status[key].pack(side="left", padx=(4 if dot else 12, 0))

        item("cpu")
        item("mem")
        item("clock", fg=C["text"])
        item("sync", dot=C["faint"])
        item("running", dot=C["info"], sep=False)
        item("actionable", dot=C["orange"], sep=False)
        flag = checker_strip(bar, C["rail"])  # 레이싱 테마: 오른쪽 끝 작은 체커 띠
        if flag:
            flag.pack(side="right", padx=(0, 14))
        Tooltip(self.status["mem"], "봇 + 봇이 띄운 Chrome 창들이 쓰는 메모리")
        Tooltip(self.status["sync"], "시간 서버(안 되면 네이버)와 이 PC 시각의 차이 (+면 PC가 느림). 10분마다 다시 재서 발매 시각 계산·로그·시계에 적용합니다")
        Tooltip(self.status["actionable"], "결제창에 들어가 키패드 입력을 기다리는 Task")
        self.cpu = sysinfo.CpuMeter()
        self.clock_offset = None
        self.ticks = 0

    def tick(self):
        """1초마다 시계, 2초마다 CPU·메모리를 고칩니다."""
        self.status["clock"].configure(text=f"{servertime.now():%H:%M:%S}")  # 서버 기준 시각
        if self.ticks % 2 == 0:
            cpu = self.cpu.percent()
            self.status["cpu"].configure(text=f"CPU {cpu}%" if cpu is not None else "CPU -")
            threading.Thread(target=lambda: self.emit("mem", sysinfo.bot_memory_mb()), daemon=True).start()
        self.ticks += 1
        # 다음 초가 바뀌는 순간에 맞춰 다시 그립니다 (1초 간격으로 걸면 처리 시간만큼 조금씩 밀림)
        wait = STATUS_MS - int(servertime.timestamp() * 1000) % STATUS_MS
        self.root.after(max(wait, 20) + 5, self.tick)

    def sync_clock(self):
        """서버 시각과의 차이를 따로(백그라운드) 확인하고, 10분마다 다시 확인합니다."""
        self.status["sync"].configure(text="시각 확인 중…", fg=C["faint"])
        threading.Thread(target=lambda: self.emit("clock", sysinfo.measure_offset_ms()), daemon=True).start()
        self.root.after(SYNC_MINUTES * 60 * 1000, self.sync_clock)

    def set_clock_offset(self, measured):
        offset, source = measured if isinstance(measured, tuple) else (measured, "")
        self.clock_offset = offset
        if servertime.set_offset_ms(offset):  # 발매 시각 계산·Task 로그·시계가 서버 시각을 따름
            self.log(f"서버 시각 맞춤: PC보다 {offset:+d}ms ({source}) — 이 차이를 적용합니다")
        if offset is None:
            self.status["sync"].configure(text="동기화 실패", fg=C["bad"])
            self.status["sync_dot"].configure(fg=C["bad"])
        else:
            good = abs(offset) < 1000
            color = C["ok"] if good else C["warn"]
            self.status["sync"].configure(text=f"동기화됨 ({offset:+d}ms)", fg=color)
            self.status["sync_dot"].configure(fg=color)

    def show(self, key):
        self.current = key
        self.pages[key].tkraise()
        for name, item in self.nav.items():
            active = name == key
            item.configure(bg=C["accent_dim"] if active else C["rail"], fg=C["accent"] if active else C["muted"])

    def hover(self, key, inside):
        if key != getattr(self, "current", None):
            self.nav[key].configure(bg=C["hover"] if inside else C["rail"], fg=C["text"] if inside else C["muted"])

    def page(self, parent, key):
        """(가운데 패널, 오른쪽 본문)을 돌려줍니다."""
        frame = tk.Frame(parent, bg=C["bg"])
        frame.grid(row=2, column=0, sticky="nsew")
        self.pages[key] = frame
        panel = tk.Frame(frame, bg=C["panel"], width=self.theme.px(230))
        panel.pack(side="left", fill="y")
        panel.pack_propagate(False)
        tk.Frame(frame, bg=C["line"], width=1).pack(side="left", fill="y")
        body = tk.Frame(frame, bg=C["bg"])
        body.pack(side="left", fill="both", expand=True)
        return panel, body

    def panel_head(self, panel, title, stats):
        """패널 맨 위 제목과 숫자 요약. stats: [(키, 캡션, 색)] → 숫자 라벨 dict"""
        head = tk.Frame(panel, bg=C["panel"])
        head.pack(fill="x", padx=16, pady=(18, 0))
        label(head, title, "title").pack(anchor="w")
        row = tk.Frame(head, bg=C["panel"])
        row.pack(fill="x", pady=(6, 0))
        values = {}
        for index, (key, caption, color) in enumerate(stats):
            if index:
                label(row, "·", "mono_caption").pack(side="left", padx=8, anchor="n")
            box = tk.Frame(row, bg=C["panel"])
            box.pack(side="left", anchor="n")
            values[key] = label(box, "0", "mono", fg=color)
            values[key].pack(anchor="w")
            label(box, caption, "mono_caption").pack(anchor="w")
        return values

    def list_item(self, parent, text, count, on_click, on_menu=None):
        """패널의 선택 목록 한 줄. (줄, 왼쪽 막대, 글자, 숫자)"""
        item = tk.Frame(parent, bg=C["panel"], cursor="hand2")
        item.pack(fill="x", pady=1)
        bar = tk.Frame(item, bg=C["panel"], width=3)
        bar.pack(side="left", fill="y")
        name = label(item, text, "body", padx=10, pady=8)
        name.pack(side="left", fill="x", expand=True)
        number = label(item, str(count), "faint", padx=10)
        number.pack(side="right")
        for widget in (item, name, number):
            widget.bind("<Button-1>", lambda _e: on_click())
            if on_menu:
                widget.bind("<Button-3>", on_menu)
        return item, bar, name, number

    @staticmethod
    def paint_item(parts, active):
        item, bar, name, number = parts
        bg = C["card"] if active else C["panel"]
        for widget in (item, name, number):
            widget.configure(bg=bg)
        bar.configure(bg=C["accent"] if active else bg)
        name.configure(font=(FONT, 10, "bold") if active else (FONT, 10), fg=C["text"] if active else C["muted"])

    def save(self):
        cfg.write_json(CONFIG, self.config)
        return True

    def scrolling(self, parent):
        """세로 스크롤되는 본문 칸을 돌려줍니다. (마우스가 위에 있을 때 휠로 스크롤)"""
        holder = tk.Frame(parent, bg=C["bg"])
        holder.pack(fill="both", expand=True)
        canvas = tk.Canvas(holder, bg=C["bg"], highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = tk.Frame(canvas, bg=C["bg"])
        window = canvas.create_window(0, 0, window=content, anchor="nw")
        pad = self.theme.px(18)

        def layout(_e=None):
            canvas.itemconfigure(window, width=max(canvas.winfo_width() - 2 * pad, 100))
            canvas.coords(window, pad, self.theme.px(16))
            height = content.winfo_reqheight() + 2 * self.theme.px(16)
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), height))

        content.bind("<Configure>", layout)
        canvas.bind("<Configure>", layout)

        def wheel(event):
            if canvas.winfo_height() < content.winfo_reqheight() + 2 * self.theme.px(16):
                canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")

        holder.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", wheel))
        holder.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        return content

    # ── 로그·상태 전달 (어느 스레드에서든 호출 가능) ─────────────────

    def emit(self, kind, value=None):
        self.messages.put((kind, value))

    def log(self, text):
        """앱 전체 기록은 logs/날짜.log 파일에만 남깁니다. (Task 진행 기록은 Task별 파일)"""
        self.logbook.write(text)

    # ── 현황 ────────────────────────────────────────────────────

    def refresh_status(self):
        if not hasattr(self, "task_stats"):
            return
        tasks = list(self.all_tasks())
        self.task_stats["tasks"].configure(text=str(len(tasks)))
        self.task_stats["groups"].configure(text=str(len(self.config["groups"])))
        self.task_stats["active"].configure(text=str(len(self.active)), fg=C["ok"] if self.active else C["muted"])
        if hasattr(self, "account_stats"):
            total = sum(len(items) for items in self.accounts.values())
            online = sum(1 for state in self.account_status.values() if state == "in")
            self.account_stats["accounts"].configure(text=str(total))
            self.account_stats["online"].configure(text=str(online), fg=C["ok"] if online else C["muted"])
            self.account_stats["stores"].configure(text=str(len(cfg.SITES)))
        self.dot.configure(fg=C["ok"] if self.active else C["faint"])
        actionable = sum(1 for t in self.active if self.stage_of(t)[0] == "order")
        self.status["running"].configure(text=f"{len(self.active)} running",
                                         fg=C["info"] if self.active else C["muted"])
        self.status["actionable"].configure(text=f"{actionable} actionable",
                                            fg=C["orange"] if actionable else C["muted"])
        self.refresh_stats()

    def poll(self):
        while not self.messages.empty():
            kind, value = self.messages.get()
            if kind == "account":
                self.set_account_state(*value)
            elif kind == "task":
                task_id, stage, note = value
                self.task_stage[task_id] = (stage, note)
                self.update_task_row(task_id)
                self.refresh_status()
            elif kind == "task_end":
                task_id, path = value
                self.active.discard(task_id)
                if path:
                    self.task_logs[task_id] = path
                self.update_task_row(task_id)
                self.refresh_status()
            elif kind == "naver":
                self.set_naver_state(value)
            elif kind == "proxy_check":
                proxy_id, result = value
                if px.find(self.proxies, proxy_id):
                    self.proxy_checks[proxy_id] = result
                    self.refresh_proxies()
            elif kind == "mem":
                self.status["mem"].configure(text=f"MEM {value}MB" if value is not None else "MEM -")
            elif kind == "clock":
                self.set_clock_offset(value)
            elif kind == "call":  # 백그라운드 작업이 끝난 뒤 화면을 고치는 함수
                value()
            elif kind == "update_check":
                self.update_checked(*value)
            elif kind == "update_done":
                self.update_done(*value)
            elif kind == "bell":
                ring(BELL, self.root.bell)
            elif kind == "keypad":  # 비밀번호 창이 떴음 → 소리 두 번 (바로 입력하도록)
                ring(BELL, self.root.bell)
                self.root.after(400, lambda: ring(BELL, self.root.bell))
            elif kind == "purchase":  # 결제 완료 → 빵빠레
                fanfare(FANFARE, self.root.bell)
            elif kind == "webhook_test":
                title, ok = value
                self.settings_note.configure(text=f"✓ {title} 전송 성공" if ok else f"✕ {title} 전송 실패",
                                             fg=C["ok"] if ok else C["bad"])
                self.log(f"{title} 테스트 {'성공' if ok else '실패'}")
        self.root.after(POLL_MS, self.poll)

    def quit(self):
        try:
            self.engine.run(self.engine.close()).result(timeout=15)
        except Exception:
            pass
        self.root.destroy()


def sharp_text():
    """Windows 화면 배율에서 글자가 흐릿하게 보이지 않게 합니다."""
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def dark_titlebar(root):
    """Windows 제목표시줄(맨 위 흰색 줄)을 어두운 색으로 바꿔 봇 테마와 맞춥니다."""
    try:
        import ctypes

        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (빌드에 따라 20 또는 19)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
        root.withdraw()  # 제목표시줄을 다시 그리게 합니다
        root.deiconify()
    except Exception:
        pass


if __name__ == "__main__":
    sharp_text()
    try:
        window = tk.Tk()
        App(window)
        dark_titlebar(window)
        window.mainloop()
    except Exception as error:
        import traceback

        detail = traceback.format_exc()
        try:
            (BASE / "last_error.log").write_text(detail, encoding="utf-8")
        except Exception:
            pass
        try:
            messagebox.showerror(
                "실행 오류",
                f"{type(error).__name__}: {error}\n\n"
                f"자세한 내용은 last_error.log 파일에 저장했습니다.\n{detail[-1500:]}",
            )
        except Exception:
            print(detail)

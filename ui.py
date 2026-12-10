"""치또치 화면

맨 왼쪽 아이콘 메뉴로 세 화면을 오갑니다.
- Tasks: 그룹 목록, Task 표(스토어·상품 링크·계정·발매 예정·상태·동작), 검색, Task별 시작/정지/수정/삭제,
  Start/Stop All, New Task 창. 진행 기록은 Task가 끝나면 logs/tasks/에 파일로 저장됩니다.
- Account: 스토어 목록 → 스토어별 계정(아이디:비밀번호) 관리, 계정 창 열기·로그인
- Setting: 네이버페이 계정(네이버 로그인), 봇 정보, Task 웹훅·구매 성공 웹훅
"""

import asyncio
import importlib
import copy
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import uuid
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont
from urllib.parse import parse_qs, unquote, urlparse

import accounts as acc
import config as cfg
import proxies as px
import release as rel
from engine import Engine
from logbook import LogBook
from notify import Notifier, is_discord_webhook
from sound import fanfare, ring
import sysinfo
import updater
import ai

BASE = Path(__file__).parent
CONFIG = BASE / "config.json"
BELL = BASE / "bell.wav"
FANFARE = BASE / "fanfare.wav"  # 결제 완료 소리 (없으면 자동으로 만듦)
LOGS = BASE / "logs"
POLL_MS = 300
STATUS_MS = 1000  # 상단 상태줄 시계
SYNC_MINUTES = 10  # 서버 시각 다시 맞춰 보는 간격

# ── 디자인 ──────────────────────────────────────────────────────
C = {  # 다크 + 민트 테마
    "bg": "#0f1514", "rail": "#0b100f", "panel": "#131a19", "card": "#18201f", "field": "#1c2524",
    "row": "#151c1b", "hover": "#222d2b", "line": "#26322f",
    "text": "#e6f0ee", "muted": "#88a09b", "faint": "#56706a",
    "accent": "#2fd6b5", "accent_hover": "#5ae3c7", "accent_dim": "#14302a", "on_accent": "#0b1412",
    "ok": "#56d364", "ok_dim": "#132a18", "ok_line": "#2b6a36", "info": "#7cb7ff",
    "warn": "#f5c84d", "orange": "#ff8a3d", "bad": "#f26b6b", "bad_dim": "#2a171b", "bad_line": "#6b2c36",
}
FONT = "Malgun Gothic"
MONO = "Consolas"
ACCOUNT_VIEW = {  # 마지막 Task에서 본 로그인 상태 → (표시, 색 태그)
    None: ("○ Task 실행 전", "idle"),
    "checking": ("● Task 로그인 중…", "checking"),
    "in": ("● 로그인됨", "in"),
    "fail": ("● 로그인 실패", "fail"),
}
EXT_TEXT = "⚙ 확장"
NAME_HINT = "더블클릭"
LOCAL = "local (프록시 없음)"
DEFAULT_EXTENSION = "easyPay_New(신규-크롬되는버전)"  # 프로젝트 폴더 옆에 있으면 처음에 자동으로 넣습니다
TASK_VIEW = {  # Task 단계 → (표시, 색 태그)
    "idle": ("○ 대기", "idle"),
    "check": ("● 로그인 확인", "active"),
    "login": ("● 로그인", "active"),
    "monitor": ("● Searching for product", "active"),
    "cart": ("● Add to cart", "cart"),  # 바로 구매 → 주문서 → 결제하기 (노랑)
    "order": ("● Processing order", "processing"),  # 네이버페이 결제창에 들어간 뒤 (주황)
    "complete": ("✔ Complete", "done"),
    "decline": ("✕ Decline", "fail"),
    "stopped": ("■ 정지", "idle"),
}
CHECKED, UNCHECKED = "☑", "☐"
STATS = (  # Show Stats 칸: (키, 캡션, 숫자 색)
    ("total", "TOTAL", C["text"]), ("running", "RUNNING", C["info"]), ("monitor", "SEARCHING", C["info"]),
    ("checkout", "CHECKOUT", C["warn"]), ("complete", "COMPLETE", C["ok"]), ("decline", "DECLINE", C["bad"]),
)
NO_ACCOUNT = "계정 없음 — Account에서 먼저 추가하세요"
NO_GROUP = "(그룹 없음)"
ACTIONS_IDLE = "▶ 시작    ✎ 수정    ✕ 삭제    🌐 크롬"
ACTIONS_RUNNING = "■ 정지    ✎ 수정    ✕ 삭제    🌐 크롬"
ACTION_PARTS = ("▶ 시작    ", "✎ 수정    ", "✕ 삭제    ")  # 동작 칸에서 어디를 눌렀는지 계산할 때 씀
NAV = (("tasks", "Tasks", "☰"), ("accounts", "Account", "◎"), ("proxies", "Proxy", "⇆"), ("settings", "Setting", "⚙"))
WEBHOOKS = (
    ("monitor_webhook", "Task 알림 웹훅", "재고 발견 · 키패드 입력 요청 · Decline · 접속 제한/실패 경고를 받습니다. (필수)"),
    ("purchase_webhook", "구매 성공 웹훅", "결제가 완료(Complete)되면 구매 성공 알림을 받습니다. (선택)"),
)


class Theme:
    """화면 배율(DPI)에 맞춰 크기를 키우고 ttk 위젯 모양을 맞춥니다."""

    def __init__(self, root):
        self.scale = max(root.winfo_fpixels("1i") / 96, 1.0)
        style = ttk.Style(root)
        style.theme_use("clam")
        body = (FONT, 10)
        style.configure(".", background=C["bg"], foreground=C["text"], font=body, borderwidth=0)
        style.configure(
            "TEntry", fieldbackground=C["field"], foreground=C["text"], insertcolor=C["text"],
            bordercolor=C["line"], lightcolor=C["field"], darkcolor=C["field"], padding=(10, 7),
        )
        style.map("TEntry", bordercolor=[("focus", C["accent"])],
                  fieldbackground=[("disabled", C["panel"])], foreground=[("disabled", C["faint"])])
        style.configure(
            "TCombobox", fieldbackground=C["field"], background=C["field"], foreground=C["text"],
            arrowcolor=C["muted"], bordercolor=C["line"], lightcolor=C["field"], darkcolor=C["field"],
            padding=(10, 7), selectbackground=C["field"], selectforeground=C["text"], arrowsize=14,
        )
        style.map("TCombobox", fieldbackground=[("readonly", C["field"])], background=[("readonly", C["field"])],
                  selectbackground=[("readonly", C["field"])], selectforeground=[("readonly", C["text"])],
                  bordercolor=[("focus", C["accent"])], arrowcolor=[("active", C["text"])])
        root.option_add("*TCombobox*Listbox.background", C["field"])
        root.option_add("*TCombobox*Listbox.foreground", C["text"])
        root.option_add("*TCombobox*Listbox.selectBackground", C["accent_dim"])
        root.option_add("*TCombobox*Listbox.selectForeground", C["accent"])
        root.option_add("*TCombobox*Listbox.font", body)
        root.option_add("*TCombobox*Listbox.borderWidth", 0)
        for name, bg, hover, fg, border in (
            ("TButton", C["field"], C["hover"], C["text"], C["line"]),
            ("Accent.TButton", C["accent"], C["accent_hover"], C["on_accent"], C["accent"]),
            ("Start.TButton", C["ok_dim"], "#1a3a21", C["ok"], C["ok_line"]),
            ("Stop.TButton", C["bad_dim"], "#371c22", C["bad"], C["bad_line"]),
            ("Danger.TButton", C["bad_dim"], "#371c22", C["bad"], C["bad_line"]),
        ):
            style.configure(name, background=bg, foreground=fg, padding=(14, 7), relief="flat", borderwidth=1,
                            focuscolor=bg, bordercolor=border, lightcolor=bg, darkcolor=bg,
                            font=(FONT, 9, "bold") if name != "TButton" else (FONT, 9))
            style.map(name, background=[("disabled", C["panel"]), ("active", hover)],
                      foreground=[("disabled", C["faint"])], bordercolor=[("disabled", C["line"])],
                      lightcolor=[("disabled", C["panel"]), ("active", hover)],
                      darkcolor=[("disabled", C["panel"]), ("active", hover)])
        style.configure(
            "Treeview", background=C["bg"], fieldbackground=C["bg"], foreground=C["text"],
            rowheight=self.px(36), bordercolor=C["bg"], lightcolor=C["bg"], darkcolor=C["bg"],
        )
        style.map("Treeview", background=[("selected", C["hover"])], foreground=[("selected", C["text"])])
        style.configure("Treeview.Heading", background=C["bg"], foreground=C["faint"], relief="flat",
                        font=(FONT, 8), padding=(10, 9), bordercolor=C["line"],
                        lightcolor=C["bg"], darkcolor=C["line"])
        style.map("Treeview.Heading", background=[("active", C["bg"])], foreground=[("active", C["muted"])])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        for name in ("TScrollbar", "Vertical.TScrollbar"):
            style.configure(name, background=C["line"], troughcolor=C["bg"], bordercolor=C["bg"],
                            arrowcolor=C["faint"], lightcolor=C["line"], darkcolor=C["line"], gripcount=0,
                            arrowsize=self.px(10))
            style.map(name, background=[("active", C["faint"]), ("disabled", C["bg"])],
                      lightcolor=[("active", C["faint"]), ("disabled", C["bg"])],
                      darkcolor=[("active", C["faint"]), ("disabled", C["bg"])],
                      arrowcolor=[("disabled", C["bg"])])
        style.configure("TCheckbutton", background=C["card"], foreground=C["muted"], indicatorcolor=C["field"],
                        indicatorbackground=C["field"], focuscolor=C["card"])
        style.map("TCheckbutton", background=[("active", C["card"])], indicatorcolor=[("selected", C["accent"])],
                  indicatorbackground=[("selected", C["accent"])])

    def px(self, value: int) -> int:
        return int(value * self.scale)


def label(parent, text="", kind="body", bg=None, **options):
    fonts = {
        "title": ((FONT, 13, "bold"), C["text"]), "h": ((FONT, 11, "bold"), C["text"]),
        "body": ((FONT, 10), C["text"]), "muted": ((FONT, 9), C["muted"]), "faint": ((FONT, 8), C["faint"]),
        "caps": ((FONT, 8, "bold"), C["muted"]), "mono": ((MONO, 9, "bold"), C["ok"]),
        "mono_caption": ((MONO, 8), C["faint"]),
    }
    font, fg = fonts[kind]
    options.setdefault("fg", fg)
    options.setdefault("font", font)
    return tk.Label(parent, text=text, bg=bg or parent["bg"], anchor="w", justify="left", **options)


def wrapping(widget):
    """칸 너비에 맞춰 글을 줄바꿈합니다."""
    widget.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(e.width - 4, 50)))
    return widget


def card(parent, title=None, subtitle=None):
    """테두리가 있는 카드. (카드, 머리 오른쪽 자리, 본문)을 돌려줍니다."""
    frame = tk.Frame(parent, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
    head = tk.Frame(frame, bg=C["card"])
    right = tk.Frame(head, bg=C["card"])
    if title:
        head.pack(fill="x", padx=18, pady=(14, 2))
        titles = tk.Frame(head, bg=C["card"])
        titles.pack(side="left", fill="x", expand=True)
        label(titles, title, "h").pack(anchor="w")
        if subtitle:
            label(titles, subtitle, "muted").pack(anchor="w", pady=(2, 0))
        right.pack(side="right")
    body = tk.Frame(frame, bg=C["card"])
    body.pack(fill="both", expand=True, padx=18, pady=(8, 16))
    return frame, right, body


def make_tree(parent, columns, height, theme, bg=None):
    box = tk.Frame(parent, bg=bg or C["bg"])
    tree = ttk.Treeview(box, columns=[c[0] for c in columns], show="headings", height=height, selectmode="extended")
    for column, title, width in columns:
        tree.heading(column, text=title, anchor="w")
        tree.column(column, width=theme.px(width), anchor="w", stretch=column == columns[-1][0])
    tree.tag_configure("even", background=C["bg"])
    tree.tag_configure("odd", background=C["row"])
    bar = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")  # 먼저 놓아야 표가 넓어도 스크롤바가 밀려나지 않습니다
    tree.pack(side="left", fill="both", expand=True)
    return box, tree


def placeholder(entry, text):
    """비어 있을 때 흐린 안내 글자를 보여줍니다. 값은 field_value()로 읽습니다."""
    def show(_e=None):
        if not entry.get():
            entry.showing = True
            entry.insert(0, text)
            entry.configure(foreground=C["faint"])

    def hide(_e=None):
        if getattr(entry, "showing", False):
            entry.showing = False
            entry.delete(0, "end")
            entry.configure(foreground=C["text"])

    entry.bind("<FocusIn>", hide, add="+")
    entry.bind("<FocusOut>", show, add="+")
    show()
    return entry


def set_field(entry, value):
    """placeholder가 붙은 칸에 값을 넣습니다."""
    if value:
        entry.showing = False
        entry.delete(0, "end")
        entry.insert(0, value)
        entry.configure(foreground=C["text"])


def field_value(entry) -> str:
    return "" if getattr(entry, "showing", False) else entry.get().strip()


def chrome_path() -> str | None:
    """설치된 Chrome(평소 쓰는 크롬) 실행 파일 위치. 못 찾으면 None."""
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LocalAppData")):
        if base:
            path = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if path.exists():
                return str(path)
    return None


def open_in_chrome(url: str) -> None:
    """평소 쓰는 Chrome에 새 창으로 엽니다. (치또치가 조작하는 창이 아님) Chrome이 없으면 기본 브라우저로."""
    if not url:
        return
    chrome = chrome_path()
    if chrome:
        import subprocess

        subprocess.Popen([chrome, "--new-window", url])  # 매번 새 창으로
    else:
        webbrowser.open(url)


def guess_name(url: str) -> str:
    """상품 이름을 비웠을 때 링크에서 이름을 만듭니다. (카페24 링크에는 상품 이름이 들어 있음)"""
    parts = [unquote(p) for p in urlparse(url).path.split("/") if p]
    lowered = [p.lower() for p in parts]
    if "product" in lowered:  # 카페24: /product/<상품이름>/<번호>/category/...
        after = parts[lowered.index("product") + 1:]
        if after and not after[0].isdigit() and after[0].lower() != "detail.html":
            return after[0].replace("-", " ").replace("_", " ").strip()[:40] or url
    skip = {"product", "products", "goods", "detail.html", "item", "items"}
    words = [p for p in parts if not p.isdigit() and p.lower() not in skip]
    if not words:
        number = parse_qs(urlparse(url).query).get("product_no", [""])[0]
        if number:
            return f"상품 {number}"
    name = words[-1] if words else (parts[-1] if parts else url)
    return name.replace("-", " ").replace("_", " ").strip()[:40] or url


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")

    def show(self, _e=None):
        if self.tip:
            return
        x = self.widget.winfo_rootx() + self.widget.winfo_width() + 6
        y = self.widget.winfo_rooty() + self.widget.winfo_height() // 2 - 12
        self.tip = tk.Toplevel(self.widget)
        self.tip.overrideredirect(True)
        self.tip.geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, bg=C["field"], fg=C["text"], font=(FONT, 9), padx=10, pady=4,
                 highlightthickness=1, highlightbackground=C["line"]).pack()

    def hide(self, _e=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


class Dialog:
    """봇 테마에 맞춘 팝업 창. (창, 본문)을 만들고 가운데에 띄웁니다."""

    def __init__(self, app, title, icon="☰"):
        self.app = app
        self.win = win = tk.Toplevel(app.root)
        win.title(title)
        win.configure(bg=C["line"])
        win.transient(app.root)
        win.resizable(False, False)
        shell = tk.Frame(win, bg=C["panel"])
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        head = tk.Frame(shell, bg=C["panel"])
        head.pack(fill="x", padx=20, pady=(16, 14))
        tk.Label(head, text=icon, font=(FONT, 11, "bold"), fg=C["accent"], bg=C["panel"]).pack(side="left")
        label(head, f"  {title}", "h").pack(side="left")
        close = label(head, "✕", "h", fg=C["muted"], cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda _e: win.destroy())
        tk.Frame(shell, bg=C["line"], height=1).pack(fill="x")
        self.body = tk.Frame(shell, bg=C["panel"])
        self.body.pack(fill="both", expand=True)
        win.bind("<Escape>", lambda _e: win.destroy())

    def present(self, focus=None):
        win, root = self.win, self.app.root
        win.update_idletasks()
        x = root.winfo_rootx() + (root.winfo_width() - win.winfo_width()) // 2
        y = root.winfo_rooty() + max((root.winfo_height() - win.winfo_height()) // 3, 0)
        win.geometry(f"+{x}+{y}")
        win.grab_set()
        if focus:
            focus.focus_set()


class App:
    def __init__(self, root):
        self.root = root
        self.theme = Theme(root)
        self.messages = queue.Queue()
        self.logbook = LogBook(LOGS)
        self.config = cfg.load_config(CONFIG)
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
        Tooltip(self.status["mem"], "봇 + 봇이 띄운 Chrome 창들이 쓰는 메모리")
        Tooltip(self.status["sync"], "네이버 서버 시각과 이 PC 시각의 차이 (+면 PC가 느림)")
        Tooltip(self.status["actionable"], "결제창에 들어가 키패드 입력을 기다리는 Task")
        self.cpu = sysinfo.CpuMeter()
        self.clock_offset = None
        self.ticks = 0

    def tick(self):
        """1초마다 시계, 2초마다 CPU·메모리를 고칩니다."""
        self.status["clock"].configure(text=time.strftime("%H:%M:%S"))
        if self.ticks % 2 == 0:
            cpu = self.cpu.percent()
            self.status["cpu"].configure(text=f"CPU {cpu}%" if cpu is not None else "CPU -")
            threading.Thread(target=lambda: self.emit("mem", sysinfo.bot_memory_mb()), daemon=True).start()
        self.ticks += 1
        self.root.after(STATUS_MS, self.tick)

    def sync_clock(self):
        """서버 시각과의 차이를 따로(백그라운드) 확인하고, 10분마다 다시 확인합니다."""
        self.status["sync"].configure(text="시각 확인 중…", fg=C["faint"])
        threading.Thread(target=lambda: self.emit("clock", sysinfo.clock_offset_ms()), daemon=True).start()
        self.root.after(SYNC_MINUTES * 60 * 1000, self.sync_clock)

    def set_clock_offset(self, offset):
        self.clock_offset = offset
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

    # ── Tasks 화면 ───────────────────────────────────────────────

    def build_tasks_page(self, parent):
        panel, body = self.page(parent, "tasks")
        self.task_stats = self.panel_head(panel, "Tasks", (
            ("tasks", "tasks", C["ok"]), ("groups", "groups", C["muted"]), ("active", "active", C["ok"])))

        head = tk.Frame(panel, bg=C["panel"])
        head.pack(fill="x", padx=16, pady=(22, 6))
        label(head, "GROUPS", "caps").pack(side="left")
        plus = tk.Label(head, text="+", font=(FONT, 10, "bold"), fg=C["on_accent"], bg=C["accent"], width=2,
                        cursor="hand2")
        plus.pack(side="right")
        plus.bind("<Button-1>", lambda _e: self.add_group())
        Tooltip(plus, "그룹 추가")
        self.group_list = tk.Frame(panel, bg=C["panel"])
        self.group_list.pack(fill="x", padx=8)
        label(panel, "그룹을 오른쪽 클릭하면 삭제할 수 있습니다.", "faint").pack(
            side="bottom", anchor="w", padx=16, pady=12)

        # 제목줄: 그룹 이름 + 개수
        top = tk.Frame(body, bg=C["bg"])
        top.pack(fill="x", padx=18, pady=(14, 0))
        self.group_title = label(top, "All", "title")
        self.group_title.pack(side="left")
        self.group_count = tk.Label(top, text="0", font=(MONO, 8, "bold"), fg=C["muted"], bg=C["field"], padx=7)
        self.group_count.pack(side="left", padx=(10, 0))
        tk.Frame(body, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))

        # 도구 막대
        bar = tk.Frame(body, bg=C["bg"])
        bar.pack(fill="x", padx=18, pady=10)
        self.task_bar = bar
        self.stats_button = ttk.Button(bar, text="📈  Show Stats", command=self.toggle_stats)
        self.stats_button.pack(side="left")
        ttk.Button(bar, text="▤  Task 로그", command=self.open_task_logs).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="🔗  내 크롬 열기", command=lambda: self.engine.run(self.engine.open_my_chrome())).pack(
            side="left", padx=(8, 0))
        search = tk.Frame(bar, bg=C["field"], highlightthickness=1, highlightbackground=C["line"],
                          highlightcolor=C["accent"])
        search.pack(side="left", padx=(8, 0))
        tk.Label(search, text="⌕", font=(FONT, 11), fg=C["faint"], bg=C["field"]).pack(side="left", padx=(10, 2))
        self.search = tk.Entry(search, bg=C["field"], fg=C["text"], insertbackground=C["text"], relief="flat",
                               font=(FONT, 9), width=30, highlightthickness=0)
        self.search.pack(side="left", ipady=6, padx=(2, 10))
        placeholder(self.search, "모든 필드 검색...")
        self.search.bind("<KeyRelease>", lambda _e: self.refresh_tasks())

        ttk.Button(bar, text="+  New Task", style="Accent.TButton", command=self.open_task_dialog).pack(side="right")
        ttk.Button(bar, text="🗑  전체 삭제", style="Danger.TButton", command=self.delete_tasks).pack(
            side="right", padx=(0, 8))
        ttk.Button(bar, text="Stop All", style="Stop.TButton", command=self.stop_all).pack(side="right", padx=(0, 8))
        ttk.Button(bar, text="Start All", style="Start.TButton", command=self.start_all).pack(side="right", padx=(0, 8))

        # Show Stats: 단계별 Task 수 (버튼으로 열고 닫음)
        self.stats_strip = tk.Frame(body, bg=C["bg"])
        self.stats_values = {}
        for key, caption, color in STATS:
            cell = tk.Frame(self.stats_strip, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
            cell.pack(side="left", fill="x", expand=True, padx=(0 if not self.stats_values else 8, 0))
            label(cell, caption, "mono_caption", padx=12).pack(anchor="w", pady=(8, 0))
            self.stats_values[key] = label(cell, "0", "title", fg=color, padx=12)
            self.stats_values[key].pack(anchor="w", pady=(0, 8))
        self.stats_shown = False

        # Task 표
        tk.Frame(body, bg=C["line"], height=1).pack(fill="x")
        columns = (("check", "", 36), ("store", "스토어", 76), ("link", "상품 링크", 200), ("proxy", "프록시", 72),
                   ("release", "발매 예정", 112), ("status", "상태", 176), ("account", "계정", 92),
                   ("action", "동작", 290))
        box, tree = make_tree(body, columns, 12, self.theme)
        box.pack(fill="both", expand=True)
        for column, *_ in columns:
            tree.column(column, stretch=False)
        tree.column("check", anchor="center")

        def fit(event):  # 남는 너비는 모두 상품 링크 칸에 줍니다 (동작 칸이 잘리지 않게)
            others = sum(tree.column(c, "width") for c, *_ in columns if c != "link")
            tree.column("link", width=max(self.theme.px(140), event.width - others - 2))

        tree.bind("<Configure>", fit, add="+")
        self.action_font = tkfont.Font(font=(FONT, 10))  # 표 글꼴 (Theme의 기본 글꼴과 같음)
        tree.heading("check", text=UNCHECKED, anchor="center", command=self.check_all)
        tree.tag_configure("checked", background=C["accent_dim"])
        for tag, color in (("done", C["ok"]), ("fail", C["bad"]), ("active", C["info"]), ("cart", C["warn"]),
                           ("processing", C["orange"]), ("idle", C["text"])):
            tree.tag_configure(tag, foreground=color)
        tree.bind("<Button-1>", self.tree_click)
        tree.bind("<Double-1>", lambda e: self.open_link(tree.identify_row(e.y)))
        self.tree = tree
        self.empty = tk.Label(box, bg=C["bg"], fg=C["muted"], font=(FONT, 9))
        label(body, "  더블클릭·🌐 크롬: 평소 쓰는 크롬에서 상품 열기  ·  진행 기록은 Task가 끝나면 'Task 로그' 폴더에 저장됩니다", "faint").pack(
            side="bottom", anchor="w", padx=18, pady=8)

    def toggle_stats(self):
        self.stats_shown = not self.stats_shown
        if self.stats_shown:
            self.stats_strip.pack(fill="x", padx=18, pady=(0, 12), after=self.task_bar)
            self.stats_button.configure(text="📈  Hide Stats")
            self.refresh_stats()
        else:
            self.stats_strip.pack_forget()
            self.stats_button.configure(text="📈  Show Stats")

    def refresh_stats(self):
        if not getattr(self, "stats_shown", False):
            return
        ids = [p["id"] for _, _, p in self.all_tasks()]
        stages = [self.stage_of(i)[0] for i in ids]
        counts = {
            "total": len(ids),
            "running": sum(1 for i in ids if i in self.active),
            "monitor": stages.count("monitor"),
            "checkout": stages.count("cart") + stages.count("order"),
            "complete": stages.count("complete"),
            "decline": stages.count("decline"),
        }
        for key, value in counts.items():
            self.stats_values[key].configure(text=str(value))

    # ── 그룹 ────────────────────────────────────────────────────

    def refresh_groups(self):
        for child in self.group_list.winfo_children():
            child.destroy()
        tasks = list(self.all_tasks())
        for name in (None, *self.config["groups"]):
            count = sum(1 for _, _, p in tasks if name is None or p.get("group") == name)
            menu = None if name is None else (lambda e, n=name: self.group_menu(e, n))
            parts = self.list_item(self.group_list, name or "All", count, lambda n=name: self.select_group(n), menu)
            self.paint_item(parts, name == self.group)

    def select_group(self, name):
        self.group = name
        self.checked.clear()
        self.refresh_tasks()

    def add_group(self):
        """봇 테마의 그룹 추가 창"""
        dialog = Dialog(self, "Add Group", "+")
        inner = tk.Frame(dialog.body, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=20, pady=18)
        label(inner, "그룹 이름 *", "muted").pack(anchor="w", pady=(0, 6))
        entry = placeholder(ttk.Entry(inner, width=36), "예: 플레이샵 12월 발매")
        entry.pack(fill="x")
        note = label(inner, "같은 그룹으로 묶은 Task는 왼쪽 GROUPS에서 모아 볼 수 있습니다.", "faint")
        note.pack(anchor="w", pady=(6, 0))
        buttons = tk.Frame(inner, bg=C["panel"])
        buttons.pack(fill="x", pady=(18, 0))

        def create(_e=None):
            name = field_value(entry)
            if not name:
                note.configure(text="그룹 이름을 입력해 주세요.", fg=C["bad"])
                return
            if name in self.config["groups"] or name == "All":
                note.configure(text="이미 있는 그룹 이름입니다.", fg=C["bad"])
                return
            self.config["groups"].append(name)
            self.save()
            dialog.win.destroy()
            self.select_group(name)

        ttk.Button(buttons, text="+  추가", style="Accent.TButton", command=create).pack(side="right")
        ttk.Button(buttons, text="취소", command=dialog.win.destroy).pack(side="right", padx=(0, 8))
        dialog.win.bind("<Return>", create)
        dialog.present(entry)

    def group_menu(self, event, name):
        menu = tk.Menu(self.root, tearoff=0, bg=C["field"], fg=C["text"], activebackground=C["accent_dim"],
                       activeforeground=C["accent"], bd=0)
        menu.add_command(label=f"'{name}' 그룹 삭제", command=lambda: self.remove_group(name))
        menu.tk_popup(event.x_root, event.y_root)

    def remove_group(self, name):
        if not messagebox.askyesno("그룹 삭제", f"'{name}' 그룹을 삭제할까요?\n그룹 안의 Task는 지워지지 않고 그룹 없음으로 바뀝니다."):
            return
        self.config["groups"].remove(name)
        for _, _, product in self.all_tasks():
            if product.get("group") == name:
                product.pop("group")
        self.save()
        self.group = None if self.group == name else self.group
        self.refresh_tasks()

    # ── Task 표 ─────────────────────────────────────────────────

    def all_tasks(self):
        """(사이트, 번호, 상품)을 사이트 순서대로 돌려줍니다."""
        for key in cfg.SITES:
            for index, product in enumerate(self.config["sites"][key]["products"]):
                yield key, index, product

    def task_of(self, task_id):
        for site, index, product in self.all_tasks():
            if product["id"] == task_id:
                return site, index, product
        raise KeyError(task_id)

    def stage_of(self, task_id):
        return self.task_stage.get(task_id, ("idle", ""))

    def task_values(self, site, product, checked):
        stage, note = self.stage_of(product["id"])
        text = TASK_VIEW[stage][0] + (f" · {note}" if note else "")
        chosen = product.get("account")
        found = next((a for a in self.accounts.get(site, []) if a["id"] == chosen), None)
        account = acc.display_name(found) if found else (f"{chosen} (삭제됨)" if chosen else "선택 필요")
        proxy = px.mask(px.find(self.proxies, product.get("proxy")))
        actions = ACTIONS_RUNNING if product["id"] in self.active else ACTIONS_IDLE
        link = unquote(product["url"]).replace("https://", "")
        if product.get("size"):
            link = f"[{product['size']}] {link}"
        if product.get("my_chrome"):
            link = f"[내 크롬] {link}"
        if product.get("max_price"):
            link = f"[≤{int(product['max_price']):,}원] {link}"
        return (CHECKED if checked else UNCHECKED, cfg.site_title(site), link, proxy,
                product.get("release_at") or "-", text, account, actions)

    def task_tags(self, task_id, number):
        stripe = "odd" if number % 2 else "even"
        tone = TASK_VIEW[self.stage_of(task_id)[0]][1]
        return ("checked", tone) if task_id in self.checked else (stripe, tone)

    def refresh_tasks(self):
        tree = self.tree
        tree.delete(*tree.get_children())
        query = field_value(self.search).lower()
        shown = 0
        for site, _, product in self.all_tasks():
            if self.group is not None and product.get("group") != self.group:
                continue
            values = self.task_values(site, product, False)
            haystack = " ".join(map(str, values[1:7])) + f" {product['name']} {product.get('group', '')} {product.get('account', '')}"
            if query and query not in haystack.lower():
                continue
            task_id = product["id"]
            tree.insert("", "end", iid=task_id, values=self.task_values(site, product, task_id in self.checked),
                        tags=self.task_tags(task_id, shown))
            shown += 1
        self.checked &= set(tree.get_children())
        everything = shown and len(self.checked) == shown
        tree.heading("check", text=CHECKED if everything else UNCHECKED)
        if shown:
            self.empty.place_forget()
        else:
            self.empty.configure(text="검색 결과가 없습니다" if query else "태스크가 없습니다 · 우측 상단 New Task 로 추가하세요")
            self.empty.place(relx=0.5, y=self.theme.px(70), anchor="n")
        self.group_title.configure(text=self.group or "All")
        self.group_count.configure(text=str(shown))
        self.refresh_groups()
        self.refresh_status()
        if hasattr(self, "proxy_tree"):
            self.refresh_proxies()  # 프록시별 Task 수

    def update_task_row(self, task_id):
        if not self.tree.exists(task_id):
            return
        site, _, product = self.task_of(task_id)
        self.tree.item(task_id, values=self.task_values(site, product, task_id in self.checked),
                       tags=self.task_tags(task_id, self.tree.index(task_id)))

    def set_check(self, task_id, on):
        (self.checked.add if on else self.checked.discard)(task_id)
        self.tree.set(task_id, "check", CHECKED if on else UNCHECKED)
        self.tree.item(task_id, tags=self.task_tags(task_id, self.tree.index(task_id)))

    def tree_click(self, event):
        tree = self.tree
        if tree.identify_region(event.x, event.y) != "cell":
            return None
        task_id, column = tree.identify_row(event.y), tree.identify_column(event.x)
        if not task_id:
            return None
        if column == "#1":
            self.set_check(task_id, task_id not in self.checked)
            everything = len(self.checked) == len(tree.get_children())
            tree.heading("check", text=CHECKED if everything else UNCHECKED)
            return "break"  # 체크칸을 누를 때는 줄 선택이 바뀌지 않게 합니다
        if column == "#8":
            x = tree.bbox(task_id, "action")[0]
            offset = event.x - x - self.theme.px(10)  # 칸 안쪽 여백
            edges, total = [], 0
            for part in ACTION_PARTS:  # 시작 | 수정 | 삭제 | 크롬 의 경계
                total += self.action_font.measure(part)
                edges.append(total - self.theme.px(6))
            if offset < edges[0]:
                self.toggle_task(task_id)
            elif offset < edges[1]:
                self.open_task_dialog(task_id)
            elif offset < edges[2]:
                self.delete_tasks([task_id])
            else:
                self.open_link(task_id)
            return "break"
        return None

    def check_all(self):
        rows = self.tree.get_children()
        on = len(self.checked) < len(rows)
        for task_id in rows:
            self.set_check(task_id, on)
        self.tree.heading("check", text=CHECKED if on and rows else UNCHECKED)

    def open_link(self, task_id):
        if task_id:
            open_in_chrome(self.task_of(task_id)[2]["url"])

    def delete_tasks(self, chosen=None):
        if chosen is None:
            chosen = list(self.checked) or list(self.tree.get_children())
            title = f"체크한 Task {len(chosen)}개" if self.checked else f"지금 목록의 Task {len(chosen)}개 전부"
        else:
            title = "이 Task"
        if not chosen:
            messagebox.showinfo("확인", "삭제할 Task가 없습니다.")
            return
        if any(task_id in self.active for task_id in chosen):
            messagebox.showinfo("확인", "실행 중인 Task는 삭제할 수 없습니다. 먼저 정지해 주세요.")
            return
        names = "\n".join(f"· {self.task_of(i)[2]['name']}" for i in chosen[:15])
        more = f"\n… 외 {len(chosen) - 15}개" if len(chosen) > 15 else ""
        if not messagebox.askyesno("Task 삭제", f"{title}를 삭제할까요?\n\n{names}{more}"):
            return
        removed = set(chosen)
        for key in cfg.SITES:
            products = self.config["sites"][key]["products"]
            products[:] = [p for p in products if p["id"] not in removed]
        for task_id in removed:
            self.task_stage.pop(task_id, None)
        self.checked -= removed
        self.save()
        self.refresh_tasks()
        self.log(f"Task {len(removed)}개를 삭제했습니다.")

    def save(self):
        cfg.write_json(CONFIG, self.config)
        return True

    # ── New / Edit Task 창 ──────────────────────────────────────

    def open_task_dialog(self, task_id=None):
        """task_id가 있으면 그 Task를 수정합니다."""
        editing = None
        if task_id:
            if task_id in self.active:
                messagebox.showinfo("확인", "실행 중인 Task는 수정할 수 없습니다. 먼저 정지해 주세요.")
                return
            editing = self.task_of(task_id)
        scale = self.theme.px
        dialog = Dialog(self, "Edit Task" if editing else "Create Task")
        win = dialog.win
        left = tk.Frame(dialog.body, bg=C["panel"], width=scale(400))
        left.pack(side="left", fill="both", expand=True)
        tk.Frame(dialog.body, bg=C["line"], width=1).pack(side="left", fill="y")
        right = tk.Frame(dialog.body, bg=C["card"], width=scale(290))
        right.pack(side="left", fill="both")
        inner = tk.Frame(left, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=20, pady=18)

        def field(parent, title, widget_factory, required=False, hint=None, top=0, tag=None):
            head = tk.Frame(parent, bg=parent["bg"])
            head.pack(fill="x", pady=(top, 6))
            label(head, title + (" *" if required else ""), "muted").pack(side="left")
            if tag is not None:
                tag.append(label(head, "", "mono_caption", fg=C["accent"]))
                tag[0].pack(side="right")
            widget = widget_factory(parent)
            widget.pack(fill="x")
            if hint:
                width = scale(360) if parent is inner else scale(250)
                label(parent, hint, "faint", wraplength=width).pack(fill="x", pady=(6, 0))
            return widget

        titles = [cfg.site_title(k) for k in cfg.SITES]
        keys = dict(zip(titles, cfg.SITES))
        store_tag = []  # 스토어 칸 오른쪽 위의 도메인 표시
        store = field(inner, "스토어", lambda p: ttk.Combobox(p, values=titles, state="readonly", width=40),
                      tag=store_tag)
        url = placeholder(field(inner, "상품 입력", lambda p: ttk.Entry(p), required=True, top=16),
                          "상품 URL (https://…) · 무신사·KREAM은 상품번호만 넣어도 됩니다")
        size = placeholder(field(inner, "사이즈", lambda p: ttk.Entry(p), top=16,
                                 hint="사이트에 보이는 글자 그대로 (예: 36, 270, M). 무신사에서 옵션이 2단계면 '색상/사이즈' (예: Black/L)"),
                           "사이즈가 없는 상품이면 비워 두세요")
        # 희망가(최대 가격): KREAM처럼 가격이 바뀌는 스토어에서만 보입니다
        price_box = tk.Frame(inner, bg=inner["bg"])
        price_box.pack(fill="x")
        price_inner = tk.Frame(price_box, bg=inner["bg"])
        max_price = placeholder(field(price_inner, "희망가 (최대 가격, 선택)", lambda p: ttk.Entry(p), top=16,
                                      hint="즉시 구매가가 이 금액 이하일 때만 삽니다. 비우면 매물이 뜨는 즉시 삽니다. "
                                           "사이즈를 비우면 이 금액 안에서 가장 싼 사이즈를 고릅니다."),
                                "예: 150000")
        name = placeholder(field(inner, "상품 이름", lambda p: ttk.Entry(p), top=16), "비우면 링크에서 자동으로 만듭니다")
        payment = field(inner, "결제수단", lambda p: ttk.Combobox(p, state="readonly"), top=16)
        release_holder = []  # 발매 예정 칸은 오른쪽에서 만들어지므로 나중에 넣습니다
        stock_holder = []  # 재고 보기 버튼 (스토어에 따라 보이고 숨김)
        account = field(inner, "계정", lambda p: ttk.Combobox(p, state="readonly"), required=True, top=16,
                        hint="계정 하나 = Chrome 창 하나 = Task 하나. 이 계정 창에서 로그인부터 결제까지 진행합니다.")
        account_ids = {}  # 목록에 보이는 글자 → 아이디

        def store_changed(_e=None, keep=None):
            store_tag[0].configure(text=cfg.SITES[keys[store.get()]]["domain"])
            payment.configure(values=[cfg.payment_of(keys[store.get()])])
            if stock_holder:  # 재고 보기는 지원하는 스토어(무신사)에서만 보입니다
                if hasattr(self.site_module(keys[store.get()]), "stock_counts"):
                    stock_holder[0].pack(anchor="w", pady=(14, 0))
                else:
                    stock_holder[0].pack_forget()
            if getattr(self.site_module(keys[store.get()]), "PRICE_LIMIT", False):
                price_inner.pack(fill="x")
            else:
                price_inner.pack_forget()
            payment.set(cfg.payment_of(keys[store.get()]))
            account_ids.clear()
            for a in self.accounts.get(keys[store.get()], []):
                account_ids[f"{a['name']} ({a['id']})" if a.get("name") else a["id"]] = a["id"]
            labels = list(account_ids)
            account.configure(values=labels or [NO_ACCOUNT])
            keep_label = next((k for k, v in account_ids.items() if v == keep), None)
            account.set(keep_label or (labels[0] if labels else NO_ACCOUNT))

        store.bind("<<ComboboxSelected>>", store_changed)

        side = tk.Frame(right, bg=C["card"])
        side.pack(fill="both", expand=True, padx=18, pady=18)
        top = tk.Frame(side, bg=C["card"])
        top.pack(fill="x", pady=(0, 14))
        tk.Label(top, text="◎", font=(FONT, 10, "bold"), fg=C["accent"], bg=C["card"]).pack(side="left")
        label(top, "  태스크 설정", "body", font=(FONT, 10, "bold")).pack(side="left")
        group = field(side, "그룹", lambda p: ttk.Combobox(p, values=[NO_GROUP, *self.config["groups"]],
                                                         state="readonly", width=28))
        proxy_ids = {LOCAL: None, **{f"{p.get('name') or px.address(p)}": p["id"] for p in self.proxies}}
        proxy = field(side, "프록시", lambda p: ttk.Combobox(p, values=list(proxy_ids), state="readonly"), top=16,
                      hint="감시·결제를 이 프록시로 합니다. 네이버페이·네이버 로그인은 본인인증을 피하려고 항상 local로 접속합니다.")
        release = placeholder(field(side, "발매 예정 (선택)", lambda p: ttk.Entry(p), top=16,
                                    hint="비워두면 시작하자마자 감시합니다. 지정하면 그 시각(분 단위)에 바로 확인합니다."),
                              "2026-12-01 10:00")
        release_holder.append(release)
        my_chrome = tk.BooleanVar(value=False)
        ttk.Checkbutton(side, text="내 크롬 창에서 실행", variable=my_chrome).pack(anchor="w", pady=(16, 0))
        label(side, "'🔗 내 크롬 열기'로 연 크롬(화면에 보임)에 새 창을 열어 진행합니다. 그 창에서 한 번 로그인해 두면 "
                    "그대로 씁니다. 프록시는 쓰지 않고, 같은 스토어는 한 번에 Task 하나만 돌아갑니다.",
              "faint", wraplength=scale(250)).pack(fill="x", pady=(6, 0))
        stock_button = ttk.Button(inner, text="📦  재고 보기 (옵션별 남은 개수)",
                                  command=lambda: self.show_stock(win, keys[store.get()], url, size))
        stock_holder.append(stock_button)
        if ai.on("extract"):
            ttk.Button(inner, text="✦  AI로 이름·발매 시각·사이즈 채우기",
                       command=lambda: self.ai_fill(win, url, size, name, release_holder[0])).pack(
                anchor="w", pady=(14, 0))
        count = tk.IntVar(value=1)  # 태스크 수량 (새로 만들 때만)
        if not editing:
            label(side, "태스크 수량", "muted").pack(anchor="w", pady=(16, 6))
            stepper = tk.Frame(side, bg=C["field"], highlightthickness=1, highlightbackground=C["line"])
            stepper.pack(fill="x")

            def step(delta):
                count.set(max(1, min(cfg.MAX_TASKS, count.get() + delta)))

            for text, delta, where in (("−", -1, "left"), ("+", 1, "right")):
                button = tk.Label(stepper, text=text, font=(FONT, 11, "bold"), fg=C["muted"], bg=C["field"],
                                  width=3, cursor="hand2")
                button.pack(side=where, ipady=3)
                button.bind("<Button-1>", lambda _e, d=delta: step(d))
            tk.Label(stepper, textvariable=count, font=(MONO, 10, "bold"), fg=C["text"], bg=C["field"]).pack(
                side="left", fill="x", expand=True)
            label(side, "같은 설정으로 여러 개를 만듭니다. 고른 계정부터 이 스토어의 다른 계정을 차례로 하나씩 씁니다.",
                  "faint", wraplength=scale(250)).pack(fill="x", pady=(6, 0))

        if editing:
            site, _, product = editing
            store.set(cfg.site_title(site))
            store_changed(keep=product.get("account"))
            set_field(url, product["url"])
            set_field(size, product.get("size", ""))
            set_field(max_price, str(product.get("max_price", "")))
            set_field(name, product["name"])
            group.set(product.get("group") or NO_GROUP)
            proxy.set(next((k for k, v in proxy_ids.items() if v and v == product.get("proxy")), LOCAL))
            set_field(release, product.get("release_at", ""))
            my_chrome.set(bool(product.get("my_chrome")))
        else:
            store.set(titles[0])
            store_changed()
            group.set(self.group if self.group else NO_GROUP)
            proxy.set(LOCAL)

        def submit(_e=None):
            site = keys[store.get()]
            link = cfg.normalize_product(site, field_value(url))
            if not cfg.is_product_url(site, link):
                messagebox.showerror("확인", f"{store.get()}의 https 상품 링크를 입력해 주세요.\n"
                                           f"(예: https://{cfg.SITES[site]['domain']}/…)", parent=win)
                return
            if account.get() not in account_ids:
                messagebox.showerror("확인", "Account에서 이 스토어의 계정을 먼저 추가해 주세요.", parent=win)
                return
            first = account_ids[account.get()]
            others = [p for _, _, p in self.all_tasks() if not editing or p["id"] != editing[2]["id"]]
            wanted = 1 if editing else count.get()
            if not editing and len(others) + wanted > cfg.MAX_TASKS:
                messagebox.showerror("확인", f"Task는 사이트를 통틀어 최대 {cfg.MAX_TASKS}개까지 만들 수 있습니다.\n"
                                           f"(지금 {len(others)}개) 먼저 다른 Task를 삭제하거나 태스크 수량을 줄여 주세요.",
                                     parent=win)
                return

            def taken(user_id):
                return any(p["url"] == link and p.get("account") == user_id and p.get("size", "") == field_value(size)
                           for p in others)

            if taken(first):
                messagebox.showerror("확인", "같은 계정·같은 링크·같은 사이즈의 Task가 이미 있습니다.", parent=win)
                return
            pool = [first] + [a["id"] for a in self.accounts.get(site, []) if a["id"] != first and not taken(a["id"])]
            if len(pool) < wanted:
                messagebox.showerror("확인", f"태스크 {wanted}개에 쓸 계정이 모자랍니다. (쓸 수 있는 계정 {len(pool)}개)\n"
                                           "계정 하나 = Task 하나라서, Account에서 계정을 더 추가해 주세요.", parent=win)
                return
            limit = field_value(max_price).replace(",", "").replace("원", "").strip()
            if not getattr(self.site_module(site), "PRICE_LIMIT", False):
                limit = ""
            if limit and not limit.isdigit():
                messagebox.showerror("확인", "희망가는 숫자로만 입력해 주세요. (예: 150000)", parent=win)
                return
            try:
                when = rel.parse_release(field_value(release))
            except ValueError:
                messagebox.showerror("확인", "발매 예정은 2026-12-01 10:00 형식으로 입력해 주세요.", parent=win)
                return
            for user_id in pool[:wanted]:
                product = editing[2] if editing else {"id": uuid.uuid4().hex[:8]}
                product.update({"name": field_value(name) or guess_name(link), "url": link, "account": user_id})
                for key, value in (("group", group.get() if group.get() != NO_GROUP else ""),
                                   ("size", field_value(size)), ("max_price", int(limit) if limit else ""),
                                   ("proxy", proxy_ids.get(proxy.get()) or ""),
                                   ("release_at", rel.format_release(when) if when else ""),
                                   ("my_chrome", True if my_chrome.get() else "")):
                    if value:
                        product[key] = value
                    else:
                        product.pop(key, None)
                if editing and editing[0] != site:  # 스토어를 바꾸면 그 스토어 목록으로 옮깁니다
                    self.config["sites"][editing[0]]["products"].remove(product)
                if not editing or editing[0] != site:
                    self.config["sites"][site]["products"].append(product)
                self.task_stage.pop(product["id"], None)
                self.log(f"Task {'수정' if editing else '추가'}: [{cfg.site_title(site)}] {product['name']} · {user_id}")
            self.save()
            self.refresh_tasks()
            win.destroy()

        tk.Frame(side, bg=C["card"]).pack(fill="both", expand=True)
        ttk.Button(side, text="✓  저장" if editing else "+  생성", style="Accent.TButton", command=submit).pack(
            fill="x", pady=(18, 0), ipady=4)
        win.bind("<Return>", submit)
        dialog.present(url)

    # ── Task 실행 ───────────────────────────────────────────────

    def ready_to_run(self, task_ids=()) -> bool:
        if not self.apply_webhooks(require_monitor=True):
            self.show("settings")
            return False
        needs_naver = any(cfg.payment_of(self.task_of(t)[0]) == "네이버페이" for t in task_ids)
        if needs_naver and self.naver_state != "in":
            messagebox.showerror("확인", "Setting에서 네이버페이용 네이버 계정에 먼저 로그인해 주세요.")
            self.show("settings")
            return False
        return True

    def start_task(self, task_id, checked=True):
        if task_id in self.active:
            return
        if checked and not self.ready_to_run([task_id]):
            return
        site, _, product = self.task_of(task_id)
        task = {**copy.deepcopy(product), "site": site}
        self.active.add(task_id)
        self.task_stage[task_id] = ("check", "창 여는 중")
        self.update_task_row(task_id)
        self.refresh_status()
        proxy = copy.deepcopy(px.find(self.proxies, product.get("proxy")))
        self.engine.run(self.engine.start_task(task, copy.deepcopy(self.config["sites"][site]), proxy))

    def stop_task(self, task_id):
        self.engine.run(self.engine.stop_task(task_id))

    def toggle_task(self, task_id):
        (self.stop_task if task_id in self.active else self.start_task)(task_id)

    def start_all(self):
        targets = [t for t in (list(self.checked) or self.tree.get_children()) if t not in self.active]
        if not targets:
            messagebox.showinfo("확인", "시작할 Task가 없습니다.")
            return
        if not self.ready_to_run(targets):
            return
        for task_id in targets:
            self.start_task(task_id, checked=False)
        self.log(f"Task {len(targets)}개를 시작했습니다.")

    def stop_all(self):
        self.engine.run(self.engine.stop_all())

    def open_task_logs(self):
        folder = LOGS / "tasks"
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    # ── Account 화면 ─────────────────────────────────────────────

    def build_accounts_page(self, parent):
        panel, body = self.page(parent, "accounts")
        self.account_stats = self.panel_head(panel, "Account", (
            ("accounts", "accounts", C["ok"]), ("online", "online", C["ok"]), ("stores", "stores", C["muted"])))
        label(panel, "STORES", "caps").pack(anchor="w", padx=16, pady=(22, 6))
        stores = tk.Frame(panel, bg=C["panel"])
        stores.pack(fill="x", padx=8)
        for key in cfg.SITES:
            self.store_items[key] = self.list_item(stores, cfg.site_title(key), 0, lambda k=key: self.select_store(k))
        wrapping(label(panel, "accounts.json에 비밀번호가 저장됩니다. 절대 공유하지 마세요.", "faint")).pack(
            side="bottom", fill="x", padx=16, pady=12)

        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        for key in cfg.SITES:
            self.make_account_detail(body, key).grid(row=0, column=0, sticky="nsew")
        self.select_store(self.store)

    def select_store(self, key):
        self.store = key
        self.account_views[key]["page"].tkraise()
        for name, parts in self.store_items.items():
            self.paint_item(parts, name == key)

    def make_account_detail(self, parent, key):
        info = cfg.SITES[key]
        page = tk.Frame(parent, bg=C["bg"])
        top = tk.Frame(page, bg=C["bg"])
        top.pack(fill="x", padx=18, pady=(14, 0))
        label(top, info["title"], "title").pack(side="left")
        label(top, f"  {info['domain']}", "muted").pack(side="left", pady=(4, 0))
        tk.Frame(page, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))

        content = tk.Frame(page, bg=C["bg"])
        content.pack(fill="both", expand=True, padx=18, pady=16)
        content.columnconfigure(0, weight=7, uniform="col")
        content.columnconfigure(1, weight=4, uniform="col")
        content.rowconfigure(0, weight=1)

        frame, _, inner = card(content, f"{info['title']} 계정",
                               f"최대 {acc.MAX_ACCOUNTS}개 · 로그인은 Task를 시작할 때 자동으로 합니다")
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        columns = (("order", "#", 30), ("id", "아이디", 120), ("password", "비밀번호", 70),
                   ("state", "로그인 상태", 150), ("ext", "", 62), ("name", "이름", 110))
        box, tree = make_tree(inner, columns, 10, self.theme, bg=C["card"])
        tree.tag_configure("even", background=C["card"])
        tree.tag_configure("odd", background=C["row"])
        buttons = tk.Frame(inner, bg=C["card"])
        buttons.pack(side="bottom", fill="x", pady=(14, 0))
        label(buttons, "이름 칸을 더블클릭해서 이름을 넣으세요 · 여러 개 선택: Ctrl/Shift + 클릭", "faint").pack(side="left")
        ttk.Button(buttons, text="선택 삭제", command=lambda: self.remove_accounts(key)).pack(side="right")
        box.pack(fill="both", expand=True)
        for tag, color in (("in", C["ok"]), ("fail", C["bad"]), ("checking", C["info"]), ("idle", C["muted"])):
            tree.tag_configure(tag, foreground=color)
        tree.bind("<Button-1>", lambda e, k=key: self.account_click(k, e))
        tree.bind("<Double-1>", lambda e, k=key: self.edit_account_name(k, e))

        side = tk.Frame(content, bg=C["bg"])
        side.grid(row=0, column=1, sticky="nsew")
        frame, _, inner = card(side, "계정 추가", "아이디:비밀번호 · 한 줄에 한 계정")
        frame.pack(fill="x")
        entry = tk.Text(
            inner, height=6, bg=C["field"], fg=C["text"], insertbackground=C["text"], relief="flat",
            font=(FONT, 10), padx=10, pady=8, highlightthickness=1, highlightbackground=C["line"],
            highlightcolor=C["accent"], selectbackground=C["accent_dim"],
        )
        entry.pack(fill="x")
        ttk.Button(inner, text="+  계정 추가", style="Accent.TButton", command=lambda: self.add_accounts(key)).pack(
            anchor="e", pady=(12, 0))

        frame, _, inner = card(side, "동작 방식")
        frame.pack(fill="x", pady=(12, 0))
        for number, text in enumerate((
            "여기는 계정(아이디·비밀번호·이름)을 저장하는 곳입니다. 미리 로그인할 필요가 없습니다.",
            "Task를 시작하면 그 계정으로 화면 없이 로그인하고 바로 상품을 확인합니다. 로그인 상태 칸에 결과가 보입니다.",
            "계정 하나 = Chrome 창 하나 = Task 하나입니다.",
            "이름은 Tasks 표의 '계정' 칸에 보입니다. 어떤 계정으로 샀는지 알아보기 쉽게 넣어 주세요.",
            "'⚙ 확장'을 누르면 그 계정 창이 화면에 뜨고 확장 프로그램(easyPay 등) 설정이 열립니다. "
            "계정마다 한 번 설정해 두면 계속 남습니다.",
        ), 1):
            row = tk.Frame(inner, bg=C["card"])
            row.pack(fill="x", pady=3)
            tk.Label(row, text=str(number), font=(FONT, 8, "bold"), fg=C["accent"], bg=C["accent_dim"],
                     width=2).pack(side="left", anchor="n", pady=2)
            wrapping(label(row, text, "muted")).pack(side="left", padx=(10, 0), fill="x", expand=True)

        self.account_views[key] = {"page": page, "tree": tree, "input": entry}
        self.refresh_accounts(key)
        return page

    # ── Proxy 화면 ───────────────────────────────────────────────

    def build_proxies_page(self, parent):
        panel, body = self.page(parent, "proxies")
        self.proxy_stats = self.panel_head(panel, "Proxy", (
            ("proxies", "proxies", C["ok"]), ("used", "in use", C["muted"]), ("ok", "ok", C["ok"])))
        label(panel, "적용 방식", "caps").pack(anchor="w", padx=16, pady=(22, 6))
        for text in ("Task를 만들 때 프록시를 고르면 그 Task의 감시·결제가 이 프록시로 접속합니다.",
                     "고르지 않으면 local(이 PC 인터넷)로 접속하고, Tasks 표에 local로 보입니다.",
                     "네이버페이·네이버 로그인은 본인인증을 피하려고 프록시를 지정해도 항상 local로 접속합니다."):
            label(panel, f"·  {text}", "muted", wraplength=self.theme.px(196)).pack(anchor="w", padx=16, pady=3)
        wrapping(label(panel, "proxies.json에 프록시 비밀번호가 저장됩니다. 절대 공유하지 마세요.", "faint")).pack(
            side="bottom", fill="x", padx=16, pady=12)

        top = tk.Frame(body, bg=C["bg"])
        top.pack(fill="x", padx=18, pady=(14, 0))
        label(top, "Proxy", "title").pack(side="left")
        ttk.Button(top, text="전체 테스트", style="Accent.TButton", command=lambda: self.test_proxies(all_=True)).pack(
            side="right")
        tk.Frame(body, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))
        content = tk.Frame(body, bg=C["bg"])
        content.pack(fill="both", expand=True, padx=18, pady=16)
        content.columnconfigure(0, weight=7, uniform="col")
        content.columnconfigure(1, weight=4, uniform="col")
        content.rowconfigure(0, weight=1)

        frame, _, inner = card(content, "프록시 목록", "이름 칸을 더블클릭해서 알아보기 쉬운 이름을 넣을 수 있습니다")
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        columns = (("order", "#", 34), ("address", "주소", 170), ("auth", "인증", 90), ("tasks", "Task", 50),
                   ("check", "테스트", 100), ("name", "이름", 110))
        box, tree = make_tree(inner, columns, 10, self.theme, bg=C["card"])
        tree.tag_configure("even", background=C["card"])
        tree.tag_configure("odd", background=C["row"])
        tree.tag_configure("good", foreground=C["ok"])
        tree.tag_configure("bad", foreground=C["bad"])
        buttons = tk.Frame(inner, bg=C["card"])
        buttons.pack(side="bottom", fill="x", pady=(14, 0))
        label(buttons, "테스트: 프록시로 쇼핑몰에 접속되는지 확인", "faint").pack(side="left")
        ttk.Button(buttons, text="선택 삭제", command=self.remove_proxies).pack(side="right")
        ttk.Button(buttons, text="선택 테스트", command=self.test_proxies).pack(side="right", padx=(0, 8))
        box.pack(fill="both", expand=True)
        tree.bind("<Double-1>", self.edit_proxy_name)
        self.proxy_tree = tree

        frame, _, inner = card(content, "프록시 추가", "한 줄에 하나 · host:port 또는 host:port:아이디:비밀번호")
        frame.grid(row=0, column=1, sticky="new")
        self.proxy_input = tk.Text(
            inner, height=8, bg=C["field"], fg=C["text"], insertbackground=C["text"], relief="flat",
            font=(MONO, 9), padx=10, pady=8, highlightthickness=1, highlightbackground=C["line"],
            highlightcolor=C["accent"], selectbackground=C["accent_dim"],
        )
        self.proxy_input.pack(fill="x")
        ttk.Button(inner, text="+  프록시 추가", style="Accent.TButton", command=self.add_proxies).pack(
            anchor="e", pady=(12, 0))
        self.refresh_proxies()

    def proxy_users(self, proxy_id):
        return [p for _, _, p in self.all_tasks() if p.get("proxy") == proxy_id]

    def refresh_proxies(self):
        tree = self.proxy_tree
        tree.delete(*tree.get_children())
        for number, proxy in enumerate(self.proxies, 1):
            ok, detail = self.proxy_checks.get(proxy["id"], (None, "-"))
            mark = "" if ok is None else ("✔ " if ok else "✕ ")
            tags = ["odd" if number % 2 == 0 else "even"] + ([] if ok is None else ["good" if ok else "bad"])
            tree.insert("", "end", iid=proxy["id"], tags=tags, values=(
                number, px.address(proxy), proxy.get("username") or "-", len(self.proxy_users(proxy["id"])),
                mark + detail, proxy.get("name") or NAME_HINT))
        used = sum(1 for proxy in self.proxies if self.proxy_users(proxy["id"]))
        good = sum(1 for ok, _ in self.proxy_checks.values() if ok)
        self.proxy_stats["proxies"].configure(text=str(len(self.proxies)))
        self.proxy_stats["used"].configure(text=str(used))
        self.proxy_stats["ok"].configure(text=str(good))

    def store_proxies(self):
        px.save(BASE, self.proxies)
        self.refresh_proxies()
        if hasattr(self, "tree"):
            self.refresh_tasks()

    def add_proxies(self):
        new, bad = px.parse_lines(self.proxy_input.get("1.0", "end"))
        if bad:
            messagebox.showerror("확인", "host:port 또는 host:port:아이디:비밀번호 형식이 아닌 줄이 있습니다.\n"
                                 + "\n".join(line[:50] for line in bad))
            return
        if not new:
            messagebox.showerror("확인", "프록시를 입력해 주세요.")
            return
        known = {px.address(p) for p in self.proxies}
        fresh = [p for p in new if px.address(p) not in known]
        self.proxies.extend(fresh)
        self.store_proxies()
        self.proxy_input.delete("1.0", "end")
        skipped = len(new) - len(fresh)
        self.log(f"프록시 {len(fresh)}개를 추가했습니다." + (f" (이미 있는 {skipped}개는 건너뜀)" if skipped else ""))

    def remove_proxies(self):
        chosen = set(self.proxy_tree.selection())
        if not chosen:
            return
        users = [p for _, _, p in self.all_tasks() if p.get("proxy") in chosen]
        if any(p["id"] in self.active for p in users):
            messagebox.showinfo("확인", "실행 중인 Task가 쓰는 프록시입니다. 먼저 Task를 정지해 주세요.")
            return
        note = f"\n이 프록시를 쓰는 Task {len(users)}개는 local로 바뀝니다." if users else ""
        if not messagebox.askyesno("프록시 삭제", f"프록시 {len(chosen)}개를 삭제할까요?{note}"):
            return
        for product in users:
            product.pop("proxy", None)
        self.save()
        self.proxies = [p for p in self.proxies if p["id"] not in chosen]
        for proxy_id in chosen:
            self.proxy_checks.pop(proxy_id, None)
        self.store_proxies()

    def test_proxies(self, all_=False):
        chosen = [p for p in self.proxies if all_ or p["id"] in self.proxy_tree.selection()]
        if not chosen:
            messagebox.showinfo("확인", "테스트할 프록시를 선택해 주세요.")
            return
        for proxy in chosen:
            self.proxy_checks[proxy["id"]] = (None, "테스트 중…")
        self.refresh_proxies()

        async def run():
            results = await asyncio.gather(*(asyncio.to_thread(px.check, p) for p in chosen))
            for proxy, result in zip(chosen, results):
                self.emit("proxy_check", (proxy["id"], result))

        self.engine.run(run())

    def edit_proxy_name(self, event):
        tree = self.proxy_tree
        if tree.identify_region(event.x, event.y) != "cell" or tree.identify_column(event.x) != "#6":
            return None
        proxy_id = tree.identify_row(event.y)
        proxy = px.find(self.proxies, proxy_id)
        if not proxy:
            return None
        x, y, width, height = tree.bbox(proxy_id, "name")
        entry = tk.Entry(tree, bg=C["field"], fg=C["text"], insertbackground=C["text"], relief="flat",
                         font=(FONT, 10), highlightthickness=1, highlightcolor=C["accent"],
                         highlightbackground=C["accent"])
        entry.insert(0, proxy.get("name", ""))
        entry.place(x=x, y=y, width=max(width, self.theme.px(120)), height=height)
        entry.focus_set()

        def save(_e=None):
            if not entry.winfo_exists():
                return
            name = entry.get().strip()
            entry.destroy()
            if name:
                proxy["name"] = name
            else:
                proxy.pop("name", None)
            self.store_proxies()

        entry.bind("<Return>", save)
        entry.bind("<FocusOut>", save)
        entry.bind("<Escape>", lambda _e: entry.destroy())
        return "break"

    # ── Setting 화면 ─────────────────────────────────────────────

    def build_settings_page(self, parent, secrets):
        panel, body = self.page(parent, "settings")
        head = tk.Frame(panel, bg=C["panel"])
        head.pack(fill="x", padx=16, pady=(18, 0))
        label(head, "Setting", "title").pack(anchor="w")
        label(head, "결제 계정 · 봇 정보 · 알림", "mono_caption").pack(anchor="w", pady=(6, 0))
        label(panel, "BOT", "caps").pack(anchor="w", padx=16, pady=(22, 6))
        for key, value in (("버전", cfg.APP_VERSION), ("이름", cfg.APP_NAME)):
            row = tk.Frame(panel, bg=C["panel"])
            row.pack(fill="x", padx=16, pady=4)
            label(row, key, "muted", width=6).pack(side="left")
            value_label = label(row, value, "body")
            value_label.pack(side="left")
            if key == "버전":
                value_label.configure(fg=C["accent"], font=(MONO, 10, "bold"))
        label(panel, "DATA", "caps").pack(anchor="w", padx=16, pady=(22, 6))
        label(panel, "Task 진행 기록은 끝날 때마다 파일로 저장됩니다.", "muted", wraplength=self.theme.px(200)).pack(
            anchor="w", padx=16)
        ttk.Button(panel, text="Task 로그 폴더", command=self.open_task_logs).pack(anchor="w", padx=16, pady=(10, 0))
        ttk.Button(panel, text="전체 로그 폴더", command=self.open_logs).pack(anchor="w", padx=16, pady=(6, 0))

        top = tk.Frame(body, bg=C["bg"])
        top.pack(fill="x", padx=18, pady=(14, 0))
        label(top, "Setting", "title").pack(side="left")
        tk.Frame(body, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))
        content = self.scrolling(body)  # 카드가 많아 화면보다 길면 휠로 내려 봅니다

        content.columnconfigure(0, weight=1, uniform="col")
        content.columnconfigure(1, weight=1, uniform="col")
        left_col = tk.Frame(content, bg=C["bg"])
        left_col.grid(row=0, column=0, sticky="new", padx=(0, 12))
        right_col = tk.Frame(content, bg=C["bg"])
        right_col.grid(row=0, column=1, sticky="new")

        # 네이버페이 계정
        frame, right, inner = card(left_col, "네이버페이 계정", "모든 Task가 네이버페이 결제에 이 네이버 계정을 씁니다")
        frame.pack(fill="x")
        self.naver_label = tk.Label(right, font=(FONT, 9, "bold"), padx=12, pady=5)
        self.naver_label.pack(side="right")
        row = tk.Frame(inner, bg=C["card"])
        row.pack(fill="x")
        wrapping(label(row, "'네이버 로그인'을 누르면 네이버 로그인 창이 열립니다. 직접 로그인하면 로그인 정보가 저장되고, "
                            "Task를 시작할 때마다 계정 창에 연결됩니다. 결제 비밀번호는 키패드가 뜨면 직접 입력합니다.",
                       "muted")).pack(side="left", fill="x", expand=True)
        buttons = tk.Frame(inner, bg=C["card"])
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="네이버 로그인", style="Accent.TButton",
                   command=lambda: self.engine.run(self.engine.naver_login())).pack(side="right")
        ttk.Button(buttons, text="연결 해제", command=self.naver_logout).pack(side="right", padx=(0, 8))

        # 확장 프로그램
        frame, right, inner = card(left_col, "확장 프로그램", "봇이 여는 모든 Chrome 창(로그인·Task·네이버)에 설치합니다")
        frame.pack(fill="x", pady=(12, 0))
        self.extension_label = label(inner, "", "body", wraplength=self.theme.px(440))
        self.extension_label.pack(fill="x")
        wrapping(label(inner, "확장 프로그램 폴더(manifest.json이 있는 폴더)를 고르세요. 다음에 여는 창부터 적용됩니다. "
                              "확장 프로그램 안의 설정(라이선스 등)은 창마다 따로 저장됩니다.", "faint")).pack(
            fill="x", pady=(6, 0))
        buttons = tk.Frame(inner, bg=C["card"])
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="폴더 추가", style="Accent.TButton", command=self.add_extension).pack(side="right")
        ttk.Button(buttons, text="모두 빼기", command=self.clear_extensions).pack(side="right", padx=(0, 8))
        self.refresh_extensions()

        # 결제 확장 활성화 (easyPay 등 — 10개 창 모두 자동으로 켜 줌)
        frame, _, inner = card(left_col, "결제 확장 자동 켜기", "활성화 키·PIN을 넣으면 모든 Task 창에서 자동으로 켜집니다")
        frame.pack(fill="x", pady=(12, 0))
        for key, title, hint in (
            ("extension_license", "활성화 키", "easyPay 라이선스 키 (예: 0123789). 10개 창을 전부 활성화합니다."),
            ("npay_pin", "네이버페이 간편비밀번호", "키패드에 자동으로 입력할 6자리. 키패드가 뜨면 START 없이 바로 입력됩니다."),
        ):
            block = tk.Frame(inner, bg=C["card"])
            block.pack(fill="x", pady=(2, 8))
            label(block, title, "body", font=(FONT, 10, "bold")).pack(anchor="w")
            label(block, hint, "muted").pack(anchor="w", pady=(2, 6))
            entry = ttk.Entry(block, show="•")
            entry.insert(0, secrets[key])
            entry.pack(fill="x")
            self.fields[key] = entry
        bottom = tk.Frame(inner, bg=C["card"])
        bottom.pack(fill="x", pady=(10, 0))
        self.ext_note = label(bottom, "", "muted")
        self.ext_note.pack(side="left")
        ttk.Button(bottom, text="저장", style="Accent.TButton", command=self.save_extension_auth).pack(side="right")
        wrapping(label(inner, "secrets.json에 저장됩니다. 절대 공유하지 마세요. (배포용 복사본에는 들어가지 않습니다)", "faint")).pack(
            fill="x", pady=(8, 0))

        # 창 데이터 정리 (결제 확장 자동 켜기 옆 — 오른쪽 열 위에 둡니다)
        frame, _, inner = card(right_col, "창 데이터 정리", "10개 Chrome 창에 쌓이는 캐시·쿠키를 주기적으로 지웁니다")
        frame.pack(fill="x")
        row = tk.Frame(inner, bg=C["card"])
        row.pack(fill="x")
        label(row, "정리 주기", "muted").pack(side="left")
        self.clean_entry = ttk.Entry(row, width=6)
        self.clean_entry.insert(0, str(self.config["clean_interval_hours"]))
        self.clean_entry.pack(side="left", padx=(8, 4))
        label(row, "시간마다 (Task 시작 시 확인 · 쿠키를 지워도 다시 로그인합니다)", "muted").pack(side="left")
        buttons = tk.Frame(inner, bg=C["card"])
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="지금 모두 정리", command=self.clean_now).pack(side="right")
        ttk.Button(buttons, text="주기 저장", style="Accent.TButton", command=self.save_clean_interval).pack(
            side="right", padx=(0, 8))

        # 웹훅
        frame, right, inner = card(right_col, "디스코드 웹훅", "채널 설정 → 연동 → 웹후크 → 웹후크 URL 복사")
        frame.pack(fill="x", pady=(12, 0))
        self.show_secrets = tk.BooleanVar(value=False)
        ttk.Checkbutton(right, text="주소 보기", variable=self.show_secrets, command=self.toggle_secrets).pack(side="right")
        for index, (key, title, help_text) in enumerate(WEBHOOKS):
            block = tk.Frame(inner, bg=C["card"])
            block.pack(fill="x", pady=(8 if index else 4, 8))
            row = tk.Frame(block, bg=C["card"])
            row.pack(fill="x")
            label(row, title, "body", font=(FONT, 10, "bold")).pack(side="left")
            ttk.Button(row, text="테스트", command=lambda k=key: self.test_webhook(k)).pack(side="right")
            label(block, help_text, "muted").pack(anchor="w", pady=(2, 8))
            entry = ttk.Entry(block, show="•")
            entry.insert(0, secrets[key])
            entry.pack(fill="x")
            self.fields[key] = entry
            if index == 0:
                tk.Frame(inner, bg=C["line"], height=1).pack(fill="x", pady=(10, 4))
        bottom = tk.Frame(inner, bg=C["card"])
        bottom.pack(fill="x", side="bottom", pady=(16, 0))
        self.settings_note = label(bottom, "", "muted")
        self.settings_note.pack(side="left")
        ttk.Button(bottom, text="저장", style="Accent.TButton", command=self.save_webhooks).pack(side="right")

        # 깃허브 자동 업데이트
        frame, right, inner = card(right_col, "업데이트", f"지금 버전 {cfg.APP_VERSION} · 깃허브 저장소에서 새 버전을 받아옵니다")
        frame.pack(fill="x", pady=(12, 0))
        self.update_fields = {}
        for key, title, hint, show in (
            ("github_repo", "저장소", "아이디/저장소이름 (예: ddochi88/chittochi)", ""),
            ("github_token", "깃허브 토큰", "비공개 저장소면 필요: 깃허브 → Settings → Developer settings → Fine-grained tokens"
                                        " → 이 저장소만 · Contents: Read-only", "•"),
        ):
            block = tk.Frame(inner, bg=C["card"])
            block.pack(fill="x", pady=(2, 8))
            label(block, title, "body", font=(FONT, 10, "bold")).pack(anchor="w")
            wrapping(label(block, hint, "muted")).pack(fill="x", pady=(2, 6))
            entry = ttk.Entry(block, show=show)
            entry.insert(0, secrets[key])
            entry.pack(fill="x")
            self.update_fields[key] = entry
        self.auto_update = tk.BooleanVar(value=self.config["auto_update"])
        ttk.Checkbutton(inner, text="켤 때 새 버전이 있으면 자동으로 받고 다시 시작", variable=self.auto_update,
                        command=self.save_update_settings).pack(anchor="w", pady=(4, 0))
        bottom = tk.Frame(inner, bg=C["card"])
        bottom.pack(fill="x", pady=(10, 0))
        self.update_note = label(bottom, "", "muted")
        self.update_note.pack(side="left", fill="x", expand=True)
        ttk.Button(bottom, text="지금 확인", command=lambda: self.check_update(manual=True)).pack(side="right")
        ttk.Button(bottom, text="저장", style="Accent.TButton", command=self.save_update_settings).pack(
            side="right", padx=(0, 8))

        # 무료 로컬 AI (Ollama)
        frame, right, inner = card(left_col, "AI 연결 (무료 · Ollama)", "PC 안에서 도는 무료 AI — 요금 없음, 데이터가 밖으로 나가지 않음")
        frame.pack(fill="x", pady=(12, 0))
        settings = ai.configure(self.config["ai"])
        self.ai_vars = {key: tk.BooleanVar(value=settings[key]) for key in ("enabled", "explain", "assist", "extract")}
        ttk.Checkbutton(right, text="사용", variable=self.ai_vars["enabled"]).pack(side="right")
        wrapping(label(inner, "설치: ollama.com에서 Ollama 설치 → 명령 프롬프트에서  ollama pull qwen3:4b  (약 2.5GB, 한 번만). "
                              "Ollama가 꺼져 있으면 AI 기능은 조용히 건너뜁니다.", "muted")).pack(fill="x")
        self.ai_fields = {}
        for key, title in (("url", "주소"), ("model", "모델")):
            row = tk.Frame(inner, bg=C["card"])
            row.pack(fill="x", pady=(8, 0))
            label(row, title, "body", font=(FONT, 10, "bold"), width=6).pack(side="left")
            widget = ttk.Combobox(row) if key == "model" else ttk.Entry(row)
            widget.insert(0, settings[key])
            widget.pack(side="left", fill="x", expand=True)
            self.ai_fields[key] = widget
        for key, text in (("explain", "① Decline이 나면 원인·해결 방법을 요약해 디스코드로"),
                          ("assist", "② 상품 페이지에서 판별·버튼 찾기가 막히면 AI가 대신 (결제 화면 제외)"),
                          ("extract", "③ New Task에서 상품 이름·발매 시각·사이즈 채우기")):
            ttk.Checkbutton(inner, text=text, variable=self.ai_vars[key]).pack(anchor="w", pady=(6, 0))
        bottom = tk.Frame(inner, bg=C["card"])
        bottom.pack(fill="x", pady=(10, 0))
        self.ai_note = label(bottom, "", "muted")
        self.ai_note.pack(side="left", fill="x", expand=True)
        ttk.Button(bottom, text="연결 테스트", command=self.test_ai).pack(side="right")
        ttk.Button(bottom, text="저장", style="Accent.TButton", command=self.save_ai).pack(side="right", padx=(0, 8))

    # ── AI (Ollama) ─────────────────────────────────────────────

    def save_ai(self):
        values = {key: var.get() for key, var in self.ai_vars.items()}
        values.update({key: field.get().strip() or ai.DEFAULTS[key] for key, field in self.ai_fields.items()})
        self.config["ai"] = values
        self.save()
        ai.configure(values)
        self.ai_note.configure(text="✓ 저장했습니다" + ("" if values["enabled"] else " (꺼짐)"), fg=C["ok"])

    def test_ai(self):
        self.save_ai()
        self.ai_note.configure(text="연결 확인 중…", fg=C["muted"])
        model = ai.settings["model"]

        def work():
            try:
                names = ai.models()
            except Exception as error:
                text, color, names = f"Ollama에 연결하지 못했습니다 ({type(error).__name__}) — 설치·실행 여부를 확인해 주세요", C["bad"], []
            else:
                names = [n for n in names if not ai.is_cloud(n)]  # 유료 클라우드 모델은 목록에서 뺌
                installed = any(n == model or n.split(":")[0] == model for n in names)
                if ai.is_cloud(model):
                    installed = False
                text = (f"'{model}'은 유료 클라우드 모델이라 쓸 수 없어요 — 모델 칸을 qwen3:4b로 바꿔 주세요"
                        if ai.is_cloud(model) else
                        f"✓ 연결됨 · 모델 {model} 준비됨" if installed else
                        f"연결됨 · 모델 '{model}'이 없습니다 — 명령 프롬프트에서  ollama pull {model}")
                color = C["ok"] if installed else C["warn"]

            def show():
                self.ai_note.configure(text=text, fg=color)
                if names:
                    self.ai_fields["model"].configure(values=names)
            self.emit("call", show)

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def site_module(site):
        try:
            return importlib.import_module(f"sites.{site}")
        except Exception:
            return None

    def show_stock(self, parent_win, site, url_entry, size_entry=None):
        """'재고 보기': 상품의 옵션별 남은 개수를 한 번 확인해 보여 줍니다. (감시에는 쓰지 않음)
        옵션 줄의 '이 옵션으로'를 누르면 Task 창의 사이즈 칸에 그 옵션(예: 그레이/XL)을 넣습니다."""
        module = self.site_module(site)
        link = cfg.normalize_product(site, field_value(url_entry))
        if not link:
            messagebox.showinfo("재고", "상품 링크나 상품번호를 먼저 넣어 주세요.", parent=parent_win)
            return
        dialog = Dialog(self, "재고 보기", "📦")
        inner = tk.Frame(dialog.body, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=20, pady=16)
        top = tk.Frame(inner, bg=C["panel"])
        top.pack(fill="x")
        label(top, unquote(link).replace("https://", "")[:70], "muted").pack(side="left")
        ttk.Button(top, text="🌐  내 크롬으로 열기", command=lambda: open_in_chrome(link)).pack(side="right")
        box = tk.Frame(inner, bg=C["panel"])
        box.pack(fill="both", expand=True, pady=(10, 0))
        note = label(inner, "확인 중… (옵션이 많으면 몇 초 걸려요)", "muted")
        note.pack(anchor="w", pady=(10, 0))
        ttk.Button(inner, text="닫기", command=dialog.win.destroy).pack(anchor="e", pady=(12, 0))

        def work():
            try:
                rows, error = module.stock_counts(link), None
            except Exception as exc:
                rows, error = [], f"확인하지 못했습니다 ({type(exc).__name__}: {str(exc)[:80]})"

            def show():
                if not dialog.win.winfo_exists():
                    return
                if error:
                    note.configure(text=error, fg=C["bad"])
                    return
                for row in rows:
                    line = tk.Frame(box, bg=C["panel"])
                    line.pack(fill="x", pady=2)
                    label(line, row["name"], "body", width=22).pack(side="left")
                    count = f"{row['count']}+" if row["capped"] else str(row["count"])
                    color = C["bad"] if row["count"] == 0 else C["warn"] if row["count"] < 5 else C["ok"]
                    label(line, "품절" if row["count"] == 0 else f"{count}개", "body", fg=color,
                          font=(MONO, 10, "bold"), width=8).pack(side="left")
                    if size_entry is not None:
                        def choose(name=row["name"]):
                            size_entry.delete(0, "end")
                            set_field(size_entry, name)
                            dialog.win.destroy()
                            parent_win.lift()
                            size_entry.focus_set()
                        ttk.Button(line, text="이 옵션으로", command=choose).pack(side="right")
                total = sum(r["count"] for r in rows)
                note.configure(text=f"옵션 {len(rows)}개 · 합계 {total}개 · {time.strftime('%H:%M:%S')} 기준"
                                    + (" · '이 옵션으로'를 누르면 사이즈 칸에 들어갑니다" if size_entry is not None else ""),
                               fg=C["muted"])
            self.emit("call", show)

        threading.Thread(target=work, daemon=True).start()
        dialog.present()

    def ai_fill(self, parent_win, url_entry, size_entry, name_entry, release_entry):
        """New Task 창의 'AI로 채우기': 붙여넣은 공지 글(없으면 상품 페이지)에서 정보를 뽑아 칸을 채웁니다."""
        if not ai.on("extract"):
            messagebox.showinfo("AI", "Setting → AI 연결에서 '사용'과 ③을 켜 주세요.", parent=parent_win)
            return
        dialog = Dialog(self, "AI로 채우기", "✦")
        inner = tk.Frame(dialog.body, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=20, pady=16)
        label(inner, "발매 공지·상품 설명을 붙여넣으세요. 비워 두면 상품 링크 페이지를 읽습니다.", "muted").pack(anchor="w")
        box = tk.Text(inner, height=10, width=60, bg=C["field"], fg=C["text"], insertbackground=C["text"],
                      relief="flat", font=(FONT, 9), padx=8, pady=6, highlightthickness=1,
                      highlightbackground=C["line"], highlightcolor=C["accent"])
        box.pack(fill="both", expand=True, pady=(8, 0))
        note = label(inner, "", "muted")
        note.pack(anchor="w", pady=(8, 0))
        buttons = tk.Frame(inner, bg=C["panel"])
        buttons.pack(fill="x", pady=(10, 0))

        def run():
            text, link = box.get("1.0", "end").strip(), field_value(url_entry)
            if not text and not link.startswith("http"):
                note.configure(text="글을 붙여넣거나, 먼저 상품 링크를 넣어 주세요.", fg=C["bad"])
                return
            note.configure(text="AI가 읽는 중… (처음엔 30초 이상 걸릴 수 있어요)", fg=C["muted"])

            def work():
                try:
                    info = ai.extract_info(text or ai.page_text(link), time.localtime().tm_year)
                    error = None
                except Exception as exc:
                    info, error = None, f"실패: {type(exc).__name__} — Ollama가 켜져 있는지 확인해 주세요"

                def apply():
                    if not dialog.win.winfo_exists():
                        return
                    if error:
                        note.configure(text=error, fg=C["bad"])
                        return
                    filled = []
                    if info["name"]:
                        name_entry.delete(0, "end")
                        set_field(name_entry, info["name"])
                        filled.append("이름")
                    try:
                        when = rel.parse_release(info["release_at"]) if info["release_at"] else None
                    except ValueError:
                        when = None
                    if when:
                        release_entry.delete(0, "end")
                        set_field(release_entry, rel.format_release(when))
                        filled.append("발매 예정")
                    sizes = ", ".join(info["sizes"])
                    if sizes and not field_value(size_entry) and len(info["sizes"]) == 1:
                        set_field(size_entry, info["sizes"][0])
                        filled.append("사이즈")
                    note.configure(text=("✓ 채움: " + ", ".join(filled) if filled else "채울 정보를 찾지 못했습니다")
                                   + (f" · 사이즈 후보: {sizes}" if sizes else "")
                                   + (f" · 가격: {info['price']}" if info["price"] else ""), fg=C["ok"],
                                   wraplength=self.theme.px(480))
                self.emit("call", apply)

            threading.Thread(target=work, daemon=True).start()

        ttk.Button(buttons, text="✦  읽고 채우기", style="Accent.TButton", command=run).pack(side="right")
        ttk.Button(buttons, text="닫기", command=dialog.win.destroy).pack(side="right", padx=(0, 8))
        dialog.present(box)

    # ── 깃허브 업데이트 ─────────────────────────────────────────

    def update_target(self):
        """(저장소, 토큰). 저장소가 비었으면 None."""
        repo = self.update_fields["github_repo"].get().strip()
        if not repo:
            return None
        return updater.clean_repo(repo), self.update_fields["github_token"].get().strip()

    def save_update_settings(self):
        try:
            target = self.update_target()
        except ValueError as error:
            self.update_note.configure(text=str(error), fg=C["bad"])
            return False
        repo, token = target or ("", self.update_fields["github_token"].get().strip())
        self.update_fields["github_repo"].delete(0, "end")
        self.update_fields["github_repo"].insert(0, repo)
        cfg.save_secrets(BASE, {"github_repo": repo, "github_token": token})
        self.config["auto_update"] = self.auto_update.get()
        self.save()
        self.update_note.configure(text="✓ 저장했습니다", fg=C["ok"])
        return True

    def check_update(self, manual=False):
        """백그라운드에서 깃허브 VERSION을 확인합니다. 결과는 poll()의 'update_check'로 옵니다."""
        try:
            target = self.update_target()
        except ValueError as error:
            if manual:
                self.update_note.configure(text=str(error), fg=C["bad"])
            return
        if not target:
            if manual:
                self.update_note.configure(text="저장소를 먼저 넣어 주세요.", fg=C["bad"])
            return
        if manual and not self.save_update_settings():
            return
        self.update_note.configure(text="새 버전 확인 중…", fg=C["muted"])

        def work():
            try:
                self.emit("update_check", (manual, updater.remote_latest(*target, force=manual), None))
            except Exception as error:
                self.emit("update_check", (manual, None, updater.error_text(error)))

        threading.Thread(target=work, daemon=True).start()

    def update_checked(self, manual, data, error):
        if error:
            self.update_note.configure(text=error, fg=C["bad"])
            self.log(f"업데이트 확인 실패: {error}")
            return
        latest = data["version"]
        if updater.parse_ver(latest) <= updater.parse_ver(cfg.APP_VERSION):
            self.update_note.configure(text=f"✓ 최신 버전입니다 ({cfg.APP_VERSION})", fg=C["ok"])
            return
        self.update_note.configure(text=f"새 버전 v{latest}이 있습니다", fg=C["accent"])
        if self.active:  # 실행 중인 Task를 끊지 않습니다
            if manual:
                messagebox.showinfo("업데이트", f"새 버전 v{latest}이 있습니다.\n실행 중인 Task를 모두 정지한 뒤 다시 '지금 확인'을 눌러 주세요.")
            return
        notes = f"\n\n{data['notes'][:600]}" if data.get("notes") else ""
        if manual and not messagebox.askyesno("업데이트", f"v{latest}으로 업데이트하고 다시 시작할까요?{notes}"):
            return
        self.install_update()

    def install_update(self):
        target = self.update_target()
        self.update_note.configure(text="업데이트 받는 중…", fg=C["muted"])
        before = (BASE / "requirements.txt").read_bytes()

        def work():
            try:
                old, new = updater.apply_remote(*target)
                self.emit("update_done", (old, new, (BASE / "requirements.txt").read_bytes() != before, None))
            except Exception as error:
                self.emit("update_done", (None, None, False, updater.error_text(error)))

        threading.Thread(target=work, daemon=True).start()

    def update_done(self, old, new, packages_changed, error):
        if error:
            self.update_note.configure(text=f"업데이트 실패: {error}", fg=C["bad"])
            self.log(f"업데이트 실패: {error}")
            return
        self.log(f"업데이트 적용: v{old} → v{new} (이전 버전은 _backup/v{old})")
        self.update_note.configure(text=f"v{new} 적용 완료 · 다시 시작합니다…", fg=C["ok"])
        self.root.after(800, lambda: self.restart(packages_changed))

    def restart(self, packages_changed=False):
        """봇을 닫고 새 코드로 다시 켭니다. 필요한 패키지가 바뀌었으면 먼저 설치합니다."""
        self.quit()
        python = Path(sys.executable)
        console = python.with_name("python.exe") if python.name.lower() == "pythonw.exe" else python
        hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if packages_changed:
            subprocess.run([str(console), "-m", "pip", "install", "-q", "-r", str(BASE / "requirements.txt")],
                           cwd=BASE, creationflags=hidden)
        subprocess.Popen([str(python), str(BASE / "ui.py")], cwd=BASE)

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

    def set_naver_state(self, state):
        self.naver_state = state
        if state == "in":
            self.naver_label.configure(text="● 로그인됨", fg=C["ok"], bg=C["ok_dim"])
        else:
            self.naver_label.configure(text="○ 로그인 안 됨", fg=C["muted"], bg=C["field"])

    def refresh_extensions(self):
        folders = self.config["extensions"]
        if not folders:
            self.extension_label.configure(text="설치할 확장 프로그램 없음", fg=C["muted"])
            return
        lines = []
        for folder in folders:
            ok = (Path(folder) / "manifest.json").exists()
            lines.append(("●  " if ok else "✕  ") + Path(folder).name + ("" if ok else "  (폴더를 찾을 수 없음)"))
        self.extension_label.configure(text="\n".join(lines), fg=C["ok"] if all(
            (Path(f) / "manifest.json").exists() for f in folders) else C["warn"])

    def set_extensions(self, folders):
        self.config["extensions"], self.config["extensions_set"] = folders, True
        self.save()
        self.engine.run(self.engine.set_extensions(folders))
        self.refresh_extensions()

    def add_extension(self):
        folder = filedialog.askdirectory(title="확장 프로그램 폴더 (manifest.json이 있는 폴더)", parent=self.root,
                                         initialdir=str(BASE.parent))
        if not folder:
            return
        if not (Path(folder) / "manifest.json").exists():
            messagebox.showerror("확인", "그 폴더에 manifest.json이 없습니다. 확장 프로그램 폴더를 골라 주세요.")
            return
        if folder not in self.config["extensions"]:
            self.set_extensions([*self.config["extensions"], folder])
            self.log(f"확장 프로그램을 추가했습니다: {Path(folder).name}")

    def clear_extensions(self):
        if self.config["extensions"] and messagebox.askyesno("확장 프로그램", "설치 목록에서 모두 뺄까요? (다음에 여는 창부터)"):
            self.set_extensions([])

    def naver_logout(self):
        if messagebox.askyesno("연결 해제", "저장된 네이버 로그인 정보를 지울까요?\n(Task가 네이버페이로 결제할 수 없게 됩니다)"):
            self.engine.run(self.engine.naver_logout())

    def toggle_secrets(self):
        for entry in self.fields.values():
            entry.configure(show="" if self.show_secrets.get() else "•")

    def save_extension_auth(self):
        lic = self.fields["extension_license"].get().strip()
        pin = self.fields["npay_pin"].get().strip()
        if pin and not (pin.isdigit() and 4 <= len(pin) <= 8):
            messagebox.showerror("확인", "네이버페이 간편비밀번호는 숫자 6자리입니다. (보통 6자리)")
            return
        cfg.save_secrets(BASE, {"extension_license": lic, "npay_pin": pin})
        self.engine.set_extension_auth(lic, pin)
        on = "활성화" + ("·자동입력" if pin else "")
        self.ext_note.configure(text=f"✓ 저장했습니다 ({on}, 다음에 켜는 창부터)", fg=C["ok"])
        self.root.after(4000, lambda: self.ext_note.configure(text=""))
        self.log("결제 확장 활성화 정보를 저장했습니다.")

    def save_clean_interval(self):
        try:
            hours = float(self.clean_entry.get().strip())
            if hours < 1:
                raise ValueError
        except ValueError:
            messagebox.showerror("확인", "정리 주기는 1 이상의 숫자(시간)로 입력해 주세요.")
            return
        self.config["clean_interval_hours"] = hours
        self.save()
        self.engine.set_clean_interval(hours)
        self.log(f"창 데이터 정리 주기를 {hours:g}시간으로 저장했습니다.")

    def clean_now(self):
        if messagebox.askyesno("창 데이터 정리", "10개 Chrome 창의 캐시·쿠키를 지울까요?\n"
                               "열려 있는 창은 지금, 나머지는 다음 실행 때 정리됩니다. (쿠키를 지우면 다시 로그인합니다)"):
            self.engine.run(self.engine.clean_all_now())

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

    # ── 스토어별 계정 ──────────────────────────────────────────

    def refresh_accounts(self, site):
        tree = self.account_views[site]["tree"]
        tree.delete(*tree.get_children())
        for number, account in enumerate(self.accounts[site], 1):
            state = self.account_status.get((site, account["id"]))
            text, tag = ACCOUNT_VIEW.get(state, ACCOUNT_VIEW[None])
            stripe = "odd" if number % 2 == 0 else "even"
            values = (number, account["id"], "••••••••", text, EXT_TEXT, account.get("name") or NAME_HINT)
            tree.insert("", "end", iid=account["id"], values=values, tags=(stripe, tag))
        if site in self.store_items:
            self.store_items[site][3].configure(text=str(len(self.accounts[site])))
        self.refresh_status()

    def store_accounts(self, site, items):
        self.accounts[site] = items
        acc.save(BASE, self.accounts)
        self.engine.run(self.engine.set_accounts(copy.deepcopy(self.accounts)))
        self.refresh_accounts(site)
        if hasattr(self, "tree"):
            self.refresh_tasks()  # 계정 칸의 '(삭제됨)' 표시를 맞춥니다

    def add_accounts(self, site):
        box = self.account_views[site]["input"]
        new, bad = acc.parse_lines(box.get("1.0", "end"))
        if bad:
            messagebox.showerror("확인", "아이디:비밀번호 형식이 아닌 줄이 있습니다.\n" + "\n".join(line[:40] for line in bad))
            return
        if not new:
            messagebox.showerror("확인", "아이디:비밀번호를 입력해 주세요.")
            return
        merged = acc.merge(self.accounts[site], new)
        if len(merged) > acc.MAX_ACCOUNTS:
            messagebox.showerror("확인", f"계정은 스토어마다 최대 {acc.MAX_ACCOUNTS}개까지 등록할 수 있습니다.")
            return
        self.store_accounts(site, merged)
        box.delete("1.0", "end")
        self.log(f"{cfg.site_title(site)} 계정 {len(new)}개를 저장했습니다. (전체 {len(merged)}개)")

    def remove_accounts(self, site):
        chosen = set(self.account_views[site]["tree"].selection())
        if not chosen:
            return
        busy = [t for t in self.active if self.task_of(t)[0] == site and self.task_of(t)[2].get("account") in chosen]
        if busy:
            messagebox.showinfo("확인", "실행 중인 Task가 쓰는 계정입니다. 먼저 Task를 정지해 주세요.")
            return
        for user_id in chosen:
            self.account_status.pop((site, user_id), None)
        self.store_accounts(site, [a for a in self.accounts[site] if a["id"] not in chosen])
        self.log(f"{cfg.site_title(site)} 계정 {len(chosen)}개를 삭제했습니다.")

    def account_click(self, site, event):
        """'⚙ 확장' 칸: 그 계정 창에서 확장 프로그램 설정 열기"""
        tree = self.account_views[site]["tree"]
        if tree.identify_region(event.x, event.y) != "cell" or tree.identify_column(event.x) != "#5":
            return None
        user_id = tree.identify_row(event.y)
        if user_id:
            self.open_extension_settings(site, user_id)
        return "break"

    def open_extension_settings(self, site, user_id):
        if not self.config["extensions"]:
            messagebox.showinfo("확인", "Setting → 확장 프로그램에서 확장 프로그램 폴더를 먼저 추가해 주세요.")
            return
        if any(self.task_of(t)[0] == site and self.task_of(t)[2].get("account") == user_id for t in self.active):
            messagebox.showinfo("확인", "실행 중인 Task가 쓰는 계정입니다. Task가 끝난 뒤 설정해 주세요.")
            return
        account = next(a for a in self.accounts[site] if a["id"] == user_id)
        self.engine.run(self.engine.open_extension_settings(site, copy.deepcopy(account)))

    def edit_account_name(self, site, event):
        """이름 칸을 더블클릭하면 그 자리에서 이름을 고칩니다. (Enter 저장 · Esc 취소)"""
        tree = self.account_views[site]["tree"]
        if tree.identify_region(event.x, event.y) != "cell" or tree.identify_column(event.x) != "#6":
            return None
        user_id = tree.identify_row(event.y)
        if not user_id:
            return None
        x, y, width, height = tree.bbox(user_id, "name")
        account = next(a for a in self.accounts[site] if a["id"] == user_id)
        entry = tk.Entry(tree, bg=C["field"], fg=C["text"], insertbackground=C["text"], relief="flat",
                         font=(FONT, 10), highlightthickness=1, highlightcolor=C["accent"],
                         highlightbackground=C["accent"])
        entry.insert(0, account.get("name", ""))
        entry.place(x=x, y=y, width=max(width, self.theme.px(120)), height=height)
        entry.focus_set()
        entry.select_range(0, "end")

        def save(_e=None):
            if not entry.winfo_exists():
                return
            name = entry.get().strip()
            entry.destroy()
            if name == account.get("name", ""):
                return
            items = [dict(a) for a in self.accounts[site]]
            for item in items:
                if item["id"] == user_id:
                    if name:
                        item["name"] = name
                    else:
                        item.pop("name", None)
            self.store_accounts(site, items)
            self.log(f"{cfg.site_title(site)} 계정 {user_id}의 이름을 '{name}'(으)로 바꿨습니다.")

        entry.bind("<Return>", save)
        entry.bind("<FocusOut>", save)
        entry.bind("<Escape>", lambda _e: entry.destroy())
        return "break"

    def set_account_state(self, site, user_id, state):
        self.account_status[(site, user_id)] = state
        view = self.account_views.get(site)
        if view and view["tree"].exists(user_id):
            tree = view["tree"]
            text, tag = ACCOUNT_VIEW.get(state, ACCOUNT_VIEW[None])
            stripe = [t for t in tree.item(user_id, "tags") if t in ("odd", "even")]
            tree.set(user_id, "state", text)
            tree.item(user_id, tags=(*stripe, tag))
        self.refresh_status()

    # ── 웹훅 설정 ───────────────────────────────────────────────

    def apply_webhooks(self, require_monitor=False):
        """입력값을 확인한 뒤 저장하고 바로 적용합니다. Task 실행 중에도 바꿀 수 있습니다."""
        values = {key: entry.get().strip() for key, entry in self.fields.items()}
        errors = []
        for key, title, _ in WEBHOOKS:
            if values[key] and not is_discord_webhook(values[key]):
                errors.append(f"{title} 주소를 확인해 주세요. (https://discord.com/api/webhooks/...)")
        if require_monitor and not values["monitor_webhook"]:
            errors.append("Setting 화면에서 Task 알림 웹훅을 먼저 넣어 주세요.")
        if errors:
            messagebox.showerror("확인", "\n".join(errors))
            return False
        cfg.save_secrets(BASE, values)
        self.notifier.configure(values["monitor_webhook"], values["purchase_webhook"])
        return True

    def save_webhooks(self):
        if self.apply_webhooks():
            self.settings_note.configure(text="✓ 저장했습니다", fg=C["ok"])
            self.root.after(3000, lambda: self.settings_note.configure(text=""))
            self.log("웹훅 설정을 저장했습니다.")

    def test_webhook(self, key):
        if not self.apply_webhooks():
            return
        title = dict((k, t) for k, t, _ in WEBHOOKS)[key]
        if not self.fields[key].get().strip():
            messagebox.showinfo("확인", f"{title} 주소를 먼저 넣어 주세요.")
            return
        self.settings_note.configure(text=f"{title} 테스트 중…", fg=C["muted"])
        channel = "monitor" if key == "monitor_webhook" else "purchase"

        def done(future):
            ok = not future.exception() and future.result()
            self.emit("webhook_test", (title, ok))

        self.engine.run(self.notifier.send_to(channel, f"✅ [{title}] 연결 테스트입니다. ({cfg.APP_NAME} {cfg.APP_VERSION})")
                        ).add_done_callback(done)

    # ── 실행 제어 ───────────────────────────────────────────────

    def open_logs(self):
        LOGS.mkdir(exist_ok=True)
        os.startfile(LOGS)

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

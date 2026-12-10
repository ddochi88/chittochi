"""치또치 화면 공통: 테마·색·글꼴, 표시 문구, 작은 위젯 도우미(label·card·표·툴팁·Dialog)

ui.py와 화면별 모듈(ui_tasks·ui_accounts·ui_proxies·ui_settings)이 함께 씁니다.
"""

import os
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk
from urllib.parse import parse_qs, unquote, urlparse

BASE = Path(__file__).parent
CONFIG = BASE / "config.json"
BELL = BASE / "bell.wav"
FANFARE = BASE / "fanfare.wav"  # 결제 완료 소리 (없으면 자동으로 만듦)
LOGS = BASE / "logs"
POLL_MS = 300
STATUS_MS = 1000  # 상단 상태줄 시계
SYNC_MINUTES = 10  # 서버 시각 다시 맞춰 보는 간격

# ── 디자인 ──────────────────────────────────────────────────────
PALETTES = {
    "dark_mint": {  # 다크 + 민트 (기본)
        "bg": "#0f1514", "rail": "#0b100f", "panel": "#131a19", "card": "#18201f", "field": "#1c2524",
        "row": "#151c1b", "hover": "#222d2b", "line": "#26322f",
        "text": "#e6f0ee", "muted": "#88a09b", "faint": "#56706a",
        "accent": "#2fd6b5", "accent_hover": "#5ae3c7", "accent_dim": "#14302a", "on_accent": "#0b1412",
        "ok": "#56d364", "ok_dim": "#132a18", "ok_line": "#2b6a36", "info": "#7cb7ff",
        "warn": "#f5c84d", "orange": "#ff8a3d", "bad": "#f26b6b", "bad_dim": "#2a171b", "bad_line": "#6b2c36",
        "ok_hover": "#1a3a21", "bad_hover": "#371c22",
    },
    "racing": {  # 레이싱 화이트: 흰 바탕 + 레이싱 레드 하나, 상단에 체커 띠
        "bg": "#f5f6f8", "rail": "#eceef1", "panel": "#ffffff", "card": "#ffffff", "field": "#f1f3f5",
        "row": "#fafafb", "hover": "#e4e7eb", "line": "#d9dce1",
        "text": "#15171a", "muted": "#555c69", "faint": "#5d6470",
        "accent": "#c8102e", "accent_hover": "#a00d25", "accent_dim": "#fde5e6", "on_accent": "#ffffff",
        "ok": "#166b33", "ok_dim": "#e3f3e7", "ok_line": "#9fd2ad", "info": "#1a5bb0",
        "warn": "#7f5300", "orange": "#9f4700", "bad": "#9f1239", "bad_dim": "#fbe4ea", "bad_line": "#e8a3b5",
        "ok_hover": "#cfead6", "bad_hover": "#f6ccd7",
    },
}
THEMES = {"dark_mint": "다크 + 민트 (기본)", "racing": "레이싱 화이트"}
THEME_STYLE = {  # 테마별 글꼴 느낌: 제목 기울임, 상단 체커 띠
    "dark_mint": {"title": "bold", "checker": False},
    "racing": {"title": "bold italic", "checker": True},
}
current_theme = "dark_mint"
C = dict(PALETTES["dark_mint"])  # 화면 전체가 읽는 색 — apply_theme()로 바꿈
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
STATS = []  # Show Stats 칸: (키, 캡션, 숫자 색) — apply_theme()가 채움


def _fill_stats():
    STATS[:] = [
        ("total", "TOTAL", C["text"]), ("running", "RUNNING", C["info"]), ("monitor", "SEARCHING", C["info"]),
        ("checkout", "CHECKOUT", C["warn"]), ("complete", "COMPLETE", C["ok"]), ("decline", "DECLINE", C["bad"]),
    ]


def apply_theme(name: str) -> str:
    """화면을 만들기 전에 한 번 부릅니다. 모르는 이름이면 기본 테마."""
    global current_theme
    current_theme = name if name in PALETTES else "dark_mint"
    C.clear()
    C.update(PALETTES[current_theme])
    _fill_stats()
    return current_theme


def title_weight() -> str:
    return THEME_STYLE[current_theme]["title"]


_fill_stats()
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
            ("Start.TButton", C["ok_dim"], C["ok_hover"], C["ok"], C["ok_line"]),
            ("Stop.TButton", C["bad_dim"], C["bad_hover"], C["bad"], C["bad_line"]),
            ("Danger.TButton", C["bad_dim"], C["bad_hover"], C["bad"], C["bad_line"]),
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
        "title": ((FONT, 13, title_weight()), C["text"]), "h": ((FONT, 11, title_weight()), C["text"]),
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


def checker_strip(parent, bg, squares=10, size=6):
    """레이싱 테마의 작은 체커기 띠 (2줄). 다른 테마에서는 None."""
    if not THEME_STYLE[current_theme]["checker"]:
        return None
    strip = tk.Canvas(parent, width=squares * size, height=size * 2, bg=bg, highlightthickness=0, bd=0)
    for row in range(2):
        for col in range(squares):
            if (row + col) % 2 == 0:
                strip.create_rectangle(col * size, row * size, (col + 1) * size, (row + 1) * size,
                                       fill=C["text"], width=0)
    return strip

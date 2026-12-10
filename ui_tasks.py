"""Tasks 화면: 그룹, Task 표, New/Edit Task 창, 시작/정지, 재고 보기·AI 채우기

App(ui.py)에 섞어 쓰는 클래스입니다. self는 App입니다.
"""

import importlib
import copy
import os
import threading
import time
import tkinter as tk
import uuid
from tkinter import messagebox, ttk
from tkinter import font as tkfont
from urllib.parse import unquote

import accounts as acc
import config as cfg
import proxies as px
import release as rel
import ai

from ui_common import (
    ACTIONS_IDLE, ACTIONS_RUNNING, ACTION_PARTS, C, CHECKED, Dialog, FONT, LOCAL, LOGS, MONO, NO_ACCOUNT,
    NO_GROUP, STATS, TASK_VIEW, Tooltip, UNCHECKED, field_value, guess_name, label, make_tree, open_in_chrome,
    placeholder, set_field,
)


class TasksPage:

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
        ttk.Button(bar, text="📊  기록", command=self.open_history).pack(side="left", padx=(8, 0))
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

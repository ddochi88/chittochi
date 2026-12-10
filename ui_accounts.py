"""Account 화면: 스토어별 계정 목록·추가·삭제·이름, 계정 창 로그인 상태

App(ui.py)에 섞어 쓰는 클래스입니다. self는 App입니다.
"""

import copy
import tkinter as tk
from tkinter import messagebox, ttk

import accounts as acc
import config as cfg

from ui_common import ACCOUNT_VIEW, BASE, C, EXT_TEXT, FONT, NAME_HINT, card, label, make_tree, wrapping


class AccountsPage:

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

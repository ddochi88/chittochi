"""Proxy 화면: 프록시 목록·추가·삭제·테스트·이름

App(ui.py)에 섞어 쓰는 클래스입니다. self는 App입니다.
"""

import asyncio
import tkinter as tk
from tkinter import messagebox, ttk

import proxies as px

from ui_common import BASE, C, FONT, MONO, NAME_HINT, card, label, make_tree, wrapping


class ProxiesPage:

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

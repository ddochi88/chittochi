"""Setting 화면: 네이버페이 계정, 확장 프로그램, 웹훅, 창 데이터 정리, AI 연결, 깃허브 업데이트

App(ui.py)에 섞어 쓰는 클래스입니다. self는 App입니다.
"""

import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import config as cfg
from notify import is_discord_webhook
import updater
import ai

from ui_common import BASE, C, FONT, LOGS, MONO, THEMES, WEBHOOKS, card, label, wrapping


class SettingsPage:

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

        # 화면 테마
        frame, _, inner = card(right_col, "화면 테마", "창 색깔·분위기 — 저장하고 치또치를 다시 켜면 바뀝니다")
        frame.pack(fill="x", pady=(14, 0))
        row = tk.Frame(inner, bg=C["card"])
        row.pack(fill="x")
        label(row, "테마", "muted").pack(side="left")
        self.theme_box = ttk.Combobox(row, state="readonly", width=20, values=list(THEMES.values()))
        self.theme_box.set(THEMES.get(self.config.get("ui_theme"), THEMES["dark_mint"]))
        self.theme_box.pack(side="left", padx=(8, 8))
        ttk.Button(row, text="테마 저장", style="Accent.TButton", command=self.save_theme).pack(side="right")
        self.theme_note = label(inner, "", "faint")
        self.theme_note.pack(fill="x", pady=(8, 0))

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
        self.update_note = wrapping(label(inner, "", "muted"))  # 버튼이 셋이라 문구는 버튼 위 한 줄에
        self.update_note.pack(fill="x", pady=(8, 0))
        bottom = tk.Frame(inner, bg=C["card"])
        bottom.pack(fill="x", pady=(6, 0))
        ttk.Button(bottom, text="지금 확인", command=lambda: self.check_update(manual=True)).pack(side="right")
        ttk.Button(bottom, text="이전 버전으로", command=self.rollback_update).pack(side="right", padx=(0, 8))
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

    def rollback_update(self):
        """_backup에 남아 있는 바로 이전 버전으로 되돌리고 다시 시작합니다. 사용자 데이터는 그대로입니다."""
        if self.active:
            messagebox.showinfo("이전 버전으로", "실행 중인 Task를 모두 정지한 뒤 다시 눌러 주세요.")
            return
        choices = updater.backups(BASE)
        if not choices:
            self.update_note.configure(text="되돌릴 이전 버전이 없습니다 (업데이트한 적이 없음).", fg=C["muted"])
            return
        target = choices[0]
        if not messagebox.askyesno(
                "이전 버전으로",
                f"v{cfg.APP_VERSION} → v{target}으로 되돌리고 다시 시작할까요?\n\n"
                f"Task·계정·프록시·설정은 그대로이고, 지금 버전은 _backup/v{cfg.APP_VERSION}에 남습니다.\n"
                "되돌린 뒤 바로 다시 올라가지 않도록 '자동 업데이트'는 꺼 둡니다. ('지금 확인'으로 언제든 받을 수 있음)"):
            return
        before = (BASE / "requirements.txt").read_bytes()
        try:
            old, new = updater.rollback(target, BASE)
        except Exception as error:
            self.update_note.configure(text=f"되돌리기 실패: {updater.error_text(error)}", fg=C["bad"])
            self.log(f"되돌리기 실패: {error}")
            return
        # 예전 버전은 켜자마자 자동 업데이트로 다시 올라가므로 자동 업데이트를 꺼 둡니다
        self.config["auto_update"] = False
        self.auto_update.set(False)
        self.save()
        self.log(f"이전 버전으로 되돌림: v{old} → v{new}")
        self.update_note.configure(text=f"v{new}으로 되돌렸습니다 · 다시 시작합니다…", fg=C["ok"])
        changed = (BASE / "requirements.txt").read_bytes() != before
        self.root.after(800, lambda: self.restart(changed))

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

    def save_theme(self):
        chosen = next((key for key, title in THEMES.items() if title == self.theme_box.get()), "dark_mint")
        if chosen == self.config.get("ui_theme", "dark_mint"):
            self.theme_note.configure(text="이미 쓰고 있는 테마입니다.")
            return
        self.config["ui_theme"] = chosen
        self.save()
        self.theme_note.configure(text=f"✓ '{THEMES[chosen]}' 저장 — 치또치를 다시 켜면 바뀝니다 (실행 중인 Task는 끄기 전에 정지하세요)",
                                  fg=C["ok"])
        self.log(f"화면 테마를 '{THEMES[chosen]}'(으)로 저장했습니다. 다시 켜면 적용됩니다.")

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

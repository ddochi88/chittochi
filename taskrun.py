"""Task 하나 실행 — 계정 창(Chrome) 하나 = Task 하나

단계: 로그인 → 감시 → Add to cart → Processing order → Complete / Decline
- 창은 화면 밖에 띄워 보이지 않게 진행합니다.
- 네이버페이 비밀번호 키패드가 뜨면 그 창을 화면 안으로 가져와 사용자가 직접 입력합니다.
- 진행 기록은 모아 두었다가 Task가 끝나면 파일로 저장합니다. (engine이 저장)
"""

import asyncio
import random
import time
from datetime import datetime

import ai
import checkout
import config as cfg
import release as rel
from checkout import Decline
from monitor import (BLOCK_ALERT, BLOCK_STOP, JITTER_SECONDS, PAGE_TIMEOUT_MS, RETRY_CODES, SLOW_DOWN_CODES,
                     STATE_NAMES, backoff_wait, block_wait, first_line)

STAGES = {
    "idle": "대기", "check": "로그인 확인", "login": "로그인", "monitor": "Searching for product",
    "cart": "Add to cart", "order": "Processing order",
    "complete": "Complete", "decline": "Decline", "stopped": "정지",
}
ACTIVE_STAGES = ("check", "login", "monitor", "cart", "order")
FAILURE_ALERT = 3
# 발매 시각 앞뒤로는 아주 짧은 간격으로 집중 확인합니다 (발매 30초 전 ~ 2분 후, 1.5초 간격)
BURST_BEFORE_S, BURST_AFTER_S, BURST_INTERVAL_S = 30, 120, 1.5
FOUND = ("in_stock", "reserve")
MANUAL_LOGIN_TIMEOUT_S = 300  # 직접 로그인을 기다리는 최대 시간 (5분)
MANUAL_LOGIN_STEP_S = 3


class TaskRunner:
    def __init__(self, task: dict, site: dict, account: dict, *, open_page, reveal, checker, notifier,
                 on_stage, show=None, on_found=None, on_complete=None, on_keypad=None, payment=checkout,
                 clock=datetime.now, sleep=asyncio.sleep):
        """task: 상품 정보(+site 키) / site: config의 사이트 설정 / account: {'id', 'password'}
        open_page(): 이 Task의 계정 창에서 새 탭을 여는 비동기 함수
        reveal(page): 창을 화면에 띄우는 비동기 함수 (키패드 입력용)
        show(page): 창을 보통 크기로 화면에 띄우는 함수 (직접 로그인용) — 없으면 직접 로그인 생략
        on_stage(단계, 메모): 화면에 단계를 알림 / on_found(): 재고 발견 / on_complete(주문번호): 결제 성공"""
        self.task, self.site, self.account = task, site, account
        self.open_page, self.reveal, self.show = open_page, reveal, show
        self.last_code = 0  # 마지막 상품 페이지 응답 코드 (403/429면 간격을 늘림)
        self.checker, self.notifier = checker, notifier
        self.on_stage, self.on_found, self.on_complete = on_stage, on_found, on_complete
        self.on_keypad = on_keypad  # 비밀번호 창(키패드)이 화면에 뜬 순간 (소리)
        self.found_at = None  # 재고를 발견한 시각 (단계별 소요 시간 기록용)
        self.payment, self.clock, self.sleep = payment, clock, sleep
        self.lines: list[str] = []
        self.result = "stopped"
        # 구매 기록(history.csv)에 남기는 값
        self.reason = ""  # Decline 이유
        self.order = ""  # 주문번호 (Complete)
        self.reached = ""  # 가장 멀리 간 진행 단계 (check/login/monitor/cart/order)
        self.found_to_pay = None  # 재고 발견 → 비밀번호 창(또는 직접 결제 화면)까지 걸린 초
        self.started_at = self.ended_at = None  # time.monotonic()
        self.pending: set = set()  # 보내는 중인 알림

    @property
    def title(self) -> str:
        return f"[{cfg.site_title(self.task['site'])}] {self.task['name']} · {self.account['id']}"

    def notify(self, text: str) -> None:
        """웹훅을 백그라운드로 보냅니다. (결제 진행을 멈추지 않음)"""
        job = asyncio.ensure_future(self.notifier.send(text))
        self.pending.add(job)
        job.add_done_callback(self.pending.discard)

    def say(self, text: str) -> None:
        self.lines.append(f"[{self.clock():%Y-%m-%d %H:%M:%S}] {text}")

    @property
    def duration(self) -> float | None:
        """Task 시작부터 끝(Complete/Decline/정지)까지 걸린 초. 아직 안 끝났으면 지금까지."""
        if self.started_at is None:
            return None
        return (self.ended_at or time.monotonic()) - self.started_at

    def stage(self, key: str, note: str = "") -> None:
        if key in ACTIVE_STAGES:
            self.reached = key
        elif self.ended_at is None:
            self.ended_at = time.monotonic()
        self.on_stage(key, note)
        took = f" (+{time.monotonic() - self.found_at:.2f}초)" if self.found_at is not None else ""
        self.say(f"■ {STAGES[key]}" + (f" — {note}" if note else "") + took)

    async def run(self) -> str:
        """'complete' / 'decline'을 돌려줍니다. 정지하면 CancelledError가 그대로 올라갑니다."""
        self.started_at = time.monotonic()
        self.say(f"Task 시작: {self.title}\n링크: {self.task['url']}")
        try:
            page = await self.open_page()
            self.stage("check")
            # 상품 페이지부터 엽니다. 로그인이 유지되어 있으면 로그인 과정 없이 바로 감시로 넘어갑니다.
            first = await self.check(page)
            if await self.checker.login_state(page) == "in":
                self.say("이미 로그인되어 있어 로그인 과정을 건너뜁니다 — 바로 Searching for product")
            else:
                self.stage("login")
                self.say("로그인되어 있지 않아 로그인합니다")
                state = await self.checker.login(page, self.account["id"], self.account["password"], self.say)
                if state != "in":
                    # 자동 로그인이 안 되면 창을 띄워 직접 한 번 로그인하게 합니다.
                    # (한 번 로그인하면 세션이 프로필에 저장돼 다음부터는 자동으로 넘어갑니다)
                    state = await self.manual_login(page)
                if state != "in":
                    raise Decline("로그인 실패 — 창에서 직접 로그인해 주세요 (창이 떠 있는 동안 로그인하면 됩니다)")
                first = None  # 로그인 페이지로 옮겨 갔으니 상품 페이지를 다시 엽니다
                self.say("로그인 완료")
            # 감시 시작 전에 미리 준비(예: 장바구니 비우기)를 해 둡니다 — 발견 후 결제 경로를 더 빠르게.
            prepare = getattr(self.checker, "prepare", None)
            if prepare:
                try:
                    if await prepare(page, self.say):
                        first = None  # 준비 중 페이지를 옮겼으면 상품 페이지를 다시 확인
                except Exception as error:
                    self.say(f"준비 단계 건너뜀 ({type(error).__name__})")
            self.stage("monitor")
            await self.watch(page, first)
            self.stage("cart")
            pay_page = await self.checker.start_checkout(page, self.task, self.say)
            self.stage("order")
            if getattr(self.checker, "MANUAL_PAY", False):
                # 스토어 자체 결제 화면(예: KREAM)은 봇이 결제수단·결제하기를 누르지 않습니다.
                # 주문/결제 화면까지 온 창을 보통 크기로 띄우고, 사용자가 직접 결제합니다.
                keypad = pay_page
                self.stage("order", "결제 직접 진행 대기")
                self.notify(f"🛒 {self.title}: 결제 화면을 띄웠습니다. 결제수단을 고르고 '결제하기'를 직접 눌러 주세요.")
                await (self.show or self.reveal)(pay_page)
                if self.found_at is not None:
                    self.found_to_pay = time.monotonic() - self.found_at
                    self.say(f"재고 발견 → 결제 화면까지 {self.found_to_pay:.2f}초")
            else:
                # 스토어가 자기 결제 방식(예: 무신사페이)을 가지면 그걸, 아니면 네이버페이 공통 흐름을 씁니다
                place_order = getattr(self.checker, "place_order", None) or self.payment.place_order
                keypad = await place_order(pay_page)
                self.stage("order", "키패드 입력 대기")
                pay_name = getattr(self.checker, "PAY_NAME", "네이버페이")
                self.notify(f"🔐 {self.title}: {pay_name} 비밀번호 키패드가 떴습니다. 직접 입력해 주세요.")
                await self.reveal(keypad)
                if self.on_keypad:
                    self.on_keypad()
                if self.found_at is not None:
                    self.found_to_pay = time.monotonic() - self.found_at
                    self.say(f"재고 발견 → {pay_name} 비밀번호 창까지 {self.found_to_pay:.2f}초")
            result, detail = await self.payment.wait_result(keypad.context, self.checker.order_done)
            if result != "complete":
                raise Decline(detail)
            self.order = detail or ""
            self.stage("complete", f"주문번호 {detail}" if detail else "")
            if self.on_complete:
                await self.on_complete(detail)
            self.result = "complete"
        except Decline as reason:
            self.reason = str(reason)
            self.stage("decline", str(reason))
            await self.notifier.send(f"❌ Decline: {self.title}\n이유: {reason}\n{self.task['url']}")
            self.result = "decline"
        except asyncio.CancelledError:
            self.stage("stopped")
            raise
        except Exception as error:
            self.reason = f"오류 {type(error).__name__} {first_line(error)}".strip()
            self.stage("decline", self.reason)
            await self.notifier.send(f"❌ Decline: {self.title}\n오류: {type(error).__name__}")
            self.result = "decline"
        if self.pending:  # 백그라운드로 보내던 알림이 끝나길 잠깐 기다립니다 (결제는 이미 끝남)
            await asyncio.wait(set(self.pending), timeout=10)
        return self.result

    async def manual_login(self, page) -> str:
        """자동 로그인이 안 될 때 창을 화면에 띄워 사용자가 직접 로그인하게 합니다.
        로그인(토큰/세션)이 확인되면 'in', 시간이 지나면 'out'을 돌려줍니다."""
        if not self.show:
            return "out"
        self.stage("login", "직접 로그인 대기")
        self.say("자동 로그인이 확인되지 않아 창을 띄웁니다 — 열린 창에서 직접 로그인해 주세요")
        home = getattr(self.checker, "HOME_URL", None)
        if home:
            try:
                await page.goto(home, wait_until="domcontentloaded")
            except Exception:
                pass
        try:
            await self.show(page)
        except Exception as error:
            self.say(f"창을 띄우지 못했습니다 ({type(error).__name__})")
            return "out"
        await self.notifier.send(
            f"🔐 {self.title}: 자동 로그인이 안 돼 창을 띄웠습니다. "
            f"화면에 뜬 창에서 직접 로그인해 주세요. (최대 {MANUAL_LOGIN_TIMEOUT_S // 60}분 대기)")
        waited = 0
        while waited < MANUAL_LOGIN_TIMEOUT_S:
            await self.sleep(MANUAL_LOGIN_STEP_S)
            waited += MANUAL_LOGIN_STEP_S
            try:
                if await self.checker.login_state(page) == "in":
                    self.say("직접 로그인 확인 — 계속 진행합니다")
                    return "in"
            except Exception:
                pass
        self.say("직접 로그인 대기 시간이 지났습니다")
        return "out"

    async def watch(self, page, first: str | None = None) -> None:
        """구매 가능해질 때까지 상품 페이지를 확인합니다. first: 이미 열어 둔 상품 페이지의 판별 결과"""
        interval = cfg.interval_for(self.site, self.task)
        release = rel.parse_release(self.task.get("release_at", ""))
        failures, blocked, reminded = 0, 0, set()
        while True:
            if release:
                await self.remind(release, reminded)
            status, first = (first, None) if first else (await self.check(page), None)
            self.say(f"Searching: {STATE_NAMES[status]}")
            if status in FOUND:
                self.found_at = time.monotonic()  # 여기서부터 단계마다 걸린 시간을 로그에 남깁니다
                if self.on_found:
                    self.on_found()
                # 알림은 기다리지 않고 보냅니다 (결제 진행이 웹훅 전송을 기다리지 않게)
                self.notify(f"🔔 {STATE_NAMES[status]}: {self.title}\n결제를 진행합니다.\n{self.task['url']}")
                return
            failures = failures + 1 if status == "unknown" else 0
            blocked = blocked + 1 if self.last_code in SLOW_DOWN_CODES else 0
            if blocked == BLOCK_ALERT:
                await self.notifier.send(f"🐢 {self.title}: 접속 거부({self.last_code})가 {blocked}번 이어져 "
                                         f"확인 간격을 늘렸습니다\n{self.task['url']}")
            if blocked >= BLOCK_STOP:
                raise Decline(f"접속 거부({self.last_code})가 {blocked}번 이어져 멈췄습니다 — "
                              "사이트가 이 접속을 막고 있습니다. 한동안(30분 이상) 쉬었다가 주기를 늘려 다시 시작해 주세요")
            if failures == FAILURE_ALERT and not blocked:
                await self.notifier.send(f"⚠️ {self.title}: {FAILURE_ALERT}번 연속 확인 실패\n{self.task['url']}")
            if blocked:
                wait = block_wait(interval, blocked) + random.uniform(0, JITTER_SECONDS)
                self.say(f"Searching: 접속 거부({self.last_code}) {blocked}번째 — {wait:.0f}초 뒤 다시 확인")
            else:
                wait = backoff_wait(interval, failures) + random.uniform(0, JITTER_SECONDS)
            upcoming = rel.next_time(release, reminded) if release else None
            if upcoming:
                until = (upcoming - self.clock()).total_seconds()
                if 0 < until < wait:  # 10분 전·1분 전 알림과 발매 시각에 맞춰 깨어납니다
                    wait = until
            if not blocked and release and -BURST_BEFORE_S <= (self.clock() - release).total_seconds() <= BURST_AFTER_S:
                wait = min(wait, BURST_INTERVAL_S)  # 발매 직전·직후 집중 확인
            await self.sleep(wait)

    async def remind(self, release, reminded: set) -> None:
        """발매 10분 전·1분 전 알림. (발매 시각에는 따로 알리지 않고 바로 확인합니다)"""
        key, passed = rel.due_reminder(release, self.clock(), reminded)
        reminded.update(passed)
        if key and key != "release":
            when = rel.time_left(release, self.clock())
            self.say(f"발매 알림: {when}")
            await self.notifier.send(f"⏰ {self.title}: {when} ({release:%m/%d %H:%M})\n{self.task['url']}")

    async def check(self, page) -> str:
        self.last_code = 0
        try:
            # 응답이 오기 시작하면 바로 판별을 시작합니다 (판별 함수가 구매 버튼이 뜨길 기다림)
            response = await page.goto(self.task["url"], wait_until="commit", timeout=PAGE_TIMEOUT_MS)
        except Exception as error:
            self.say(f"Searching: 접속 오류 ({type(error).__name__}) {first_line(error)}")
            return "unknown"
        code = response.status if response else 0
        self.last_code = code
        if code in SLOW_DOWN_CODES:
            self.say(f"Searching: 접속 거부({code}) — 너무 자주 접속했거나 사이트가 이 접속을 막았습니다. 간격을 늘립니다")
            return "unknown"
        if code in RETRY_CODES:
            # 사이트가 몰려 터진 상태 — 포기하지 않고 간격을 벌려 계속 두드립니다.
            self.say(f"Searching: 접속 혼잡/제한({code}) — 멈추지 않고 재시도합니다")
            return "unknown"
        if code >= 400:
            self.say(f"Searching: 응답 코드 {code}")
            return "unknown"
        try:
            if getattr(self.checker, "CHECK_TAKES_TASK", False):
                status = await self.checker.check(page, self.task)  # 고른 사이즈의 재고까지 봄
            else:
                status = await self.checker.check(page)
        except Decline:
            raise  # 사이트가 '이 설정으로는 못 산다'고 분명히 알려 준 경우 (예: 없는 옵션) — 기다리지 않고 멈춤
        except Exception as error:
            self.say(f"Searching: 판별 오류 ({type(error).__name__}) {first_line(error)}")
            return "unknown"
        if status == "unknown":
            description = await self.checker.describe(page)
            self.say(f"Searching: 보이는 버튼 → {description}")
            if ai.on("assist"):  # 사이트 판별이 안 될 때만 AI에게 물어봅니다 (상품 페이지에서만)
                try:
                    status, why = await ai.judge_stock(description, await checkout.body_text(page),
                                                       self.task.get("size", ""))
                    self.say(f"Searching: AI 판단 → {STATE_NAMES[status]} ({why})")
                except Exception as error:
                    self.say(f"Searching: AI 판단 실패 ({type(error).__name__})")
        return status

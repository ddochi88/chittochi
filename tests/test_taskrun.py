"""Task 단계 테스트: 가짜 페이지·사이트·결제로 실제 접속 없이 확인합니다."""

import asyncio
from datetime import datetime

import pytest

import checkout
from checkout import Decline
from taskrun import TaskRunner

URL = "https://playshop.co.kr/product/a/1/"


class Response:
    def __init__(self, status=200):
        self.status = status


class FakePage:
    def __init__(self, codes=None):
        self.codes = list(codes or [])
        self.context = object()

    async def goto(self, url, **_):
        return Response(self.codes.pop(0) if self.codes else 200)


class FakeSite:
    def __init__(self, states, login="in", checkout_error=None, logged_in=True):
        self.states, self.login_result, self.checkout_error = list(states), login, checkout_error
        self.logged_in, self.logins = logged_in, 0

    async def login(self, page, user_id, password, log=None):
        self.logins += 1
        return self.login_result

    async def login_state(self, page):
        return "in" if self.logged_in else "out"

    async def check(self, page):
        return self.states.pop(0)

    async def describe(self, page):
        return "버튼 없음"

    async def start_checkout(self, page, task=None, log=None):
        if self.checkout_error:
            raise Decline(self.checkout_error)
        return page

    @staticmethod
    def order_done(url):
        return None


class FakePayment:
    def __init__(self, result=("complete", "ORDER-1")):
        self.result, self.revealed = result, False

    async def place_order(self, page):
        return page

    async def wait_result(self, context, order_done):
        return self.result


class FakeNotifier:
    def __init__(self):
        self.sent = []

    async def send(self, text, **_):
        self.sent.append(text)
        return True


def make_runner(site, payment=None, task=None):
    stages, waits, revealed, completed = [], [], [], []

    async def open_page():
        return FakePage()

    async def reveal(page):
        revealed.append(page)

    async def sleep(seconds):
        waits.append(seconds)

    async def on_complete(order):
        completed.append(order)

    runner = TaskRunner(
        task or {"id": "t", "site": "playshop", "name": "PS5", "url": URL},
        {"interval_seconds": 30}, {"id": "user", "password": "pw"},
        open_page=open_page, reveal=reveal, checker=site, notifier=FakeNotifier(),
        on_stage=lambda stage, note: stages.append(stage), on_complete=on_complete,
        payment=payment or FakePayment(), sleep=sleep,
    )
    return runner, stages, waits, revealed, completed


async def test_full_flow_reaches_complete():
    site = FakeSite(["sold_out", "sold_out", "in_stock"])
    runner, stages, waits, revealed, completed = make_runner(site)
    assert await runner.run() == "complete"
    assert stages == ["check", "monitor", "cart", "order", "order", "complete"]
    assert len(waits) == 2 and all(w >= 30 for w in waits)  # 품절일 때만 기다립니다
    assert site.logins == 0  # 미리 로그인돼 있으면 로그인 과정을 건너뜁니다
    assert len(revealed) == 1  # 키패드가 뜨면 창을 화면에 띄웁니다
    assert completed == ["ORDER-1"]
    assert any("키패드" in text for text in runner.notifier.sent)


async def test_in_stock_at_first_look_goes_straight_to_cart():
    """상품 페이지를 처음 열었을 때 구매 가능이면 기다리지도, 다시 열지도 않고 바로 결제로 갑니다."""
    site = FakeSite(["in_stock"])
    runner, stages, waits, *_ = make_runner(site)
    assert await runner.run() == "complete"
    assert waits == [] and site.states == []


async def test_logged_out_logs_in_then_reopens_product():
    site = FakeSite(["in_stock", "in_stock"], logged_in=False)
    runner, stages, *_ = make_runner(site)
    assert await runner.run() == "complete"
    assert site.logins == 1 and site.states == []  # 로그인 뒤 상품 페이지를 다시 확인


async def test_login_failure_declines():
    runner, stages, *_ = make_runner(FakeSite([], login="out", logged_in=False))
    assert await runner.run() == "decline"
    assert stages == ["check", "login", "decline"]
    assert any("Decline" in line and "로그인 실패" in line for line in runner.lines)


async def test_payment_failure_declines_with_reason():
    runner, stages, *_ = make_runner(FakeSite(["in_stock"]), FakePayment(("decline", "잔액이 부족")))
    assert await runner.run() == "decline"
    assert stages[-1] == "decline"
    assert any("잔액이 부족" in text for text in runner.notifier.sent)


async def test_checkout_problem_declines():
    runner, stages, *_ = make_runner(FakeSite(["reserve"], checkout_error="옵션 선택이 필요한 상품"))
    assert await runner.run() == "decline"
    assert stages == ["check", "monitor", "cart", "decline"]


async def test_busy_site_keeps_retrying_instead_of_declining():
    """발매 때 사이트가 몰려 429가 나도 포기하지 않고, 풀리면 바로 구매합니다."""
    site = FakeSite(["in_stock"])
    runner, stages, *_ = make_runner(site)

    async def open_busy():
        return FakePage([429])  # 첫 접속은 혼잡(429), 그 다음엔 정상(200)

    runner.open_page = open_busy
    assert await runner.run() == "complete"
    assert any("접속 거부(429)" in line for line in runner.lines)


async def test_release_time_shortens_wait():
    task = {"id": "t", "site": "playshop", "name": "PS5", "url": URL, "release_at": "2026-12-01 10:00"}
    runner, _, waits, *_ = make_runner(FakeSite(["sold_out", "in_stock"]), task=task)
    runner.clock = lambda: datetime(2026, 12, 1, 9, 59, 50)
    await runner.run()
    assert waits == [1.5]  # 발매 30초 전부터는 1.5초 간격으로 집중 확인
    reminders = [t for t in runner.notifier.sent if t.startswith("⏰")]
    assert len(reminders) == 1 and "발매 약 1분 전" in reminders[0]  # 지난 '10분 전'은 건너뜀


async def test_burst_ends_after_release_window():
    task = {"id": "t", "site": "playshop", "name": "PS5", "url": URL, "release_at": "2026-12-01 10:00"}
    runner, _, waits, *_ = make_runner(FakeSite(["sold_out", "in_stock"]), task=task)
    runner.clock = lambda: datetime(2026, 12, 1, 10, 3, 0)  # 발매 3분 뒤(집중창 2분 지남) → 평소 간격
    await runner.run()
    assert len(waits) == 1 and waits[0] >= 10


async def test_notifications_do_not_block_checkout():
    """웹훅이 느려도 결제 단계는 기다리지 않습니다."""
    class SlowNotifier(FakeNotifier):
        async def send(self, text, **_):
            await asyncio.sleep(5)
            return await super().send(text)

    runner, stages, *_ = make_runner(FakeSite(["in_stock"]))
    runner.notifier = SlowNotifier()
    order = []

    async def on_complete(_order):
        order.append(asyncio.get_running_loop().time())

    runner.on_complete = on_complete
    started = asyncio.get_running_loop().time()
    await runner.run()
    assert stages[-1] == "complete"
    assert order[0] - started < 1  # 결제 완료까지 웹훅(5초)을 기다리지 않음
    assert len(runner.notifier.sent) == 2  # 끝난 뒤에는 알림도 모두 보냄


async def test_ten_minute_reminder_wakes_on_time():
    task = {"id": "t", "site": "playshop", "name": "PS5", "url": URL, "release_at": "2026-12-01 10:00"}
    runner, _, waits, *_ = make_runner(FakeSite(["sold_out", "in_stock"]), task=task)
    runner.clock = lambda: datetime(2026, 12, 1, 9, 49, 40)  # 10분 전 알림(9:50)까지 20초
    await runner.run()
    assert waits == [20]


async def test_stop_is_recorded_and_propagates():
    runner, stages, *_ = make_runner(FakeSite(["sold_out"] * 5))

    async def stop(_seconds):
        raise asyncio.CancelledError

    runner.sleep = stop
    with pytest.raises(asyncio.CancelledError):
        await runner.run()
    assert stages[-1] == "stopped"


def test_read_result():
    none = lambda url: None
    assert checkout.read_result("https://playshop.co.kr/order/order_result.html?order_id=7", "",
                                lambda url: "7") == ("complete", "7")
    assert checkout.read_result("https://order.pay.naver.com/complete", "결제가 완료되었습니다", none) == ("complete", "")
    assert checkout.read_result("https://order.pay.naver.com/x", "카드 승인이 거절되었습니다", none)[0] == "decline"
    # 쇼핑몰 페이지의 안내 글자는 판별에 쓰지 않습니다
    assert checkout.read_result("https://playshop.co.kr/product/a/1/", "결제 실패 시 환불 안내", none) is None
    assert checkout.read_result("https://order.pay.naver.com/x", "주문 정보를 확인해 주세요", none) is None
    # 쇼핑몰의 주문·결제 결과 페이지 글자는 씁니다 (Tune처럼 결제 후 쇼핑몰로 돌아오는 경우)
    assert checkout.read_result("https://tune.kr/checkout/result", "주문이 완료되었습니다", none) == ("complete", "")
    assert checkout.read_result("https://tune.kr/checkout", "결제에 실패했습니다", none)[0] == "decline"


def test_naver_hosts():
    assert checkout.is_naver("https://order.pay.naver.com/o/1")
    assert checkout.is_naver_login("https://nid.naver.com/nidlogin.login")
    assert not checkout.is_naver("https://naver.com.evil.kr/")
    assert checkout.PAY_BUTTON.search("결제하기") and checkout.PAY_BUTTON.search("12,000원 결제하기")
    assert checkout.PAY_BUTTON.search("동의하고 결제하기")  # 실제 네이버페이 화면의 버튼
    assert not checkout.PAY_BUTTON.search("결제하기 전 확인사항")


class OwnPaySite(FakeSite):
    """무신사처럼 자기 결제(무신사페이)와 사이즈별 재고 판별을 가진 스토어"""
    PAY_NAME = "무신사페이"
    CHECK_TAKES_TASK = True

    def __init__(self, states):
        super().__init__(states)
        self.placed, self.seen_tasks = [], []

    async def check(self, page, task=None):
        self.seen_tasks.append(task)
        return self.states.pop(0)

    async def place_order(self, page):
        self.placed.append(page)
        return page


async def test_store_with_own_payment_uses_it():
    site = OwnPaySite(["in_stock"])
    payment = FakePayment()
    payment.place_order = None  # 네이버페이 공통 흐름을 쓰면 오류가 나도록
    task = {"id": "t", "site": "musinsa", "name": "팬츠", "url": "https://www.musinsa.com/products/1", "size": "L"}
    runner, stages, *_ = make_runner(site, payment, task)
    assert await runner.run() == "complete"
    assert len(site.placed) == 1
    assert site.seen_tasks[0]["size"] == "L"
    assert any("무신사페이" in text for text in runner.notifier.sent)


class ManualPaySite(FakeSite):
    """KREAM처럼 자체 결제 화면이라 봇이 결제를 누르지 않고 창만 띄우는 스토어"""
    MANUAL_PAY = True
    CHECK_TAKES_TASK = True

    async def check(self, page, task=None):
        return self.states.pop(0)


async def test_manual_pay_store_shows_window_without_placing_order():
    site = ManualPaySite(["sold_out", "in_stock"])
    payment = FakePayment()
    payment.place_order = None  # 결제 버튼을 누르는 흐름을 타면 오류가 나도록
    task = {"id": "t", "site": "kream", "name": "장갑", "url": "https://kream.co.kr/products/1109909"}
    runner, stages, waits, revealed, completed = make_runner(site, payment, task)
    shown = []

    async def show(page):
        shown.append(page)

    runner.show = show
    assert await runner.run() == "complete"
    assert len(shown) == 1 and revealed == []  # 키패드용이 아니라 보통 크기 창으로 띄움
    assert any("결제하기" in text and "직접" in text for text in runner.notifier.sent)
    assert completed == ["ORDER-1"]


async def test_403_slows_down_from_the_first_time_and_skips_release_burst():
    """403은 '너무 자주 접속함' 신호: 첫 번째부터 간격을 2배, 4배로 늘리고 발매 집중 확인(1.5초)도 하지 않습니다."""
    task = {"id": "t", "site": "playshop", "name": "PS5", "url": URL, "release_at": "2026-12-01 10:00"}
    runner, _, waits, *_ = make_runner(FakeSite(["in_stock"]), task=task)
    runner.clock = lambda: datetime(2026, 12, 1, 10, 0, 5)  # 발매 직후 (평소엔 1.5초 간격)
    page = FakePage([403, 403])

    async def open_page():
        return page

    runner.open_page = open_page
    assert await runner.run() == "complete"
    assert 60 <= waits[0] < 66 and 120 <= waits[1] < 126  # 30초 × 2, × 4 (+ 흔들림 최대 5초)


async def test_403_that_never_ends_stops_the_task():
    runner, stages, waits, *_ = make_runner(FakeSite([]))
    page = FakePage([403] * 20)

    async def open_page():
        return page

    runner.open_page = open_page
    assert await runner.run() == "decline"
    assert len(waits) == 9 and max(waits) < 30 * 8 + 6  # 10번째에서 멈춤, 최대 8배
    assert any("간격을 늘렸습니다" in text for text in runner.notifier.sent)
    assert any("멈췄습니다" in text for text in runner.notifier.sent)


async def test_keypad_rings_and_logs_time_from_found():
    site = FakeSite(["in_stock"])
    runner, *_ = make_runner(site)
    rings = []
    runner.on_keypad = lambda: rings.append(1)
    assert await runner.run() == "complete"
    assert rings == [1]  # 비밀번호 창이 뜨면 소리
    assert any("비밀번호 창까지" in line and "초" in line for line in runner.lines)
    assert any("■ Add to cart" in line and "(+" in line for line in runner.lines)  # 단계별 걸린 시간


async def test_runner_keeps_values_for_purchase_history():
    runner, *_ = make_runner(FakeSite(["in_stock"]))
    assert await runner.run() == "complete"
    assert runner.order == "ORDER-1" and runner.reason == ""
    assert runner.reached == "order"
    assert runner.found_to_pay is not None and runner.found_to_pay >= 0
    assert runner.duration is not None and runner.duration >= runner.found_to_pay

    runner, *_ = make_runner(FakeSite(["reserve"], checkout_error="옵션 선택이 필요한 상품"))
    assert await runner.run() == "decline"
    assert runner.reason == "옵션 선택이 필요한 상품"
    assert runner.reached == "cart" and runner.found_to_pay is None

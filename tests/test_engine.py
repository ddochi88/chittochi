"""계정 창·Task 관리 테스트 (실제 Chrome 없이)"""

import asyncio
import json

from engine import Engine, safe_name

URL = "https://playshop.co.kr/product/a/1/"


class PurchaseNotifier:
    def __init__(self):
        self.sent = []

    async def send_purchase(self, text):
        self.sent.append(text)
        return True


def make_engine(tmp_path, accounts=None):
    logs, events = [], []
    engine = Engine(tmp_path, emit=lambda kind, value=None: events.append((kind, value)), log=logs.append)
    engine.accounts = {"playshop": accounts or []}
    return engine, logs, events


async def test_order_complete_sends_purchase_webhook_once(tmp_path):
    engine, logs, _ = make_engine(tmp_path)
    engine.notifier = PurchaseNotifier()
    await engine.purchased("playshop", "a", "20261129-0001", "PS5 Pro 2TB")
    await engine.purchased("playshop", "a", "20261129-0001", "PS5 Pro 2TB")  # 같은 페이지 새로고침
    assert engine.notifier.sent == ["🎉 구매 성공: PS5 Pro 2TB\n사이트: PlayShop · 계정: a (주문번호 20261129-0001)"]
    assert any("구매 성공" in line for line in logs)


def test_order_done_url():
    from sites import playshop

    assert playshop.order_done("https://playshop.co.kr/order/order_result.html?order_id=20261129-0001") == "20261129-0001"
    assert playshop.order_done("https://www.playshop.co.kr/order/order_result.html") == ""
    assert playshop.order_done("https://playshop.co.kr/order/orderform.html") is None
    assert playshop.order_done("https://evil.com/order/order_result.html") is None


def test_account_window_starts_closed(tmp_path):
    engine, _, _ = make_engine(tmp_path)
    window = engine.account_window("playshop", {"id": "a"})
    assert not window.is_open and window.mode is None and not window.offscreen


def test_extension_extra_builds_activation_and_pin(tmp_path):
    engine, _, _ = make_engine(tmp_path)
    assert engine.extension_extra() == {}  # 아무것도 안 넣으면 빈 값
    engine.set_extension_auth("0123789", "")
    extra = engine.extension_extra()
    assert extra["loggedIn"] is True and extra["license"] == "0123789" and "npayAccountInfos" not in extra
    engine.set_extension_auth("0123789", "123456")
    extra = engine.extension_extra()
    assert extra["paymentType"] == "npay" and extra["npayAccountInfos"] == "123456" and extra["npayKeypadSpeed"] == 1


def test_clean_interval_clamped_to_one_hour(tmp_path):
    engine, _, _ = make_engine(tmp_path)
    engine.set_clean_interval(0.1)
    assert engine.clean_interval == 3600
    engine.set_clean_interval(48)
    assert engine.clean_interval == 48 * 3600


def test_heavy_assets_block_only_shop_images():
    from engine import HEAVY_ASSETS

    assert HEAVY_ASSETS.search("https://ecimg.cafe24img.com/pg1006/web/a.jpg")
    assert HEAVY_ASSETS.search("https://shooook.co.kr/shk/icons/naverpay.svg")
    assert HEAVY_ASSETS.search("https://playshop.co.kr/skin_img/ico.svg?v=2")
    assert not HEAVY_ASSETS.search("https://static.toss.im/icons/png/logo.png")  # 결제 화면은 그대로
    assert not HEAVY_ASSETS.search("https://ssl.pstatic.net/static/pay/keypad.png")
    assert not HEAVY_ASSETS.search("https://m.pay.naver.com/a.png")
    assert not HEAVY_ASSETS.search("https://playshop.co.kr/order/orderform.html")


def test_extensions_are_shared_with_windows(tmp_path):
    engine, _, _ = make_engine(tmp_path)
    window = engine.account_window("playshop", {"id": "a"})
    engine.run(engine.set_extensions([str(tmp_path / "ext")])).result(timeout=5)
    assert window.extensions() == [str(tmp_path / "ext")]


async def test_start_task_without_account_declines(tmp_path):
    engine, _, events = make_engine(tmp_path, [{"id": "a", "password": "p"}])
    await engine.start_task({"id": "t1", "site": "playshop", "url": URL, "name": "x", "account": "nobody"}, {})
    assert ("task_end", ("t1", "")) in events
    assert any(kind == "task" and value[1] == "decline" for kind, value in events)
    assert not engine.tasks


async def test_same_account_cannot_run_two_tasks(tmp_path):
    engine, _, events = make_engine(tmp_path, [{"id": "a", "password": "p"}])
    engine.busy[("playshop", "a")] = "t1"
    await engine.start_task({"id": "t2", "site": "playshop", "url": URL, "name": "x", "account": "a"}, {})
    assert ("task", ("t2", "decline", "같은 계정을 쓰는 다른 Task가 실행 중입니다")) in events


def test_naver_state_reads_saved_cookies(tmp_path):
    engine, _, _ = make_engine(tmp_path)
    assert engine.naver_state() == "out"
    engine.profiles.mkdir(parents=True)
    engine.naver_file.write_text(json.dumps([{"name": "NID_AUT", "value": "x", "domain": ".naver.com", "path": "/"}]),
                                 encoding="utf-8")
    assert engine.naver_state() == "in"


def test_task_log_is_saved_when_task_ends(tmp_path):
    engine, _, _ = make_engine(tmp_path)

    class Runner:
        result = "decline"
        lines = ["[2026-11-29 10:00:00] ■ 로그인", "[2026-11-29 10:00:05] ■ Decline — 로그인 실패"]

    path = engine.save_task_log({"site": "playshop", "name": "PS5 Pro/2TB"}, "user@x", Runner())
    assert path.parent.parent == tmp_path / "logs" / "tasks"
    assert path.name.endswith("_playshop_user_x_PS5_Pro_2TB_decline.log")
    assert "Decline" in path.read_text(encoding="utf-8")


def test_safe_name_keeps_korean():
    assert safe_name("플레이 5 / 2TB") == "플레이_5_2TB"


async def test_my_chrome_runs_one_task_per_store(tmp_path):
    """내 크롬은 로그인 창이 하나라 같은 스토어 Task는 계정이 달라도 한 번에 하나만 돕니다."""
    engine, _, events = make_engine(tmp_path, [{"id": "a", "password": "p"}, {"id": "b", "password": "p"}])
    engine.busy[("playshop", "@my_chrome")] = "t1"
    await engine.start_task({"id": "t2", "site": "playshop", "url": URL, "name": "x", "account": "b",
                             "my_chrome": True}, {})
    assert ("task", ("t2", "decline", "내 크롬에서 같은 스토어 Task가 이미 실행 중입니다")) in events
    assert engine.my_window.profile == tmp_path / "profiles" / "my_chrome"


async def test_attached_chrome_is_none_without_debug_port(tmp_path):
    engine, *_ = make_engine(tmp_path)

    class NoChrome:
        class chromium:
            @staticmethod
            async def connect_over_cdp(url, timeout=0):
                raise ConnectionError(url)

    async def driver():
        return NoChrome

    engine.driver = driver
    assert await engine.attached_chrome() is None  # 연결 모드 크롬이 없으면 치또치가 띄우는 창을 씀

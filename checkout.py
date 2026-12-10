"""네이버페이 결제 진행 (사이트 공통)

상품 페이지의 네이버페이 구매 버튼 → 네이버페이 주문서 → '결제하기' → 비밀번호 키패드.
비밀번호 키패드는 자동으로 입력하지 않습니다. 키패드가 뜨면 창을 화면에 띄워 사용자가 직접 입력하고,
그 뒤 결제 완료/실패 화면을 읽어 결과를 돌려줍니다.

네이버페이 화면 구조는 실제 결제로 확인하지 못해 글자·주소 위주로 판별합니다.
"""

import asyncio
import re
from urllib.parse import urlparse

# 네이버페이 화면의 결제 버튼 — 실제 PlayShop 결제 때는 '동의하고 결제하기' (m.pay.naver.com/instantPay)
PAY_BUTTON = re.compile(r"^\s*(동의하고\s*)?(\d[\d,]*\s*원\s*)?결제하기\s*$")
KEYPAD_URL = re.compile(r"keypad|pin|passw|pwd|auth", re.I)
DONE_TEXT = re.compile(r"결제가\s*완료|주문이\s*완료|결제\s*완료되었습니다|주문\s*완료되었습니다")
FAIL_TEXT = re.compile(
    r"결제(에|가)?\s*실패|승인(이)?\s*(거절|실패)|잔액이\s*부족|한도(를|가)?\s*초과|"
    r"비밀번호.{0,15}(초과|잠금|잠겼)"
)
SHOP_ORDER_PATH = re.compile(r"/(checkout|orders?|order_result|complete|buy/)", re.I)  # 쇼핑몰의 주문·결제 결과 페이지
OPEN_TIMEOUT_S = 20
PLACE_TIMEOUT_MS = 30000
KEYPAD_TIMEOUT_S = 30
RESULT_TIMEOUT_S = 600  # 키패드가 뜬 뒤 결제 결과를 기다리는 시간 (10분)
STEP_S = 0.1  # 창·버튼·키패드가 떴는지 보는 간격 (짧을수록 빨리 넘어감)
RESULT_STEP_S = 1  # 결제 결과를 읽는 간격 (페이지 글자를 읽어서 조금 느슨하게)


class Decline(Exception):
    """이 Task를 결제 실패(Decline)로 끝냅니다. 메시지는 이유입니다."""


def is_naver(url: str) -> bool:
    host = urlparse(url or "").hostname or ""
    return host == "naver.com" or host.endswith(".naver.com")


def is_naver_login(url: str) -> bool:
    return (urlparse(url or "").hostname or "") == "nid.naver.com"


def read_result(url: str, text: str, order_done) -> tuple[str, str] | None:
    """결제 결과 판별. ('complete', 주문번호) / ('decline', 이유) / None(아직)"""
    order = order_done(url)
    if order is not None:
        return "complete", order
    if not is_naver(url) and not SHOP_ORDER_PATH.search(urlparse(url or "").path):
        return None  # 쇼핑몰 상품·안내 페이지의 글자는 판별에 쓰지 않습니다
    failed = FAIL_TEXT.search(text or "")
    if failed:
        return "decline", failed.group(0)
    if DONE_TEXT.search(text or ""):
        return "complete", ""
    return None


async def body_text(page) -> str:
    try:
        return await page.locator("body").inner_text(timeout=1500)
    except Exception:
        return ""


async def open_naverpay(page, click) -> object:
    """click()으로 네이버페이 구매 버튼을 누른 뒤 열린 네이버페이 페이지를 돌려줍니다. (새 창 또는 같은 탭)"""
    context = page.context
    await click()
    for _ in range(int(OPEN_TIMEOUT_S / STEP_S)):
        for candidate in reversed(context.pages):
            if is_naver(candidate.url):
                return candidate  # 다 뜨길 기다리지 않고 바로 넘깁니다 (place_order가 버튼을 기다림)
        await asyncio.sleep(STEP_S)
    raise Decline("네이버페이 주문창이 열리지 않았습니다")


NAVER_LOGIN_NEEDED = "네이버 로그인이 필요합니다 (Setting → 네이버페이 계정에서 로그인)"


def keypad_page(context):
    """키패드(새 창이나 iframe)가 떠 있는 페이지. 없으면 None"""
    for candidate in reversed(context.pages):
        if any(is_naver(f.url) and KEYPAD_URL.search(urlparse(f.url).path + "?" + urlparse(f.url).query)
               for f in candidate.frames):
            return candidate
    return None


async def place_order(page) -> object:
    """네이버페이 주문서에서 '결제하기'를 누르고, 비밀번호 키패드가 뜬 페이지를 돌려줍니다.
    (PG 방식 네이버페이처럼 버튼 없이 바로 키패드가 뜨면 그대로 돌려줍니다)"""
    context = page.context

    def pay_button(target):
        # 접근성 이름으로 먼저 찾습니다. 버튼에 눈에 안 보이는 글자가 섞여 있으면
        # filter(has_text=정규식)으로는 안 잡힐 수 있어서(튠에서 확인된 문제),
        # get_by_role를 1순위로 두고 안 되면 글자 필터로 폴백합니다.
        role = target.get_by_role("button", name=PAY_BUTTON).first
        return role, target.locator("button:visible, a:visible").filter(has_text=PAY_BUTTON).first

    role_btn, text_btn = pay_button(page)
    for _ in range(int(PLACE_TIMEOUT_MS / 1000 / STEP_S)):
        if page.is_closed():  # 결제창이 바뀌며 닫히면 열린 네이버 창을 이어서 봅니다
            page = next((p for p in reversed(context.pages) if is_naver(p.url)), page)
            role_btn, text_btn = pay_button(page)
        if is_naver_login(page.url):
            raise Decline(NAVER_LOGIN_NEEDED)
        keypad = keypad_page(context)
        if keypad:
            return keypad
        button = role_btn if await role_btn.count() else text_btn
        if await button.count():
            await button.click()
            return await wait_keypad(page)
        await asyncio.sleep(STEP_S)
    raise Decline("네이버페이 화면에서 '결제하기' 버튼이나 키패드를 찾지 못했습니다")


async def wait_keypad(page) -> object:
    """키패드가 뜬 페이지를 찾습니다. 못 찾아도 사용자가 볼 수 있게 마지막 페이지를 돌려줍니다."""
    context = page.context
    for _ in range(int(KEYPAD_TIMEOUT_S / STEP_S)):
        keypad = keypad_page(context)
        if keypad:
            return keypad
        await asyncio.sleep(STEP_S)
    return context.pages[-1] if context.pages else page


async def wait_result(context, order_done, timeout_s: int = RESULT_TIMEOUT_S) -> tuple[str, str]:
    """사용자가 비밀번호를 넣은 뒤 결과를 기다립니다. ('complete', 주문번호) 또는 ('decline', 이유)"""
    for _ in range(int(timeout_s / RESULT_STEP_S)):
        pages = [p for p in context.pages if not p.is_closed()]
        if not pages:
            return "decline", "결제 창이 닫혔습니다"
        for page in pages:
            result = read_result(page.url, await body_text(page), order_done)
            if result:
                return result
        await asyncio.sleep(RESULT_STEP_S)
    return "decline", f"결제 시간 초과 ({timeout_s // 60}분)"

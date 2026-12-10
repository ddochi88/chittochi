"""PlayShop(카페24) 상품 상태·로그인 판별, 결제 진행

상품 페이지의 구매 영역(.productAction) 구조:
- 품절: 'SOLD OUT' 버튼(button.disabled)만 보임, 구매 버튼(a.action-buy)은 숨김
- 구매 가능: a.action-buy 안의 '바로 구매'(#actionBuy)가 보임
- 예약 주문: a.action-buy 안의 '예약 주문'(#actionReserve)이 보임
로그인 여부: 카페24 상단 모듈 .xans-layout-statelogon(로그인) / .xans-layout-statelogoff(로그아웃)

결제 (2026-11 실제 주문서로 확인):
바로 구매 → /order/orderform.html → 결제수단 input[name=addr_paymethod][value=naverpay] 선택
→ #allAgree(전체 동의) → #btn_payment(결제하기) → 네이버페이 창
"""

import asyncio
import re
from urllib.parse import parse_qs, urlparse

SOLD_OUT = ".productAction button.disabled:visible"
READY = f"{SOLD_OUT}, .productAction a.action-buy:visible"
SOLD_TEXT = re.compile(r"sold\s*out", re.I)
BUY_TEXT = re.compile(r"바로\s*구매")
RESERVE_TEXT = re.compile(r"예약")
READY_TIMEOUT_MS = 15000
CHECK_TRIES = 30  # 0.1초씩 최대 3초 동안 버튼 표시가 정해지길 기다립니다
CHECK_STEP_MS = 100
SOLD_CONFIRM = 3  # 품절은 0.1초 간격으로 3번 연속 같아야 확정 (스크립트가 버튼을 바꾸는 중일 수 있음)

# 구매 영역의 세 신호를 한 번에 읽습니다 (왕복을 줄여 빠르게)
STATE_JS = r"""() => {
  const area = document.querySelector('.productAction');
  if (!area) return null;
  const shown = e => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const sold = [...area.querySelectorAll('button.disabled')].some(e => shown(e) && /sold\s*out/i.test(e.innerText));
  const buy = (e => shown(e) && /바로\s*구매/.test(e.innerText))(area.querySelector('#actionBuy'));
  const reserve = (e => shown(e) && /예약/.test(e.innerText))(area.querySelector('#actionReserve'));
  return [sold, buy, reserve];
}"""


def classify(sold: bool, buy: bool, reserve: bool) -> str:
    """'in_stock', 'reserve', 'sold_out', 'unknown' 중 하나. 신호가 엇갈리면 unknown."""
    available = buy or reserve
    if sold and not available:
        return "sold_out"
    if available and not sold:
        return "reserve" if reserve else "in_stock"
    return "unknown"


async def check(page) -> str:
    """구매 가능·예약은 보이는 즉시, 품절은 잠깐 확인한 뒤 돌려줍니다."""
    await page.locator(READY).first.wait_for(timeout=READY_TIMEOUT_MS)
    sold_seen = 0
    for _ in range(CHECK_TRIES):
        signals = await page.evaluate(STATE_JS)
        state = classify(*signals) if signals else "unknown"
        if state in ("in_stock", "reserve"):
            return state
        sold_seen = sold_seen + 1 if state == "sold_out" else 0
        if sold_seen >= SOLD_CONFIRM:
            return "sold_out"
        await page.wait_for_timeout(CHECK_STEP_MS)
    return "sold_out" if sold_seen else "unknown"


async def describe(page) -> str:
    """판별에 실패했을 때 구매 영역에 보이는 버튼을 알려줍니다."""
    items = await page.locator(".productAction a:visible, .productAction button:visible").evaluate_all(
        """els => els.map(e => `${e.tagName.toLowerCase()}.${(e.getAttribute('class') || '').trim().replace(/\\s+/g, '.')} [${e.innerText.trim().replace(/\\s+/g, ' ')}]`)"""
    )
    return " | ".join(items) or "보이는 버튼 없음"


LOGIN_URL = "https://playshop.co.kr/member/login.html"
# 로그인 페이지에 같은 입력칸을 가진 폼이 두 개 있어 보이는 것만 씁니다.
ID_FIELD = "input[name=member_id]:visible"
PASSWORD_FIELD = "input[name=member_passwd]:visible"
LOGIN_BUTTON = "a[onclick*='MemberAction.login']:visible, button.loginBtn:visible"
LOGIN_WAIT_MS = 15000
LOAD_WAIT_MS = 3000  # Task 창은 이미지를 받지 않아 금방 끝납니다
# 로그인 페이지는 다 뜬 직후 '아이디 저장' 스크립트가 아이디 칸을 저장값(빈 값)으로 덮어씁니다.
# 로딩이 끝난 뒤 넣고, 짧게 기다렸다가 값이 그대로인지 확인합니다. 지워졌으면 다시 넣습니다.
FILL_SETTLE_MS = 150
FILL_TRIES = 8


async def login(page, user_id: str, password: str, log=None) -> str:
    """로그인 페이지에서 아이디·비밀번호를 넣고 로그인합니다. 'in', 'out', 'unknown' 중 하나.

    보안문자·추가 인증이 뜨면 그 창에서 사용자가 직접 마무리합니다.
    """
    await page.goto(LOGIN_URL, wait_until="domcontentloaded")
    if await login_state(page) == "in":  # 이미 로그인되어 있으면 바로 끝
        return "in"
    field = page.locator(ID_FIELD).first
    try:
        await field.wait_for(timeout=LOGIN_WAIT_MS)
    except Exception:
        return await login_state(page)  # 이미 로그인되어 있으면 입력칸 대신 다른 페이지로 넘어감
    try:
        await page.wait_for_load_state("load", timeout=LOAD_WAIT_MS)
    except Exception:
        pass  # 일부 광고가 늦게 떠도 입력은 진행합니다
    password_field = page.locator(PASSWORD_FIELD).first
    for _ in range(FILL_TRIES):
        await field.fill(user_id)
        await password_field.fill(password)
        await page.wait_for_timeout(FILL_SETTLE_MS)
        if await field.input_value() == user_id and await password_field.input_value() == password:
            break
    button = page.locator(LOGIN_BUTTON).first
    try:
        async with page.expect_navigation(wait_until="domcontentloaded", timeout=LOGIN_WAIT_MS):
            if await button.count():
                await button.click()
            else:
                await page.locator(PASSWORD_FIELD).first.press("Enter")
    except Exception:
        pass  # 비밀번호가 틀리면 경고창만 뜨고 페이지가 바뀌지 않습니다
    return await login_state(page)  # 상단 모듈로 바로 판별 (기다리지 않음)


async def login_state(page) -> str:
    """카페24 상단 모듈로 'in', 'out', 'unknown'. 화면에 안 보여도(숨은 메뉴) 읽습니다. 기다리지 않습니다."""
    logon, logoff = await page.evaluate("""() => [
      document.querySelectorAll('.xans-layout-statelogon, a[href*="/Member/logout"]').length,
      document.querySelectorAll('.xans-layout-statelogoff, a[href*="/member/login.html"]').length]""")
    if logon and not logoff:
        return "in"
    if logoff and not logon:
        return "out"
    return "unknown"


# ── 결제 ────────────────────────────────────────────────────────

BUY_LINK = ".productAction a.action-buy"
OPTION_SELECT = "select[id^=product_option_id]:visible"
ORDER_FORM = re.compile(r"/order/orderform\.html")
NAVERPAY_RADIO = "input[name=addr_paymethod][value=naverpay]"
PAY_BUTTON = "#btn_payment"
STEP_TIMEOUT_MS = 15000

NAVERPAY_LABEL = "label[for='{id}']"
FINAL_CHECK_MS = 150  # 결제하기 전에 결제수단이 되돌려지지 않았는지 보는 시간
# 약관 전체 동의 (숨은 체크박스라 스크립트로 누릅니다). 결과: 'ok' 또는 빠진 것
AGREE_JS = r"""() => {
  const all = document.querySelector('#allAgree');
  if (all && !all.checked) all.click();
  for (const box of document.querySelectorAll('input[type=checkbox][id^=chk_purchase_agreement], #mallAgree, #personAgree')) {
    if (!box.checked) box.click();
  }
  // '결제수단과 입력정보를 다음에도 사용' — 다음 주문서부터 네이버페이가 골라져 있어 선택 단계(약 1초)를 건너뜀
  const save = document.querySelector('#save_paymethod');
  if (save && !save.checked) save.click();
  return 'ok';
}"""
# 지금 실제로 골라진 결제수단 (주문서 스킨이 보이는 항목을 눌러야 바뀌므로 꼭 확인합니다)
CHOSEN_JS = "() => (document.querySelector('input[name=addr_paymethod]:checked') || {}).value || ''"
# 바로 구매 때 뜨는 '동일상품이 장바구니에 N개 있습니다. 함께 구매하시겠습니까?' → 취소 (지금 상품만 구매)
CART_MERGE = re.compile(r"장바구니.*(함께|같이)\s*구매|동일\s*상품.*장바구니", re.S)


def answer_dialog(message: str) -> bool:
    """사이트 확인창에 '확인'(True) / '취소'(False). 장바구니 상품을 함께 사자는 물음만 취소합니다."""
    return not CART_MERGE.search(message or "")


async def choose_naverpay(page) -> None:
    """결제수단 '네이버페이'를 보이는 항목을 눌러 고르고, 실제로 바뀌었는지 확인합니다."""
    from checkout import Decline

    if await page.evaluate(CHOSEN_JS) == "naverpay":  # 이미 네이버페이 (지난번 결제수단 저장 등)
        return
    # 스크립트로 누르면(label.click()) 잠깐 바뀌었다가 스킨이 토스로 되돌립니다 — 실제 PlayShop에서 확인.
    # 그래서 꼭 실제 마우스 클릭으로 누릅니다. force=True: '움직임이 멈출 때까지' 기다리는 검사만 건너뜀.
    radio = page.locator(NAVERPAY_RADIO).first
    radio_id = await radio.get_attribute("id")
    label = page.locator(NAVERPAY_LABEL.format(id=radio_id)).first if radio_id else None
    for _ in range(3):
        if label is not None and await label.count():
            await label.click(force=True, timeout=3000)
        else:
            await radio.check(force=True, timeout=3000)
        await page.wait_for_timeout(100)  # 스킨 스크립트가 선택을 되돌리는지 잠깐 보고 확인합니다
        if await page.evaluate(CHOSEN_JS) == "naverpay":
            return
    raise Decline(f"결제수단을 네이버페이로 바꾸지 못했습니다 (지금: {await page.evaluate(CHOSEN_JS) or '없음'})")


async def start_checkout(page, task: dict | None = None, log=None):
    """바로 구매 → 주문서에서 네이버페이 선택·약관 동의 → 결제하기 → 열린 네이버페이 창을 돌려줍니다."""
    from checkout import Decline, open_naverpay  # 사이트 모듈을 가볍게 유지하려고 여기서 읽습니다

    if await page.locator(OPTION_SELECT).count():
        raise Decline("옵션 선택이 필요한 상품은 자동으로 진행하지 않습니다")
    alerts = []

    def on_dialog(dialog):
        alerts.append(dialog.message)
        asyncio.ensure_future(dialog.accept() if answer_dialog(dialog.message) else dialog.dismiss())

    page.on("dialog", on_dialog)

    button = page.locator(BUY_LINK).filter(visible=True).first
    try:
        await button.click(timeout=5000)
        await page.wait_for_url(ORDER_FORM, wait_until="commit", timeout=STEP_TIMEOUT_MS)
    except Exception:
        if "/member/login" in page.url:
            raise Decline("로그인이 풀렸습니다 — Account에서 다시 로그인해 주세요")
        raise Decline("주문서로 넘어가지 못했습니다" + (f" ({alerts[-1]})" if alerts else ""))

    try:
        await page.locator(NAVERPAY_RADIO).wait_for(state="attached", timeout=STEP_TIMEOUT_MS)
        await page.locator(PAY_BUTTON).wait_for(state="visible", timeout=STEP_TIMEOUT_MS)
    except Exception:
        raise Decline("주문서에서 네이버페이 결제수단을 찾지 못했습니다")
    await choose_naverpay(page)
    await page.evaluate(AGREE_JS)
    await page.wait_for_timeout(FINAL_CHECK_MS)
    if await page.evaluate(CHOSEN_JS) != "naverpay":  # 동의 처리나 스킨 스크립트가 되돌리지 않았는지 한 번 더
        await choose_naverpay(page)
        await page.wait_for_timeout(FINAL_CHECK_MS)
        if await page.evaluate(CHOSEN_JS) != "naverpay":
            raise Decline("결제수단이 네이버페이가 아닙니다 — 결제하지 않고 멈춥니다")

    try:
        return await open_naverpay(page, lambda: page.locator(PAY_BUTTON).click())
    except Decline as reason:
        raise Decline(f"{reason}" + (f" — 사이트 알림: {alerts[-1]}" if alerts else ""))


ORDER_DONE_PATH = re.compile(r"^/order/order_result\.html$")  # 카페24 주문 완료 페이지
HOSTS = ("playshop.co.kr", "www.playshop.co.kr")


def order_done(url: str) -> str | None:
    """주문 완료 페이지면 주문번호(모르면 빈 문자열)를, 아니면 None을 돌려줍니다."""
    parts = urlparse(url)
    if parts.hostname not in HOSTS or not ORDER_DONE_PATH.match(parts.path):
        return None
    return parse_qs(parts.query).get("order_id", [""])[0]

"""Kasina(kasina.co.kr) 상품 상태·로그인 판별, 결제 진행

Kasina는 Next.js로 만든 사이트입니다. (실제 렌더링해서 확인한 구조)
- 상품 페이지: 사이즈는 라디오 칩 input.c-chip[name^=options] (value='42' 등) + <label for="42-1">42</label>,
  품절 사이즈는 input 이 disabled. 'app 전용 발매'도 같은 페이지에서 사이즈를 골라 바로 구매합니다.
  구매 버튼: button.c-button__primary('구매하기'), 장바구니: button.c-button__white('장바구니 담기')
- 로그인: /login 에서 input[name=id]#memId / input[name=password]#memPwd → 'Login' 버튼
  (이메일·카카오·애플도 있지만 봇은 아이디/비밀번호를 씁니다)
- '구매하기'는 로그인이 필요하며 안 되어 있으면 /login?returnUrl=... 으로 넘어갑니다.
- 결제: 주문/결제 화면에서 '네이버페이' 선택 → '결제하기' → 네이버페이 결제창

주문/결제 완료 화면은 계정이 없어 아직 직접 보지 못했습니다. 글자 위주로 판별하니
처음 실제로 돌릴 때 Task 로그를 확인해 주세요. (app 전용 발매도 웹 구매 흐름으로 진행합니다)
"""

import re
from urllib.parse import urlparse

HOME_URL = "https://www.kasina.co.kr/"
LOGIN_URL = "https://www.kasina.co.kr/login"
HOSTS = ("www.kasina.co.kr", "kasina.co.kr")
CHECKOUT_HINT = re.compile(r"/(order|checkout|payment|pay)", re.I)

SIZE_CHIP = "input.c-chip[type=radio]"
BUY_BUTTON = "button.c-button__primary"   # 구매하기
CART_BUTTON = "button.c-button__white"    # 장바구니 담기
BUY_TEXT = re.compile(r"구매하기")
SOLD_TEXT = re.compile(r"품절|sold\s*out|재입고", re.I)
NAVER_PAY = re.compile(r"네이버\s*페이|naver\s*pay|npay", re.I)
PAY_NOW = re.compile(r"^\s*(\d[\d,]*\s*원\s*)?결제하기\s*$")
BUTTONS = "button:visible, a:visible"
CLICKABLE = "button:visible, a:visible, label:visible, [role=radio]:visible"
LOAD_TIMEOUT_MS = 15000
SETTLE_MS = 1500
CHECK_TRIES = 12
CHECK_STEP_MS = 400

# 상품 구매 영역의 신호를 한 번에 읽습니다 (왕복을 줄여 빠르게)
STATE_JS = r"""() => {
  const chips = [...document.querySelectorAll('input.c-chip[type=radio], input[type=radio][name^=options]')];
  const buyBtn = [...document.querySelectorAll('button')]
    .find(b => /구매하기/.test(b.textContent || '') && b.offsetParent !== null);
  const buyOn = !!buyBtn && !buyBtn.disabled;
  if (chips.length) {  // 사이즈가 있는 상품 — 하나라도 살 수 있으면 구매 가능
    const avail = chips.filter(c => !c.disabled && c.getAttribute('aria-disabled') !== 'true').length;
    return {chips: chips.length, avail, buy: buyOn};
  }
  return {chips: 0, avail: buyOn ? 1 : 0, buy: buyOn};  // 사이즈 없는 상품
}"""


def classify(signals: dict) -> str:
    if not signals:
        return "unknown"
    if signals["chips"]:
        return "in_stock" if signals["avail"] > 0 else "sold_out"
    return "in_stock" if signals["buy"] else "unknown"


async def check(page) -> str:
    """사이즈 칩/구매 버튼이 뜨면 판별합니다. 모든 사이즈가 품절이면 sold_out."""
    try:
        await page.locator(f"{SIZE_CHIP}, {BUY_BUTTON}").first.wait_for(timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    for _ in range(CHECK_TRIES):
        state = classify(await page.evaluate(STATE_JS))
        if state in ("in_stock", "reserve"):
            return state
        if state == "sold_out":
            return "sold_out"
        await page.wait_for_timeout(CHECK_STEP_MS)
    return "unknown"


async def describe(page) -> str:
    items = await page.locator("button:visible").evaluate_all(
        "els => els.map(e => `button${e.disabled ? '(off)' : ''} [${(e.innerText||'').trim().replace(/\\s+/g,' ')}]`)"
        ".filter(t => !t.endsWith('[]')).slice(0, 15)"
    )
    return " | ".join(items) or "보이는 버튼 없음"


# ── 로그인 ──────────────────────────────────────────────────────

ID_FIELD = "input[name=id]:visible, #memId"
PASSWORD_FIELD = "input[name=password]:visible, #memPwd"
LOGIN_BUTTON = re.compile(r"^\s*login\s*$", re.I)
LOGOUT_TEXT = re.compile(r"로그아웃|log\s*out|sign\s*out", re.I)


async def login(page, user_id: str, password: str, log=None) -> str:
    """아이디/비밀번호 로그인. 'in', 'out', 'unknown' 중 하나."""
    await page.goto(LOGIN_URL, wait_until="domcontentloaded")
    try:
        await page.wait_for_load_state("networkidle", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    field = page.locator(ID_FIELD).first
    try:
        await field.wait_for(state="visible", timeout=5000)
    except Exception:
        return await login_state(page, default="in")  # 로그인 칸이 없음 = 이미 로그인됨
    await field.fill(user_id)
    await page.locator(PASSWORD_FIELD).first.fill(password)
    try:
        async with page.expect_navigation(wait_until="domcontentloaded", timeout=LOGIN_WAIT_MS):
            button = page.get_by_role("button", name=LOGIN_BUTTON).first
            if not await button.count():
                button = page.locator(BUTTONS).filter(has_text=LOGIN_BUTTON).last
            if await button.count():
                await button.click()
            else:
                await page.locator(PASSWORD_FIELD).first.press("Enter")
    except Exception:
        pass  # 비밀번호가 틀리면 화면이 안 바뀜
    await page.wait_for_timeout(1500)
    # 로그인 칸이 아직 있으면 실패
    if await page.locator(ID_FIELD).first.count() and await page.locator(ID_FIELD).first.is_visible():
        return "out"
    return "in"


LOGIN_WAIT_MS = 15000


async def login_state(page, default: str = "unknown") -> str:
    """보이는 글자로 'in', 'out', 'unknown'. (페이지를 옮기지 않습니다)"""
    if await page.locator(ID_FIELD).first.count() and await page.locator(ID_FIELD).first.is_visible():
        return "out"
    if await page.locator(BUTTONS).filter(has_text=LOGOUT_TEXT).count():
        return "in"
    return default


# ── 결제 ────────────────────────────────────────────────────────

async def choose_size(page, size: str):
    from checkout import Decline

    chips = page.locator(SIZE_CHIP)
    if not await chips.count():
        return  # 사이즈가 없는 상품
    if not size:
        raise Decline("사이즈를 골라야 하는 상품입니다 — Task를 수정해 사이즈를 넣어 주세요")
    info = await chips.evaluate_all(
        "els => els.map(c => ({id: c.id, value: (c.value||'').trim(), "
        "disabled: c.disabled || c.getAttribute('aria-disabled') === 'true'}))")
    match = next((c for c in info if c["value"] == size.strip()), None)
    if match is None:
        sizes = ", ".join(c["value"] for c in info if c["value"])
        raise Decline(f"사이즈 '{size}'가 없습니다 (있는 사이즈: {sizes})")
    if match["disabled"]:
        raise Decline(f"사이즈 '{size}'는 품절입니다")
    # 라디오 칩(input)과 라벨을 모두 실제로 눌러 고릅니다.
    # (checked 속성은 React 제어라 바뀌지 않을 수 있어 그 값으로 검증하지 않습니다)
    clicked = False
    for selector in (f'{SIZE_CHIP}[value="{size.strip()}"]',
                     f'label[for="{match["id"]}"]' if match["id"] else None):
        if not selector:
            continue
        target = page.locator(selector).first
        if await target.count():
            try:
                await target.click(force=True, timeout=5000)
                clicked = True
            except Exception:
                pass
    if not clicked:
        raise Decline(f"사이즈 '{size}'를 선택하지 못했습니다")
    await page.wait_for_timeout(400)


async def find_clickable(page, pattern, selector: str = CLICKABLE):
    """클릭할 버튼/링크를 '접근성 이름'으로 먼저 찾습니다.

    버튼 안에 눈에 안 보이는 글자가 섞여 있으면 filter(has_text=정규식)으로는
    안 잡히는 경우가 있어(튠에서 '로그인'·'Add to Cart'가 그랬음), 접근성 이름으로
    먼저 찾고 못 찾으면 보이는 요소의 글자로 찾습니다.
    """
    for role in ("button", "link"):
        cand = page.get_by_role(role, name=pattern).first
        if await cand.count():
            return cand
    return page.locator(selector).filter(has_text=pattern).first


async def click_text(page, pattern, what: str, timeout_ms: int = 15000, selector: str = CLICKABLE):
    from checkout import Decline

    target = await find_clickable(page, pattern, selector)
    try:
        await target.wait_for(state="visible", timeout=timeout_ms)
    except Exception:
        raise Decline(f"'{what}'을(를) 찾지 못했습니다")
    await target.click()


async def start_checkout(page, task: dict | None = None, log=None):
    """사이즈 선택 → 구매하기 → 주문/결제 화면에서 네이버페이 → 결제하기 → 네이버페이 창.

    app 전용 발매 상품도 같은 웹 구매 흐름으로 진행합니다.
    """
    from checkout import Decline, open_naverpay

    await choose_size(page, (task or {}).get("size", ""))

    buy = page.get_by_role("button", name=BUY_TEXT).first
    if not await buy.count():
        buy = page.locator(BUY_BUTTON).filter(has_text=BUY_TEXT).first
    if not await buy.count():
        buy = page.locator(BUTTONS).filter(has_text=BUY_TEXT).first
    try:
        await buy.click(timeout=8000)
    except Exception:
        raise Decline("'구매하기' 버튼을 누르지 못했습니다")
    try:
        await page.wait_for_url(CHECKOUT_HINT, wait_until="commit", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        if "/login" in page.url:
            raise Decline("Kasina 로그인이 풀렸습니다 — Account에서 다시 로그인해 주세요")
        # 모달(같은 페이지에 결제 영역이 뜨는 경우)일 수 있어 그대로 진행합니다
    try:
        await page.wait_for_load_state("networkidle", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    await page.wait_for_timeout(SETTLE_MS)
    if "/login" in page.url:
        raise Decline("Kasina 로그인이 풀렸습니다 — Account에서 다시 로그인해 주세요")

    # 결제수단 '네이버페이' 선택 (있을 때만 — 기본 선택일 수도 있음)
    naver = page.locator(CLICKABLE).filter(has_text=NAVER_PAY).first
    if await naver.count():
        try:
            await naver.click(timeout=5000)
            await page.wait_for_timeout(500)
        except Exception:
            pass

    button = await find_clickable(page, PAY_NOW, BUTTONS)
    try:
        await button.wait_for(state="visible", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        raise Decline("결제 화면에서 '결제하기' 버튼을 찾지 못했습니다")
    return await open_naverpay(page, button.click)


# 주문 완료 화면 주소는 아직 직접 못 봐서 추정입니다 (주문·완료 경로면 성공으로 봄)
ORDER_DONE_PATH = re.compile(r"^/(order[-_/].*(complete|done|success|finish)|mypage/order|order/complete)", re.I)


def order_done(url: str) -> str | None:
    """주문 완료 화면이면 주문번호(모르면 빈 문자열), 아니면 None."""
    parts = urlparse(url)
    if parts.hostname not in HOSTS or not ORDER_DONE_PATH.match(parts.path or ""):
        return None
    tail = [p for p in (parts.path or "").split("/") if p]
    return tail[-1] if tail and tail[-1].isdigit() else ""

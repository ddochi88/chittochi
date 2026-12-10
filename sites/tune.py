"""Tune(tune.kr) 상품 상태·로그인 판별, 결제 진행

Tune은 Shopify(Hydrogen)로 만든 사이트입니다. (직접 확인한 구조)
- 상품 페이지: 사이즈 선택 `select#sizeSelector` (값 gid://shopify/ProductVariant/…, 글자 '36' 등),
  'Add to Cart' 버튼 → 장바구니 창의 'Checkout Now 369,000원' 버튼 → /checkout
- 로그인: 상단 'Account' 버튼 → 로그인 창(카카오·구글·이메일) → '이메일로 계속하기'
  → input[name=email] / input[name=password] → '로그인'
- 결제: /checkout 에서 '일반결제' → '네이버페이' → '결제하기' → 네이버페이 결제창

로그인된 화면·/checkout·결제 완료 화면은 계정이 없어 아직 직접 보지 못했습니다.
글자 위주로 판별하니, 처음 실제로 돌릴 때 Task 로그를 확인해 주세요.
"""

import re
from urllib.parse import urlparse

HOME_URL = "https://tune.kr/"
ACCOUNT_URL = "https://tune.kr/account"
CHECKOUT_PATH = "/checkout"
HOSTS = ("tune.kr", "www.tune.kr")
SIZE_SELECT = "#sizeSelector"
ADD_TO_CART = re.compile(r"^\s*add\s*to\s*cart\s*$", re.I)
CHECKOUT_NOW = re.compile(r"checkout\s*now", re.I)
CART_BUTTON = re.compile(r"^\s*cart\s*$", re.I)      # 헤더의 장바구니 버튼
TRASH_BUTTON = re.compile(r"trash", re.I)            # 드로어의 삭제(휴지통) 버튼 (아이콘 이름 trash_100)
CLOSE_BUTTON = re.compile(r"close", re.I)            # 드로어 닫기(X) 버튼 (아이콘 이름 close_700)
SOLD_TEXT = re.compile(r"품절|sold\s*out", re.I)
BUY_TEXT = re.compile(r"^\s*(add\s*to\s*cart|(바로\s*)?구매(하기)?|buy(\s*now)?)\s*$", re.I)
RESERVE_TEXT = re.compile(r"예약\s*(주문|구매)?|사전\s*(주문|구매)|pre-?order", re.I)
EMAIL_LOGIN = re.compile(r"이메일로\s*계속하기")
LOGIN_SUBMIT = re.compile(r"^\s*로그인\s*$")
LOGIN_ERROR = re.compile(r"일치하지\s*않|비밀번호를?\s*확인|로그인.*실패|존재하지\s*않|등록되지\s*않")
LOGOUT_TEXT = re.compile(r"^\s*(로그아웃|log\s*out|sign\s*out)\s*$", re.I)
GENERAL_PAY = re.compile(r"일반\s*결제")
NAVER_PAY = re.compile(r"네이버\s*페이|naver\s*pay", re.I)
PAY_NOW = re.compile(r"^\s*(\d[\d,]*\s*원\s*)?결제하기(\s*\d[\d,]*\s*원)?\s*$")  # '결제하기', '…원 결제하기', '결제하기 …원'
BUTTONS = "button:visible, a:visible"
CLICKABLE = "button:visible, a:visible, label:visible, [role=radio]:visible, [role=tab]:visible"
LOAD_TIMEOUT_MS = 15000
SETTLE_MS = 2000  # 스크립트가 화면을 그리는 시간 (로그인 등 1회성에만 사용)
CHECK_TRIES = 24
CHECK_STEP_MS = 200  # 감시 판별 간격 — 짧을수록 재고 뜨는 즉시 잡음


def classify(sold: bool, buy: bool, reserve: bool) -> str:
    """'in_stock', 'reserve', 'sold_out', 'unknown' 중 하나. 신호가 엇갈리면 unknown."""
    available = buy or reserve
    if sold and not available:
        return "sold_out"
    if available and not sold:
        return "reserve" if reserve else "in_stock"
    return "unknown"


async def settle(page):
    try:
        await page.wait_for_load_state("networkidle", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    await page.wait_for_timeout(SETTLE_MS)


async def enabled_count(page, text) -> int:
    """글자(접근성 이름)가 맞고 눌리는(비활성 아닌) 버튼/링크 수.

    버튼에 눈에 안 보이는 글자가 섞여 있으면 filter(has_text=앵커정규식)으론 0이 나와
    'Add to Cart'가 있어도 못 세던 문제가 있어, 접근성 이름(get_by_role)으로 셉니다.
    """
    total = 0
    for role in ("button", "link"):
        total += await page.get_by_role(role, name=text).evaluate_all(
            "els => els.filter(e => !e.disabled && e.getAttribute('aria-disabled') !== 'true').length"
        )
    return total


async def sold_shown(page) -> bool:
    for role in ("button", "link"):
        if await page.get_by_role(role, name=SOLD_TEXT).count():
            return True
    return False


async def check(page) -> str:
    # settle(networkidle+2s)을 빼고, 상품 버튼이 뜨는 즉시 판별합니다. (SSR이라 버튼이 금방 있음)
    for _ in range(CHECK_TRIES):
        sold = await sold_shown(page)
        buy = await enabled_count(page, BUY_TEXT) > 0
        reserve = await enabled_count(page, RESERVE_TEXT) > 0
        state = classify(sold, buy, reserve)
        if state != "unknown":
            return state
        await page.wait_for_timeout(CHECK_STEP_MS)
    return "unknown"


async def describe(page) -> str:
    """판별에 실패했을 때 보이는 버튼 글자를 알려줍니다."""
    items = await page.locator("button:visible").evaluate_all(
        "els => els.map(e => `button${e.disabled ? '(disabled)' : ''} [${e.innerText.trim().replace(/\\s+/g, ' ')}]`)"
        ".filter(t => !t.endsWith('[]')).slice(0, 15)"
    )
    return " | ".join(items) or "보이는 버튼 없음"


# ── 로그인 ──────────────────────────────────────────────────────

async def open_login(page) -> bool:
    """로그인 창의 이메일 입력칸까지 엽니다. 이미 로그인되어 있으면 False."""
    email = page.locator("input[name=email]:visible").first
    if not await email.count():
        await page.get_by_role("button", name="Account").first.click()
        await page.wait_for_timeout(1500)
        choice = page.locator(BUTTONS).filter(has_text=EMAIL_LOGIN).first
        if not await choice.count():
            return False  # 로그인 창 대신 계정 화면으로 갔음 = 로그인되어 있음
        await choice.click()
    await email.wait_for(state="visible", timeout=LOAD_TIMEOUT_MS)
    return True


async def login_error_text(page) -> str:
    """로그인 실패 메시지가 화면에 있으면 그 글자를, 없으면 빈 문자열."""
    try:
        el = page.get_by_text(LOGIN_ERROR).first
        if await el.count():
            return (await el.inner_text()).strip().replace("\n", " ")[:140]
    except Exception:
        pass
    return ""


async def login(page, user_id: str, password: str, log=None) -> str:
    """이메일 로그인. 'in', 'out', 'unknown' 중 하나. 실패 원인이 분명하면 Decline."""
    from checkout import Decline

    def note(msg: str) -> None:
        if log:
            log(f"Tune 로그인: {msg}")

    await page.goto(HOME_URL, wait_until="domcontentloaded")
    await settle(page)
    try:
        if not await open_login(page):
            note("로그인 창 대신 계정 화면이 떠서 이미 로그인된 것으로 보입니다")
            return await verify(page)
    except Exception as error:
        note(f"로그인 창을 여는 중 문제({type(error).__name__}) — 계정 화면으로 상태를 확인합니다")
        return await verify(page)
    note("로그인 창을 열고 이메일/비밀번호를 입력합니다")
    await page.locator("input[name=email]:visible").first.fill(user_id)
    await page.locator("input[name=password]:visible").first.fill(password)
    await page.wait_for_timeout(400)  # React가 입력값을 반영할 시간
    # '로그인' 버튼은 눈에 안 보이는 글자가 섞여 있어 filter(has_text=정규식)으로는 안 잡힙니다.
    # 접근성 이름('로그인')으로 누르고, 그래도 안 되면 비밀번호칸에서 Enter로 제출합니다.
    try:
        await page.get_by_role("button", name=LOGIN_SUBMIT).first.click(timeout=8000)
        note("'로그인' 버튼을 눌렀습니다")
    except Exception:
        await page.locator("input[name=password]:visible").first.press("Enter")
        note("'로그인' 버튼을 못 찾아 Enter로 제출했습니다")
    await page.wait_for_timeout(2500)
    # 사이트가 실패 메시지를 보여주면 그대로 알려 주고 멈춥니다.
    err = await login_error_text(page)
    if err:
        note(f"사이트 메시지 → {err}")
        raise Decline(
            f"튠 로그인 거부: {err} — Account에서 이메일/비밀번호를 확인하거나, "
            "카카오·구글로 가입한 계정이면 창에서 직접 로그인해 주세요")
    state = await verify(page)
    note(f"로그인 상태 확인 = {state} (현재 주소 {page.url})")
    return state


# 로그인 여부의 확실한 신호: tune은 로그인하면 localStorage의 'customer' 스토어에
# 토큰(state.token.accessToken)이 채워집니다. 로그아웃이면 빈 문자열이거나 없음.
# (이 사이트는 '로그아웃'·'이메일로 계속하기' 버튼이 로그인 상태와 상관없이 늘 떠 있어
#  버튼 글자로는 로그인 여부를 알 수 없습니다.)
CUSTOMER_TOKEN_JS = """() => {
  try {
    const c = JSON.parse(localStorage.getItem('customer') || 'null');
    const t = c && c.state && c.state.token && c.state.token.accessToken;
    return (typeof t === 'string' && t.length > 0) ? 'yes' : 'no';
  } catch (e) { return 'no'; }
}"""


async def has_customer_token(page) -> bool:
    try:
        return (await page.evaluate(CUSTOMER_TOKEN_JS)) == "yes"
    except Exception:
        return False


async def verify(page) -> str:
    """로그인 여부를 확인합니다. /account를 열면 customer 스토어가 채워져 토큰을 읽을 수 있습니다."""
    try:
        await page.goto(ACCOUNT_URL, wait_until="domcontentloaded")
        await settle(page)
    except Exception:
        return "unknown"
    return "in" if await has_customer_token(page) else "out"


async def login_state(page, default: str = "unknown") -> str:
    """페이지를 옮기지 않고 로그인 여부를 봅니다. 토큰이 있으면 확실히 'in'."""
    if await has_customer_token(page):
        return "in"
    return default


# ── 결제 ────────────────────────────────────────────────────────

async def choose_size(page, size: str):
    from checkout import Decline

    select = page.locator(SIZE_SELECT)
    if not await select.count():
        return  # 사이즈가 없는 상품
    if not size:
        raise Decline("사이즈를 골라야 하는 상품입니다 — Task를 수정해 사이즈를 넣어 주세요")
    options = await select.locator("option").evaluate_all(
        "els => els.map(o => ({value: o.value, text: o.textContent.trim(), disabled: o.disabled}))")
    match = next((o for o in options if o["text"] == size.strip()), None)
    if match is None:
        sizes = ", ".join(o["text"] for o in options if o["value"] != "-1")
        raise Decline(f"사이즈 '{size}'가 없습니다 (있는 사이즈: {sizes})")
    if match["disabled"]:
        raise Decline(f"사이즈 '{size}'는 품절입니다")
    await select.select_option(match["value"])
    await page.wait_for_timeout(150)  # variant 반영 (최소화)


async def find_clickable(page, pattern, selector: str = CLICKABLE):
    """클릭할 버튼/링크를 찾습니다.

    1순위는 '접근성 이름'입니다. 버튼 안에 눈에 안 보이는 글자가 섞여 있어도
    접근성 이름은 깨끗해서, filter(has_text=정규식)보다 안정적으로 잡힙니다.
    (예: '로그인'·'Add to Cart' 버튼이 has_text로는 안 잡히던 문제)
    버튼/링크로 못 찾으면 보이는 요소의 글자(라디오·탭 포함)로 찾습니다.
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


async def checkout_settle(page):
    """결제 페이지 뼈대만 확인하고 바로 넘어갑니다. 결제수단은 iframe 폴링으로 뜨는 즉시 누르므로 안 기다립니다."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass


async def click_optional(page, pattern, what: str, log, timeout_ms: int = 6000) -> bool:
    """있으면 누르고 없으면 건너뜁니다. (결제수단이 기본 선택돼 있을 수도 있어 필수로 보지 않음)"""
    target = await find_clickable(page, pattern, BUTTONS)
    try:
        await target.wait_for(state="visible", timeout=timeout_ms)
    except Exception:
        if log:
            log(f"Tune 결제: '{what}' 버튼이 없어 건너뜁니다 (이미 선택돼 있을 수 있음)")
        return False
    await target.click()
    if log:
        log(f"Tune 결제: '{what}' 눌렀습니다")
    return True


async def click_by_text(page, text: str, what: str, log, required: bool = False,
                        exact: bool = True, tries: int = 120, step_ms: int = 120) -> bool:
    """결제수단(일반결제·네이버페이)은 button이 아니라 결제 위젯 iframe 안의 div/label일 수 있습니다.
    메인+모든 iframe을 짧은 간격으로 폴링해, 글자가 '뜨는 즉시' 눌러 고릅니다.
    (페이지 전체 로드를 기다리지 않아 빠릅니다.) required면 끝까지 못 찾을 때 멈춥니다."""
    from checkout import Decline

    for _ in range(tries):
        for frame in page.frames:
            try:
                cand = frame.get_by_text(text, exact=exact).first
                if await cand.count() and await cand.is_visible():
                    try:
                        await cand.click(timeout=4000)
                    except Exception:
                        await cand.click(timeout=3000, force=True)
                    if log:
                        log(f"Tune 결제: '{what}' 선택")
                    return True
            except Exception:
                continue
        await page.wait_for_timeout(step_ms)
    if log:
        log(f"Tune 결제: '{what}'을(를) 못 찾음" + (" — 멈춥니다" if required else " — 건너뜁니다 (이미 선택돼 있을 수 있음)"))
        if required:
            log(f"Tune 결제: 프레임 요소 → {await frames_dump(page)}")
    if required:
        raise Decline(f"결제 화면에서 '{what}'을(를) 찾지 못했습니다 — 위 로그를 알려주시면 맞추겠습니다")
    return False


async def agree_required(page, log) -> int:
    """[필수] 결제 약관·개인정보 동의 체크박스를 (메인+iframe 모두에서) 체크합니다."""
    checked = 0
    for frame in page.frames:
        try:
            boxes = frame.locator("input[type=checkbox]")
            for i in range(await boxes.count()):
                cb = boxes.nth(i)
                try:
                    if await cb.is_checked():
                        continue
                except Exception:
                    pass
                try:
                    await cb.check(timeout=1000)
                    checked += 1
                    continue
                except Exception:
                    pass
                try:  # 숨겨진(스타일링된) 체크박스면 강제로 눌러 봅니다
                    await cb.click(timeout=800, force=True)
                    checked += 1
                except Exception:
                    pass
        except Exception:
            continue
    if checked == 0:  # 체크박스를 못 건드렸으면 '[필수]/필수 동의' 글자를 눌러 토글 시도
        for frame in page.frames:
            try:
                t = frame.get_by_text(re.compile(r"\[필수\]|필수.*동의")).first
                if await t.count():
                    await t.click(timeout=2000)
                    checked += 1
                    break
            except Exception:
                continue
    if log:
        log(f"Tune 결제: 필수 동의 체크 {checked}개 처리")
    return checked


async def frames_dump(page) -> str:
    """메인+모든 iframe의 주소와 눌릴 만한 글자를 모아 보여 줍니다. (어느 프레임에 네이버페이가 있는지 확인용)"""
    parts = []
    for i, frame in enumerate(page.frames):
        try:
            texts = await frame.evaluate(r"""() => [...document.querySelectorAll('button,a,label,[role],input,span,div')]
              .filter(e => { const r=e.getBoundingClientRect(); return r.width>0 && r.height>0; })
              .map(e => (e.tagName.toLowerCase()==='input'
                   ? ('checkbox'+(e.checked?'(on)':'(off)'))
                   : (e.innerText||e.getAttribute('aria-label')||'').trim().replace(/\s+/g,' ')))
              .filter(t => t && t.length <= 20)
              .filter((t,idx,a) => a.indexOf(t)===idx).slice(0, 18).join(' | ')""")
        except Exception as error:
            texts = f"(접근불가 {type(error).__name__})"
        parts.append(f"[frame{i} {(frame.url or '')[:45]}] {texts}")
    return " ‖ ".join(parts)[:900]


async def close_drawer(page):
    """열려 있는 장바구니 드로어를 닫습니다. (Add to Cart 버튼을 가리면 클릭이 막히므로)"""
    x = page.get_by_role("button", name=CLOSE_BUTTON).first
    if await x.count() and await x.is_visible():
        try:
            await x.click(timeout=3000)
        except Exception:
            pass
    else:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
    await page.wait_for_timeout(200)


async def open_cart(page):
    """장바구니 드로어를 엽니다. 이미 열려 있으면(휴지통 버튼 보임) 그대로 둡니다. (Cart 버튼은 토글이라 열린 걸 닫지 않게)"""
    if await page.get_by_role("button", name=TRASH_BUTTON).first.count():
        return
    cart = page.get_by_role("button", name=CART_BUTTON).first
    if await cart.count():
        try:
            await cart.click(timeout=5000)
            await page.wait_for_timeout(300)
        except Exception:
            pass


async def clear_cart(page, note):
    """장바구니를 비웁니다 — 반복 실행으로 쌓인 항목을 모두 삭제해 우리 상품 1개만 사도록."""
    await open_cart(page)
    removed = 0
    for _ in range(15):
        trash = page.get_by_role("button", name=TRASH_BUTTON).first
        if not await trash.count() or not await trash.is_visible():
            break
        try:
            await trash.click(timeout=3000)
            removed += 1
            await page.wait_for_timeout(150)
        except Exception:
            break
    note(f"장바구니 비움 — 기존 {removed}개 삭제")
    await close_drawer(page)


async def prepare(page, log=None) -> bool:
    """감시 시작 전에 미리 장바구니를 비워 둡니다. (발견 후 결제 경로에서 비우는 시간을 없앰)"""
    def note(msg: str) -> None:
        if log:
            log(f"Tune 준비: {msg}")

    try:
        await clear_cart(page, note)
        return True
    except Exception as error:
        note(f"장바구니 비우기 건너뜀 ({type(error).__name__})")
        return False


async def add_to_cart(page, note):
    """사이즈를 고른 뒤 Add to Cart 를 누릅니다. (드로어가 열려 버튼을 가리면 먼저 닫습니다)"""
    from checkout import Decline

    await close_drawer(page)  # 혹시 열려 있는 드로어를 닫아 버튼을 가리지 않게
    # Add to Cart 는 접근성 이름이 깨끗한 버튼이라 get_by_role로 직접 기다립니다.
    # (find_clickable은 버튼이 아직 안 뜬 순간 버그 있는 filter 폴백으로 떨어질 수 있음)
    add = page.get_by_role("button", name=ADD_TO_CART).first
    try:
        await add.wait_for(state="visible", timeout=12000)
    except Exception:
        pass
    try:
        await add.scroll_into_view_if_needed(timeout=5000)
    except Exception:
        pass
    try:
        await add.click(timeout=12000)
    except Exception:
        # 가려져 있으면 강제로 눌러 봅니다
        try:
            await add.click(timeout=5000, force=True)
        except Exception:
            raise Decline("'Add to Cart' 버튼을 누르지 못했습니다 (장바구니 드로어가 가리고 있을 수 있음)")
    note("장바구니에 담았습니다 → 'Checkout Now' 대기")


async def handle_npay_modal(page, log, tries: int = 120, step_ms: int = 120) -> bool:
    """'결제하기' 뒤 tune 페이지 위에 뜨는 Npay 모달을 처리합니다.
    기본값은 '머니/포인트 결제'라서, 사장님 방식대로 '카드 결제'를 고른 뒤 '다음'을 누릅니다.
    (모달이 iframe일 수 있어 모든 프레임을 폴링합니다.) 모달이 없으면 조용히 건너뜁니다."""
    def note(msg: str) -> None:
        if log:
            log(f"Tune 결제: {msg}")

    picked = await click_by_text(page, "카드 결제", "카드 결제(Npay)", log,
                                 required=False, exact=True, tries=tries, step_ms=step_ms)
    if not picked:
        note("Npay 모달(카드 결제)이 안 보여 건너뜁니다 — 네이버페이 화면을 바로 확인합니다")
        return False
    await click_by_text(page, "다음", "다음(Npay)", log, required=True, exact=True,
                        tries=tries, step_ms=step_ms)
    note("Npay 모달에서 '카드 결제 → 다음' 진행")
    return True


async def naver_target(page, note):
    """네이버페이(비밀번호 키패드) 화면을 찾습니다. 새 네이버 창이 뜨면 그 창을,
    tune 페이지 안 네이버 iframe이면 그 페이지를 돌려줍니다. (place_order가 이어서 키패드를 봅니다)"""
    from checkout import is_naver, keypad_page

    context = page.context
    for _ in range(100):  # 약 10초
        for cand in reversed(context.pages):
            if is_naver(cand.url):
                note(f"네이버페이 창이 열렸습니다 ({cand.url[:45]})")
                return cand
        kp = keypad_page(context)
        if kp:
            note("네이버페이 비밀번호 키패드가 떴습니다")
            return kp
        await page.wait_for_timeout(100)
    note(f"네이버페이 화면을 바로 확인하지 못했습니다 — 프레임 → {await frames_dump(page)}")
    return page  # 그래도 현재 페이지를 넘겨 place_order가 이어서 키패드를 찾게 합니다


async def start_checkout(page, task: dict | None = None, log=None):
    """사이즈 → (장바구니 비우기) → Add to Cart → Checkout Now → /checkout → 네이버페이 → [필수]동의 → 결제하기 → Npay(카드결제·다음) → 키패드"""
    from checkout import Decline

    def note(msg: str) -> None:
        if log:
            log(f"Tune 결제: {msg}")

    size = (task or {}).get("size", "")
    # 장바구니 비우기는 감시 전 prepare()에서 미리 해 둡니다(여기선 생략해 발견 후 경로를 빠르게).
    await choose_size(page, size)
    note(f"사이즈 선택 완료{f' ({size})' if size else ''} → 장바구니 담기")
    # Add to Cart → 장바구니 드로어가 뜹니다. 고정 대기 없이 Checkout Now 가 뜰 때까지만 기다립니다.
    await add_to_cart(page, note)
    before_url = page.url
    await click_text(page, CHECKOUT_NOW, "Checkout Now", selector=BUTTONS)
    note("'Checkout Now' 눌렀습니다 → 결제 화면으로 이동 대기")
    # 결제 화면 주소는 사이트마다 달라서(/checkout 이 아닐 수 있음) URL이 '바뀌는지'로 봅니다.
    try:
        await page.wait_for_url(lambda u: u != before_url, timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    await checkout_settle(page)
    note(f"이동한 주소: {page.url}")
    if page.url == before_url:  # 그대로면 로그인이 풀렸거나 넘어가지 못한 것
        if await page.locator(BUTTONS).filter(has_text=EMAIL_LOGIN).count():
            raise Decline("Tune 로그인이 풀렸습니다 — 다시 로그인해 주세요")
        note(f"결제 화면으로 넘어가지 못했습니다 — 현재 버튼 → {await describe(page)}")
        raise Decline("'Checkout Now' 뒤 결제 화면으로 넘어가지 못했습니다 — 위 버튼 목록을 알려주시면 맞추겠습니다")
    # 결제수단: '일반결제'(라디오)를 고르고, 그 아래 결제수단 박스에서 '네이버페이'를 고릅니다.
    # (이 요소들은 button이 아니라 div/label이라 글자로 눌러 선택합니다. 고정 대기 없이 폴링이 뜨는 즉시 누름)
    await click_by_text(page, "일반결제", "일반결제", log, required=False)
    await click_by_text(page, "네이버페이", "네이버페이", log, required=True)
    # [필수] 결제 서비스 이용 약관·개인정보 처리 동의 체크
    await agree_required(page, log)
    note("'결제하기' 버튼 대기")
    button = await find_clickable(page, PAY_NOW, BUTTONS)
    try:
        await button.wait_for(state="visible", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        note(f"결제 화면 프레임 요소 → {await frames_dump(page)}")
        raise Decline("결제 화면에서 '결제하기' 버튼을 찾지 못했습니다 — 위 로그를 알려주세요")
    note("'결제하기'를 눌러 Npay 결제를 시작합니다")
    try:
        await button.click(timeout=LOAD_TIMEOUT_MS)
    except Exception:
        await button.click(timeout=5000, force=True)
    # 결제하기 뒤 뜨는 Npay 모달: '카드 결제' 선택 → '다음' (log 그대로 전달 — 접두사 중복 방지)
    await handle_npay_modal(page, log)
    # 네이버페이(비밀번호 키패드) 화면을 찾아 넘깁니다. (새 창이든, tune 페이지 안 iframe이든)
    return await naver_target(page, note)


ORDER_DONE_PATH = re.compile(r"^/(checkout/(complete|success|done|thank)|orders?/|account/orders?/)", re.I)


def order_done(url: str) -> str | None:
    """주문 완료 페이지면 주문번호(모르면 빈 문자열), 아니면 None. (완료 주소는 추정입니다)"""
    parts = urlparse(url)
    if parts.hostname not in HOSTS or not ORDER_DONE_PATH.match(parts.path):
        return None
    tail = [p for p in parts.path.split("/") if p]
    return tail[-1] if len(tail) >= 2 and tail[-1] not in ("complete", "success", "done", "thank") else ""

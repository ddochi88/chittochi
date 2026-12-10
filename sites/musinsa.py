"""무신사(musinsa.com) 상품 상태·로그인 판별, 무신사페이 결제 진행

무신사는 2025-10-01부터 네이버페이를 받지 않아 무신사페이로 결제합니다.
2026-12 실제 화면(로그인한 계정, 결제 직전까지)으로 확인한 구조:
- 상품 페이지 /products/<goodsNo>: 옵션 드롭다운 input[data-mds=DropdownTriggerInput]
  (data-button-name='0사이즈', 2단 옵션이면 '0색상'·'1사이즈'처럼 번호가 붙음).
  누르면 [data-mds=StaticDropdownMenuItem] 목록이 뜨고, 첫 줄이 옵션 이름, 품절이면 'M (품절)'.
  고르면 SelectedOption__Title 에 이름이 나옴. 구매 버튼 button[data-button-name=구매하기].
  __NEXT_DATA__ 의 props.pageProps.meta.data.goodsSaleType 은 판매 중일 때 'SALE'.
- 로그인: /auth/login → member.one.musinsa.com/login. '통합계정 또는 이메일' / '비밀번호' 칸, 자동로그인 체크,
  submit '로그인'. 로그인되면 app_atk 쿠키가 생기고 머리글에 '로그아웃'.
- 구매하기 → /order/order-form (같은 탭). 결제수단 버튼 button#method-MPAY(role=radio, aria-checked),
  맨 아래 '… 원 결제하기' 버튼.
- 결제하기 → 'msspayPayWindow' 이름의 팝업(375x667)이 pay.musinsapayments.com/mps/payment/mpay/… 를 열고
  거기서 무신사페이 6자리 비밀번호 키패드. 이 팝업을 화면에 띄워 사용자가 직접 입력합니다.

주문 완료 화면은 실제로 결제하지 않아 아직 보지 못했습니다. 주소(/order/…complete 등)와 '주문 완료' 글자로 판별합니다.
"""

import re
from urllib.parse import parse_qs, urlparse

import ai

HOME_URL = "https://www.musinsa.com/"
LOGIN_URL = "https://www.musinsa.com/auth/login?referer=https%3A%2F%2Fwww.musinsa.com%2F"
HOSTS = ("www.musinsa.com", "musinsa.com")
PAY_HOST = "musinsapayments.com"
PAY_NAME = "무신사페이"
CHECK_TAKES_TASK = True  # check(page, task): 고른 사이즈의 재고까지 봅니다

DROPDOWN = 'input[data-mds="DropdownTriggerInput"]'
OPTION_ITEM = '[data-mds="StaticDropdownMenuItem"]'
BUY_BUTTON = 'button[data-button-name="구매하기"]'
MPAY_METHOD = "#method-MPAY"
PAY_NOW = re.compile(r"결제하기\s*$")
SOLD_TEXT = re.compile(r"품절|sold\s*out|재입고\s*알림", re.I)
LOAD_TIMEOUT_MS = 15000
CHECK_TRIES = 20
CHECK_STEP_MS = 150
POPUP_TIMEOUT_MS = 20000
PAY_ORIGIN = "https://pay.musinsapayments.com"
# 결제 서버에 미리 연결(DNS·TLS)해 둡니다. 같은 크롬의 연결을 결제 팝업이 그대로 이어 씁니다.
PRECONNECT_JS = r"""(origin) => {
  if (document.querySelector('link[data-chittochi-preconnect]')) return;
  for (const rel of ['dns-prefetch', 'preconnect']) {
    const link = document.createElement('link');
    link.rel = rel; link.href = origin; link.crossOrigin = 'anonymous';
    link.setAttribute('data-chittochi-preconnect', '1');
    (document.head || document.documentElement).appendChild(link);
  }
}"""

# 상품 구매 영역의 신호를 한 번에 읽습니다
STATE_JS = r"""() => {
  let saleType = null;
  try {
    const d = JSON.parse(document.getElementById('__NEXT_DATA__').textContent).props.pageProps.meta.data;
    saleType = d.goodsSaleType || null;
  } catch (e) {}
  const buy = [...document.querySelectorAll('button[data-button-name="구매하기"]')].find(b => b.offsetParent);
  const dropdowns = [...document.querySelectorAll('input[data-mds="DropdownTriggerInput"]')]
    .filter(i => /^\d/.test(i.getAttribute('data-button-name') || '')).length;
  const area = (buy && buy.closest('div[class]') && buy.closest('div[class]').parentElement) || document.body;
  return {saleType, buy: !!buy, buyOn: !!buy && !buy.disabled, buyText: buy ? buy.innerText.trim() : '',
          dropdowns, soldText: /품절|재입고 알림/.test((area.innerText || '').slice(0, 3000))};
}"""

OPTIONS_JS = r"""() => [...document.querySelectorAll('[data-mds="StaticDropdownMenuItem"]')]
  .filter(e => e.offsetParent)
  .map(e => {
    const first = (e.innerText || '').trim().split('\n')[0].trim();
    const sold = /품절|재입고\s*알림/.test(e.innerText || '');
    return {name: first.replace(/\s*\(품절\)\s*$/, '').trim(), sold};
  })"""
# 옵션 드롭다운 칸(단계)에 번호표를 붙입니다. 옵션을 고르면 그 칸의 input 이 사라지고 고른 글자만 남기 때문에
# (예: 색상 '그레이'를 고르면 '0컬러' input 이 없어짐) input 순서가 아니라 칸 자체를 기준으로 찾습니다.
LEVELS_JS = r"""() => {
  const boxes = [...document.querySelectorAll('[data-mds="DropdownTriggerBox"]')];
  let n = 0;
  for (const b of boxes) {
    const input = b.querySelector('input');
    const isOption = b.hasAttribute('data-chittochi-level') ||
      (input ? input.getAttribute('data-button-id') === 'option_type' : true);
    if (!isOption) continue;
    if (!b.hasAttribute('data-chittochi-level')) b.setAttribute('data-chittochi-level', String(n));
    n++;
  }
  return n;
}"""
LEVEL = '[data-chittochi-level="{}"]'


def option_names(size: str) -> list[str]:
    """Task의 사이즈 칸 → 고를 옵션 이름들. 2단 옵션은 '색상/사이즈' (예: '그레이/XL')."""
    return [part.strip() for part in (size or "").split("/") if part.strip()]


def classify(signals: dict, options: list[dict] | None, wanted: str = "") -> str:
    """signals: STATE_JS 결과 / options: 마지막 옵션 단계의 목록 (없으면 None) / wanted: 고를 옵션 이름"""
    if not signals:
        return "unknown"
    if signals.get("saleType") not in (None, "SALE") and not signals.get("buyOn"):
        return "sold_out"
    if not signals.get("buy"):
        return "sold_out" if signals.get("soldText") else "unknown"
    if options:
        if wanted:
            match = next((o for o in options if o["name"] == wanted), None)
            if match is None:
                return "unknown"
            return "sold_out" if match["sold"] else "in_stock"
        return "in_stock" if any(not o["sold"] for o in options) else "sold_out"
    if SOLD_TEXT.search(signals.get("buyText", "")):
        return "sold_out"
    return "in_stock" if signals.get("buyOn") else "sold_out"


async def option_levels(page) -> int:
    return await page.evaluate(LEVELS_JS)


async def read_options(page, level: int = 0, close: bool = False) -> list[dict]:
    """level번째 옵션 칸을 열어 목록을 읽습니다. close=True면 읽고 다시 닫습니다."""
    box = page.locator(LEVEL.format(level)).first
    await box.scroll_into_view_if_needed(timeout=3000)
    await box.click(timeout=3000)
    options = []
    for _ in range(15):
        options = await page.evaluate(OPTIONS_JS)
        if options:
            break
        await page.wait_for_timeout(100)
    if close:
        try:
            await box.click(timeout=2000)
        except Exception:
            pass
    return options


async def box_text(page, level: int) -> str:
    """옵션 칸에 지금 보이는 글자 (이미 골라져 있으면 그 이름)."""
    try:
        return (await page.locator(LEVEL.format(level)).first.inner_text(timeout=1000)).strip()
    except Exception:
        return ""


def missing(name: str, options: list[dict]) -> str:
    have = ", ".join(o["name"] + ("(품절)" if o["sold"] else "") for o in options)
    return f"옵션 '{name}'이(가) 없습니다 (있는 옵션: {have}) — Task의 사이즈 칸을 사이트 글자 그대로 고쳐 주세요"


async def pick(page, level: int, name: str, note=None) -> str:
    """level번째 칸에서 name을 고릅니다. 'ok' / 'sold' . 없으면 Decline."""
    from checkout import Decline

    if await box_text(page, level) == name:  # 이미 골라져 있음 (기본 선택)
        return "ok"
    options = await read_options(page, level)
    position = next((i for i, o in enumerate(options) if o["name"] == name), None)
    if options and position is None:
        raise Decline(missing(name, options))
    if position is None:
        raise Decline(f"옵션 목록을 읽지 못했습니다 ({level + 1}번째 칸)")
    if options[position]["sold"]:
        await page.locator(LEVEL.format(level)).first.click(timeout=2000)  # 목록 닫기
        return "sold"
    # 목록에서 읽은 순서대로 누릅니다 (글자로 찾으면 'L'이 'XL'에 걸리거나 배송 안내 글자와 붙어 버림)
    await page.locator(f"{OPTION_ITEM}:visible").nth(position).click(timeout=3000)
    if note:
        note(f"옵션 '{name}' 선택")
    try:  # 고른 이름이 칸에 나타나면 바로 다음으로 (예전엔 0.25초 고정 대기)
        await page.wait_for_function(
            "([sel, name]) => { const b = document.querySelector(sel); return b && b.innerText.trim() === name; }",
            arg=[LEVEL.format(level), name], timeout=1000, polling=30)
    except Exception:
        pass
    return "ok"


async def check(page, task: dict | None = None) -> str:
    """구매 버튼이 뜨면 판별합니다. 사이즈를 넣은 Task는 그 옵션(색상/사이즈)의 품절 여부까지 봅니다.
    넣은 옵션 이름이 상품에 아예 없으면 계속 기다리지 않고 Decline 합니다."""
    from checkout import Decline

    try:
        await page.locator(f"{BUY_BUTTON}, {DROPDOWN}").first.wait_for(timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    names = option_names((task or {}).get("size", ""))
    for _ in range(CHECK_TRIES):
        signals = await page.evaluate(STATE_JS)
        levels = await option_levels(page) if signals.get("buy") else 0
        options = None
        if levels:
            if names and len(names) < levels:
                raise Decline(f"옵션이 {levels}단계인 상품입니다 — 사이즈 칸에 '색상/사이즈'처럼 "
                              f"{levels}개를 '/'로 나눠 넣어 주세요 (예: 그레이/XL)")
            try:
                for level, name in enumerate(names[:levels - 1]):  # 앞 단계(색상 등)를 먼저 고름
                    if await pick(page, level, name) == "sold":
                        return "sold_out"
                wanted = names[levels - 1] if names else ""
                options = await read_options(page, levels - 1)
                position = next((i for i, o in enumerate(options) if wanted and o["name"] == wanted), None)
                if position is not None and not options[position]["sold"]:
                    # 살 수 있으면 열린 목록에서 바로 골라 둡니다 → 결제 단계에서 옵션 고르기를 건너뜀 (더 빠름)
                    await page.locator(f"{OPTION_ITEM}:visible").nth(position).click(timeout=3000)
                else:
                    await page.locator(LEVEL.format(levels - 1)).first.click(timeout=2000)  # 목록 닫기
            except Decline:
                raise
            except Exception:
                options = None
            wanted = names[levels - 1] if names else ""
            if options and wanted and not any(o["name"] == wanted for o in options):
                raise Decline(missing(wanted, options))
        else:
            wanted = names[-1] if names else ""
        state = classify(signals, options, wanted)
        if state != "unknown":
            return state
        await page.wait_for_timeout(CHECK_STEP_MS)
    return "unknown"


async def describe(page) -> str:
    signals = await page.evaluate(STATE_JS)
    parts = []
    try:
        for level in range(await option_levels(page)):
            options = await read_options(page, level, close=True)
            parts.append(", ".join(o["name"] + ("(품절)" if o["sold"] else "") for o in options[:20]) or "?")
    except Exception:
        pass
    return (f"판매상태 {signals.get('saleType')} · 구매버튼 {'켜짐' if signals.get('buyOn') else '꺼짐/없음'}"
            f" [{signals.get('buyText', '')}] · 옵션 {' / '.join(parts) or '없음'}")


# ── 로그인 ──────────────────────────────────────────────────────

ID_FIELD = 'input[placeholder*="통합계정"], input[placeholder*="이메일"]'
PASSWORD_FIELD = 'input[type="password"]'
AUTO_LOGIN = 'input[name="autologin"]'
LOGIN_ERROR = re.compile(r"일치하지\s*않|다시\s*확인|잘못\s*입력|로그인.*실패|존재하지\s*않|보안\s*문자|자동입력\s*방지")
LOGIN_WAIT_MS = 15000


async def login_state(page, default: str = "unknown") -> str:
    """app_atk(로그인 토큰) 쿠키가 있으면 'in'. 페이지를 옮기지 않습니다."""
    try:
        cookies = await page.context.cookies("https://www.musinsa.com/")
    except Exception:
        return default
    if any(c.get("name") == "app_atk" and c.get("value") for c in cookies):
        return "in"
    return "out" if default == "unknown" else default


async def login(page, user_id: str, password: str, log=None) -> str:
    """무신사 통합계정 로그인. 'in' / 'out'. 사이트가 실패 이유를 보여주면 Decline."""
    from checkout import Decline

    def note(msg: str) -> None:
        if log:
            log(f"무신사 로그인: {msg}")

    await page.goto(LOGIN_URL, wait_until="domcontentloaded")
    field = page.locator(ID_FIELD).first
    try:
        await field.wait_for(state="visible", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        state = await login_state(page)
        note(f"로그인 칸이 없습니다 (주소 {urlparse(page.url).hostname}) → 상태 {state}")
        return state
    await field.fill(user_id)
    await page.locator(PASSWORD_FIELD).first.fill(password)
    auto = page.locator(AUTO_LOGIN).first
    try:
        if await auto.count() and not await auto.is_checked():
            await auto.check(force=True, timeout=2000)  # 창을 다시 켜도 로그인이 남도록
    except Exception:
        pass
    try:
        await page.get_by_role("button", name=re.compile(r"^\s*로그인\s*$")).first.click(timeout=8000)
    except Exception:
        await page.locator(PASSWORD_FIELD).first.press("Enter")
    for _ in range(int(LOGIN_WAIT_MS / 500)):
        await page.wait_for_timeout(500)
        if await login_state(page) == "in":
            note("로그인 완료")
            return "in"
        error = page.get_by_text(LOGIN_ERROR).first
        try:
            if await error.count() and await error.is_visible():
                text = (await error.inner_text()).strip().replace("\n", " ")[:140]
                note(f"사이트 메시지 → {text}")
                raise Decline(f"무신사 로그인 거부: {text} — Account에서 아이디/비밀번호를 확인해 주세요")
        except Decline:
            raise
        except Exception:
            pass
    return await login_state(page)


# ── 결제 ────────────────────────────────────────────────────────

async def preconnect(page) -> None:
    """결제 서버 연결을 미리 열어 둡니다 (실패해도 결제 흐름에는 영향 없음)."""
    try:
        await page.evaluate(PRECONNECT_JS, PAY_ORIGIN)
    except Exception:
        pass


async def choose_options(page, size: str, note) -> None:
    """옵션 칸(1~2단)에서 옵션을 고릅니다. 사이즈 칸: 'L' 또는 '색상/사이즈' (예: 그레이/XL)."""
    from checkout import Decline

    levels = await option_levels(page)
    if not levels:
        return  # 옵션 없는 상품
    names = option_names(size)
    if not names:
        raise Decline("옵션(사이즈)을 골라야 하는 상품입니다 — Task를 수정해 사이즈를 넣어 주세요")
    if len(names) < levels:
        raise Decline(f"옵션이 {levels}단계인 상품입니다 — 사이즈 칸에 '색상/사이즈'처럼 {levels}개를 '/'로 나눠 넣어 주세요")
    for level, name in enumerate(names[:levels]):
        try:
            result = await pick(page, level, name, note)
        except Decline:
            if not ai.on("assist"):
                raise
            # 화면이 바뀌어 목록을 못 읽으면 AI가 옵션을 골라 누름 (상품 페이지에서만)
            note("옵션 칸을 읽지 못해 AI에게 맡깁니다")
            await ai.click_by_ai(page, f"{level + 1}번째 옵션 선택 드롭다운 열기", note)
            await page.wait_for_timeout(500)
            if not await ai.click_by_ai(page, f"옵션 목록에서 '{name}' 고르기 (품절 표시가 없는 것)", note):
                raise
            result = "ok"
        if result == "sold":
            raise Decline(f"옵션 '{name}'은(는) 품절입니다")
    chosen = " ".join(await page.locator('[class*="SelectedOption__Title"]').all_inner_texts())
    if names[levels - 1] not in chosen:
        raise Decline(f"옵션을 골랐지만 선택 목록에 '{names[levels - 1]}'이(가) 보이지 않습니다")


async def start_checkout(page, task: dict | None = None, log=None):
    """옵션 선택 → 구매하기 → 주문서에서 무신사페이 선택. 주문서 페이지를 돌려줍니다."""
    from checkout import Decline

    def note(msg: str) -> None:
        if log:
            log(f"무신사: {msg}")

    await preconnect(page)  # 구매하기 → 주문서 → 결제하기까지 약 1.5초: 그동안 결제 서버 연결을 끝내 둠
    await choose_options(page, (task or {}).get("size", ""), note)
    buy = page.locator(f"{BUY_BUTTON}:visible").first
    try:
        await buy.click(timeout=8000)
    except Exception:
        if not (ai.on("assist") and await ai.click_by_ai(page, "상품 '구매하기' 버튼 (장바구니 아님)", note)):
            raise Decline("'구매하기' 버튼을 누르지 못했습니다")
    try:
        await page.wait_for_url(re.compile(r"/order/order-form|member\.one\.musinsa\.com|/auth/login"),
                                wait_until="commit", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        raise Decline("구매하기를 눌렀지만 주문서로 넘어가지 않았습니다 (옵션·수량 확인 필요)")
    if "/order/order-form" not in page.url:
        raise Decline("무신사 로그인이 풀렸습니다 — Task를 다시 시작하면 다시 로그인합니다")
    note("주문서 열림")

    method = page.locator(MPAY_METHOD).first
    try:
        await method.wait_for(state="visible", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        raise Decline("주문서에서 무신사페이 결제수단을 찾지 못했습니다")
    if await method.get_attribute("aria-checked") != "true":
        await method.click(timeout=5000)
        try:  # 선택되면 바로 다음으로 (예전엔 0.3초 고정 대기)
            await page.wait_for_function(
                "(sel) => { const m = document.querySelector(sel); return m && m.getAttribute('aria-checked') === 'true'; }",
                arg=MPAY_METHOD, timeout=2000, polling=30)
        except Exception:
            pass
    if await method.get_attribute("aria-checked") != "true":
        raise Decline("무신사페이를 결제수단으로 고르지 못했습니다")
    note("무신사페이 선택됨")
    await preconnect(page)  # 주문서는 새 페이지라 한 번 더 (이미 열린 연결은 그대로 씀)
    return page


async def place_order(page):
    """주문서의 '결제하기'를 눌러 무신사페이 비밀번호 팝업을 엽니다. 그 팝업 페이지를 돌려줍니다."""
    from checkout import Decline

    alerts = []

    async def on_dialog(dialog):
        alerts.append(dialog.message)
        await dialog.accept()

    page.on("dialog", on_dialog)
    button = page.locator("button:visible").filter(has_text=PAY_NOW).last
    try:
        await button.wait_for(state="visible", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        raise Decline("주문서에서 '결제하기' 버튼을 찾지 못했습니다")
    try:
        async with page.context.expect_page(timeout=POPUP_TIMEOUT_MS) as popup_info:
            await button.click()
        popup = await popup_info.value
    except Exception:
        reason = alerts[-1] if alerts else "무신사페이 결제창이 열리지 않았습니다"
        raise Decline(f"결제하기 실패: {reason}")
    try:  # about:blank → pay.musinsapayments.com 으로 바뀌는 순간 바로 (예전엔 0.2초 간격 확인)
        await popup.wait_for_url(lambda url: PAY_HOST in (urlparse(url).hostname or ""),
                                 wait_until="commit", timeout=POPUP_TIMEOUT_MS)
    except Exception:
        pass
    try:
        await popup.wait_for_load_state("domcontentloaded", timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    return popup


ORDER_DONE_PATH = re.compile(r"^/order/(order-)?(complete|completion|result|success|finish|done)", re.I)


def order_done(url: str) -> str | None:
    """주문 완료 화면이면 주문번호(모르면 빈 문자열), 아니면 None."""
    parts = urlparse(url or "")
    if parts.hostname not in HOSTS or not ORDER_DONE_PATH.match(parts.path or ""):
        return None
    query = parse_qs(parts.query)
    for key in ("ordNo", "orderNo", "order_no", "ord_no", "oid"):
        if query.get(key):
            return query[key][0]
    tail = [p for p in parts.path.split("/") if p]
    return tail[-1] if tail and tail[-1].isdigit() else ""


# ── 재고 수량 보기 (수동) ───────────────────────────────────────
# 사용자가 New/Edit Task 창에서 '재고 보기'를 누를 때만 한 번 확인합니다. (감시에는 쓰지 않음)
# 옵션 목록 API로 옵션 번호를 얻고, '이 수량을 살 수 있나' API에 수량을 바꿔 가며 물어 남은 개수를 찾습니다.
STOCK_API = "https://goods-detail.musinsa.com/api2/goods/{}/options"
CENTERS = (1, 2, 3)  # 출고 센터 — 앞 센터에 없으면 다음 센터를 봄
STOCK_CAP = 9999  # 이보다 많으면 '9999+'로 표시 (요청을 무한히 보내지 않게)


def _http_json(url: str, body: dict | None = None, timeout: float = 10) -> dict:
    import json
    import urllib.request

    headers = {"Accept": "application/json", "Referer": "https://www.musinsa.com/", "User-Agent": "Mozilla/5.0"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json;charset=UTF-8"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def goods_number(url_or_no: str) -> str:
    text = (url_or_no or "").strip()
    if text.isdigit():
        return text
    match = re.search(r"/products/(\d+)", text)
    if not match:
        raise ValueError("무신사 상품 주소나 상품번호를 넣어 주세요")
    return match.group(1)


def count_stock(is_out, item_no: int) -> tuple[int, bool]:
    """is_out(옵션번호, 수량, 센터) → 품절이면 True. (남은 개수, 상한에 걸렸는지)"""
    for center in CENTERS:
        if is_out(item_no, 1, center):
            continue
        high = 50
        while not is_out(item_no, high, center):  # 살 수 없는 수량을 찾을 때까지 2배씩
            if high >= STOCK_CAP:
                return STOCK_CAP, True
            high = min(high * 2, STOCK_CAP)
        low = 1  # low는 살 수 있음, high는 못 삼 → 가운데를 반씩 좁힘
        while high - low > 1:
            middle = (low + high) // 2
            if is_out(item_no, middle, center):
                high = middle
            else:
                low = middle
        return low, False
    return 0, False


def stock_counts(url_or_no: str, fetch=_http_json) -> list[dict]:
    """옵션별 남은 개수: [{'name': '그레이/XL', 'count': 12, 'capped': False}, ...] (동기, 수 초 걸림)"""
    goods = goods_number(url_or_no)
    data = fetch(STOCK_API.format(goods))["data"]
    items = [i for i in data.get("optionItems", [])
             if str(i.get("goodsNo")) == goods and i.get("activated", True) and not i.get("isDeleted")]

    def is_out(item_no, quantity, center):
        answer = fetch(f"{STOCK_API.format(goods)}/check-available-stock",
                       {"fulfillmentCenterId": center, "optionItemNo": item_no, "quantity": quantity})
        return bool(answer["data"]["isOutOfStock"])

    result = []
    for item in items:
        names = [v.get("name", "") for v in item.get("optionValues", [])] or [item.get("managedCode", "")]
        count, capped = count_stock(is_out, item["no"])
        result.append({"name": "/".join(n for n in names if n), "count": count, "capped": capped})
    return result

"""CJ온스타일(cjonstyle.com) 상품 감시 · 주문서까지 진행

2026-12 실제 페이지로 확인한 구조:
- 상품 주소: item.cjonstyle.com/nfront/item/{번호} → display.cjonstyle.com/p/item/{번호} 로 넘어갑니다.
  channelCode(라이브 방송 채널 등)는 그대로 둡니다 — 방송 상품은 채널마다 값이 다를 수 있음.
- 구매 버튼 영역 .buy_wrap
  · 판매 중: a.u_btn.btn_buy_now._buy '바로구매', a.btn_cart_go._cart '장바구니'
  · 오픈 전: a.u_btn.btn_buy_open '오픈예정 12/16(수) 20:45' (영역에 dim 클래스) — 품절로 보고 계속 감시
  · JSON-LD offers.availability 는 오픈 전에도 InStock 이라 버튼을 먼저 봅니다.
- 옵션: .option_wrap .option_select > a.select_txt 를 누르면 ul.option_list 가 열리고,
  li > a[role=option] > p.option_item 에 옵션 이름이 있습니다. 단일 상품은 옵션 칸 없이
  .selected_lst li[issingle=true] (issoldout·stock 속성) 하나만 있습니다.
- 로그인: base.cjonstyle.com/p/page/account/login?returnUrl=… 에서 #id_input / #password_input → #loginSubmit
  로그인 전에는 위쪽에 a._loginBtn '로그인'이 있습니다.

로그인 화면에는 구글 reCAPTCHA가 있습니다. 봇은 이를 풀지 않으므로 Task는 항상 '내 크롬'에서 돌고(MY_CHROME_ONLY),
'내 크롬 열기'로 한 번 직접 로그인해 두면 됩니다. (카카오·네이버 로그인도 됨)

주문서(로그인 후 화면)는 아직 직접 보지 못했습니다. 그래서 지금은 KREAM처럼 봇이 주문서까지 가서
창을 띄우고, 결제수단 선택·'결제하기'·비밀번호는 직접 합니다. (MANUAL_PAY)
주문서 구조를 확인하면 결제 비밀번호 창 직전까지 자동으로 가도록 place_order를 붙일 예정입니다.
"""

import re
from urllib.parse import parse_qs, quote, urlparse

HOME_URL = "https://display.cjonstyle.com/"
LOGIN_URL = "https://base.cjonstyle.com/p/page/account/login?returnUrl={}"
HOSTS = ("item.cjonstyle.com", "display.cjonstyle.com", "www.cjonstyle.com", "cjonstyle.com")
SHOP_HOSTS = re.compile(r"(^|\.)cjonstyle\.com$")
PRODUCT_URL = "https://display.cjonstyle.com/p/item/{}"
CHECK_TAKES_TASK = True  # check(page, task) — 옵션(사이즈)까지 봅니다
PAY_NAME = "CJ온스타일 결제"
MANUAL_PAY = True  # 주문서에서 창을 띄우고 결제는 사용자가 직접 (주문서 구조 확인 전까지)
# 로그인 화면에 구글 reCAPTCHA('로봇이 아닙니다')가 붙어 있어, 봇 계정 창에서는 로그인이 막힙니다.
# 그래서 항상 '내 크롬'(한 번 직접 로그인해 두면 유지)에서 돌립니다. 보안문자는 풀지 않습니다.
MY_CHROME_ONLY = True

LOAD_TIMEOUT_MS = 15000
CHECK_TRIES = 20
CHECK_STEP_MS = 150
STEP_TIMEOUT_MS = 8000

BUY = "a._buy:visible, a.btn_buy_now:visible"
OPEN_SOON = "a.btn_buy_open:visible"
SELECT_TOGGLE = ".option_wrap .option_select a.select_txt"
OPTION_ITEMS = ".option_wrap .option_select ul.option_list li"

# 상품 페이지 신호를 한 번에 읽습니다
STATE_JS = r"""() => {
  const shown = e => !!e && e.offsetParent !== null;
  const buy = [...document.querySelectorAll('a._buy, a.btn_buy_now')].some(shown);
  const openSoon = [...document.querySelectorAll('a.btn_buy_open')].find(shown);
  const soldBtn = [...document.querySelectorAll('.buy_wrap a, .buy_wrap button')]
    .some(e => shown(e) && /품절|판매\s*종료|매진/.test(e.innerText || ''));
  const singles = [...document.querySelectorAll('.selected_lst li[issingle="true"]')];
  const single = singles.length ? {
    sold: singles.every(li => li.getAttribute('issoldout') === 'true' || li.getAttribute('stock') === '0'),
  } : null;
  const options = [...document.querySelectorAll('.option_wrap .option_select ul.option_list li')].map(li => ({
    name: ((li.querySelector('.option_item') || li).innerText || '').trim().replace(/\s+/g, ' '),
    sold: /sold|disabled|dim/i.test(li.className) || /품절|일시\s*품절/.test(li.innerText || ''),
  }));
  let availability = '';
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const data = [].concat(JSON.parse(s.textContent || '[]'));
      for (const d of data) if (d && d['@type'] === 'Product' && d.offers) availability = String(d.offers.availability || '');
    } catch (e) {}
  }
  return {buy, openSoon: openSoon ? (openSoon.innerText || '').trim() : '', soldBtn, single, options, availability};
}"""


def item_number(url: str) -> str | None:
    """상품 주소에서 상품번호 (예: …/p/item/2076142333 → '2076142333')."""
    match = re.search(r"/item/(\d+)", urlparse(url or "").path)
    return match.group(1) if match else None


def option_name(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def classify(signals: dict, wanted: str = "") -> str:
    """'in_stock' / 'sold_out' / 'unknown'. 오픈예정은 sold_out(계속 감시)."""
    if not signals:
        return "unknown"
    if signals.get("openSoon") or signals.get("soldBtn"):
        return "sold_out"
    if not signals.get("buy"):
        return "unknown"
    single = signals.get("single")
    if single is not None and single.get("sold"):
        return "sold_out"
    options = signals.get("options") or []
    if options:
        wanted = option_name(wanted)
        if wanted:
            match = [o for o in options if wanted in option_name(o["name"])]
            if not match:
                return "unknown"  # 옵션 목록을 아직 못 읽었거나 이름이 다름 — start_checkout에서 다시 확인
            return "in_stock" if any(not o["sold"] for o in match) else "sold_out"
        return "in_stock" if any(not o["sold"] for o in options) else "sold_out"
    return "in_stock"


async def check(page, task: dict | None = None) -> str:
    try:
        await page.locator(".buy_wrap").first.wait_for(timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    state = "unknown"
    for _ in range(CHECK_TRIES):
        state = classify(await page.evaluate(STATE_JS), (task or {}).get("size", ""))
        if state != "unknown":
            break
        await page.wait_for_timeout(CHECK_STEP_MS)
    return state


async def describe(page) -> str:
    signals = await page.evaluate(STATE_JS)
    parts = []
    if signals.get("openSoon"):
        parts.append(signals["openSoon"])
    parts.append("바로구매 버튼 " + ("있음" if signals.get("buy") else "없음"))
    if signals.get("options"):
        parts.append("옵션 " + ", ".join(o["name"] + ("(품절)" if o["sold"] else "") for o in signals["options"][:8]))
    return " | ".join(parts)


# ── 로그인 ──────────────────────────────────────────────────────

ID_FIELD = "#id_input"
PASSWORD_FIELD = "#password_input"
LOGIN_BUTTON = "#loginSubmit"
LOGIN_WAIT_MS = 15000
CAPTCHA = "#captchaArea:visible, .g-recaptcha:visible, iframe[src*='recaptcha']:visible"


def on_login_page(url: str) -> bool:
    return "/account/login" in urlparse(url or "").path


async def login_state(page, default: str = "unknown") -> str:
    """'in', 'out', 'unknown'. (페이지를 옮기지 않습니다)"""
    if on_login_page(page.url):
        return "out"
    if await page.locator("a:visible").filter(has_text=re.compile("로그아웃")).count():
        return "in"
    if await page.locator("a._loginBtn:visible").count():
        return "out"
    return default


async def login(page, user_id: str, password: str, log=None) -> str:
    back = page.url if SHOP_HOSTS.search(urlparse(page.url).hostname or "") else HOME_URL
    await page.goto(LOGIN_URL.format(quote(back, safe="")), wait_until="domcontentloaded")
    field = page.locator(ID_FIELD).first
    try:
        await field.wait_for(state="visible", timeout=8000)
    except Exception:
        return await login_state(page, default="in")  # 로그인 칸이 없음 = 이미 로그인됨
    if await page.locator(CAPTCHA).count():
        if log:
            log("CJ온스타일: 로그인 화면에 보안문자(reCAPTCHA)가 있어 창에서 직접 로그인해 주세요")
        return "out"  # 보안문자는 풀지 않습니다 — 창을 띄워 직접 로그인
    await field.fill(user_id)
    await page.locator(PASSWORD_FIELD).first.fill(password)
    try:
        await page.locator(LOGIN_BUTTON).first.click(timeout=5000)
        await page.wait_for_url(lambda url: not on_login_page(url), timeout=LOGIN_WAIT_MS)
    except Exception:
        pass  # 비밀번호 오류·보안문자·추가 인증이면 로그인 화면에 남음 → 창을 띄워 직접 로그인
    await page.wait_for_timeout(500)
    if on_login_page(page.url):
        return "out"
    return await login_state(page, default="in")


# ── 주문 ────────────────────────────────────────────────────────

async def choose_option(page, size: str, note) -> None:
    """옵션 상품이면 그 옵션 하나를 고릅니다. 단일 상품이면 아무것도 하지 않습니다."""
    from checkout import Decline

    items = page.locator(OPTION_ITEMS)
    if not await items.count():
        return
    names = [option_name(t) for t in await page.locator(OPTION_ITEMS + " .option_item").all_inner_texts()]
    wanted = option_name(size)
    if not wanted:
        if len(names) == 1:
            index = 0
        else:
            raise Decline("옵션이 여러 개인 상품입니다 — Task의 사이즈 칸에 옵션 이름을 넣어 주세요 (예: 블랙/M)")
    else:
        index = next((i for i, n in enumerate(names) if wanted == n), None)
        if index is None:
            index = next((i for i, n in enumerate(names) if wanted in n), None)
        if index is None:
            raise Decline(f"옵션 '{size}'가 없습니다 (있는 옵션: {', '.join(names)})")
    await page.locator(SELECT_TOGGLE).first.click(timeout=5000)
    await items.nth(index).locator("a").first.click(timeout=5000)
    note(f"옵션 '{names[index]}' 선택")
    await page.wait_for_timeout(200)


def on_order_page(url: str) -> bool:
    parts = urlparse(url or "")
    return bool(SHOP_HOSTS.search(parts.hostname or "")) and bool(re.search(r"order", parts.path, re.I)) \
        and "/item/" not in parts.path


async def start_checkout(page, task: dict | None = None, log=None):
    """상품 페이지 → (옵션 선택) → 바로구매 → 주문서. 주문서 페이지를 돌려줍니다."""
    from checkout import Decline

    def note(msg: str) -> None:
        if log:
            log(f"CJ온스타일: {msg}")

    task = task or {}
    url = task.get("url", "")
    if url and item_number(page.url) != item_number(url):
        await page.goto(url, wait_until="domcontentloaded", timeout=LOAD_TIMEOUT_MS)
    await choose_option(page, task.get("size", ""), note)
    buy = page.locator(BUY).first
    try:
        await buy.wait_for(state="visible", timeout=STEP_TIMEOUT_MS)
        await buy.click(timeout=5000)
    except Exception:
        raise Decline("상품 페이지에서 '바로구매' 버튼을 누르지 못했습니다")
    note("바로구매 누름")
    try:
        await page.wait_for_url(lambda u: on_order_page(u) or on_login_page(u), timeout=LOAD_TIMEOUT_MS)
    except Exception:
        raise Decline(f"'바로구매'를 눌렀지만 주문서로 넘어가지 않았습니다 (지금 {urlparse(page.url).path})")
    if on_login_page(page.url):
        raise Decline("CJ온스타일 로그인이 풀렸습니다 — Task를 다시 시작하면 다시 로그인합니다")
    note(f"주문서 열림: {urlparse(page.url).path}")
    return page


ORDER_DONE_PATH = re.compile(r"order.*(complete|finish|result|done)", re.I)


def order_done(url: str) -> str | None:
    """주문 완료 화면이면 주문번호(모르면 빈 문자열), 아니면 None."""
    parts = urlparse(url or "")
    if not SHOP_HOSTS.search(parts.hostname or "") or not ORDER_DONE_PATH.search(parts.path or ""):
        return None
    query = parse_qs(parts.query)
    for key in ("ordNo", "orderNo", "ord_no", "orderId"):
        if query.get(key):
            return query[key][0]
    tail = [p for p in parts.path.split("/") if p]
    return tail[-1] if tail and tail[-1].isdigit() else ""

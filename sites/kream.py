"""KREAM(kream.co.kr) 상품 감시 · 즉시 구매 진행

KREAM은 Nuxt로 만든 사이트입니다. (2026-12 로그인 없이 실제 페이지로 확인한 구조)
- 상품 페이지 /products/{번호}: 아래쪽 큰 버튼 글자가 '구매하기'면 살 수 있고, '일시 품절'·'품절'이면 못 삽니다.
  페이지 안 JSON-LD(schema.org Product)의 offers.availability 도 InStock / OutOfStock 으로 같이 나옵니다.
- 사이즈별 즉시 구매가(판매 입찰 최저가)는 로그인해야 보입니다 ('모든 시세는 로그인 후 확인 가능합니다').
- 구매 경로: /buy/select?productId={번호} (사이즈 고르기) → /buy/{번호}?size=… → 즉시 구매 → 주문/결제 화면.
  로그인이 안 되어 있으면 /login?returnUrl=… 로 넘어갑니다.
- 로그인: /login/email 에서 input[type=email] / input[type=password] → '로그인' 버튼

로그인한 뒤의 화면(사이즈 고르기·즉시 구매·주문/결제·완료)은 계정이 없어 아직 직접 보지 못했습니다.
그래서 버튼 글자 위주로 찾고, 처음 실제로 돌릴 때 Task 로그를 확인해 주세요.

결제는 KREAM 자체 결제 화면(카드·계좌 간편결제·네이버페이 등)이라, 봇은 주문/결제 화면까지만 가고
창을 화면에 띄웁니다. 결제수단을 고르고 '결제하기'는 직접 누릅니다. (MANUAL_PAY)
"""

import re
from urllib.parse import parse_qs, urlparse

HOME_URL = "https://kream.co.kr/"
LOGIN_URL = "https://kream.co.kr/login/email"
HOSTS = ("kream.co.kr", "www.kream.co.kr")
SELECT_URL = "https://kream.co.kr/buy/select?productId={}"
PAY_NAME = "KREAM 결제"
CHECK_TAKES_TASK = True   # check(page, task) — 사이즈·희망가까지 봅니다
PRICE_LIMIT = True        # Task 창에 '희망가(최대 가격)' 칸을 보여 줍니다
MANUAL_PAY = True         # 주문/결제 화면에서 창을 띄우고 결제는 사용자가 직접

BUY_TEXT = re.compile(r"^\s*구매하기\s*$")
SOLD_TEXT = re.compile(r"일시\s*품절|품절|판매\s*종료|sold\s*out", re.I)
INSTANT_TAB = re.compile(r"^\s*즉시\s*구매\s*$")
NO_ASK = re.compile(r"구매\s*입찰|판매\s*입찰\s*없음|-\s*$")
PRICE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{4,})\s*원?")
LOGIN_BUTTON = re.compile(r"^\s*로그인\s*$")
LOGOUT_TEXT = re.compile(r"로그아웃")
BUTTONS = "button:visible, a:visible"
CLICKABLE = "button:visible, a:visible, label:visible, li:visible, [role=button]:visible"
LOAD_TIMEOUT_MS = 15000
CHECK_TRIES = 20
CHECK_STEP_MS = 150
STEP_TIMEOUT_MS = 8000

# 상품 페이지의 신호를 한 번에 읽습니다: JSON-LD 재고·가격 + 보이는 구매 버튼 글자
STATE_JS = r"""() => {
  let availability = '', price = null;
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const data = JSON.parse(s.textContent || '{}');
      if (data && data['@type'] === 'Product' && data.offers) {
        availability = String(data.offers.availability || '');
        price = data.offers.price ?? null;
      }
    } catch (e) {}
  }
  const texts = [...document.querySelectorAll('button')]
    .filter(b => b.offsetParent !== null)
    .map(b => ({text: (b.innerText || '').trim().replace(/\s+/g, ' '), off: b.disabled}));
  const buy = texts.some(t => /^구매하기$/.test(t.text) && !t.off);
  const sold = texts.some(t => /^(일시 품절|품절|판매 종료)$/.test(t.text));
  return {availability, price, buy, sold};
}"""

SHEET_JS = r"""() => [...document.querySelectorAll('[role=dialog], [class*=sheet], [class*=modal], [class*=layer]')]
  .some(el => el.offsetParent !== null && /옵션|사이즈|size/i.test(el.innerText || ''))"""

# 사이즈 고르기 화면: 보이는 항목마다 첫 줄(사이즈)과 나머지(가격 또는 '구매입찰')를 읽습니다
OPTIONS_JS = r"""() => {
  // 옵션 창(바텀시트·모달)이 떠 있으면 그 안만 봅니다. 없으면(사이즈 고르기 화면) 페이지 전체.
  const sheets = [...document.querySelectorAll('[role=dialog], [class*=sheet], [class*=modal], [class*=layer]')]
    .filter(el => el.offsetParent !== null && (el.innerText || '').trim());
  const root = sheets.length ? sheets[sheets.length - 1] : document;
  const seen = new Set(), out = [];
  for (const el of root.querySelectorAll('button, li, a, [role=button], [role=radio], label')) {
    if (el.offsetParent === null) continue;
    const lines = (el.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
    if (lines.length < 1 || lines.length > 4) continue;
    const key = lines.join('|');
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({lines, off: !!el.disabled || el.getAttribute('aria-disabled') === 'true', sheet: sheets.length > 0});
  }
  return out;
}"""


def product_id(url: str) -> str | None:
    """상품 주소에서 상품번호. (예: https://kream.co.kr/products/1109909 → '1109909')"""
    match = re.search(r"/products/(\d+)", urlparse(url or "").path)
    return match.group(1) if match else None


def parse_price(text: str) -> int | None:
    match = PRICE.search(text or "")
    return int(match.group(1).replace(",", "")) if match else None


def max_price(task: dict | None) -> int | None:
    value = str((task or {}).get("max_price", "")).replace(",", "").replace("원", "").strip()
    return int(value) if value.isdigit() and int(value) > 0 else None


def classify(signals: dict) -> str:
    """상품 전체가 살 수 있는지. 버튼 글자를 먼저 보고, 없으면 JSON-LD를 봅니다."""
    if not signals:
        return "unknown"
    if signals.get("sold"):
        return "sold_out"
    if signals.get("buy"):
        return "in_stock"
    availability = signals.get("availability") or ""
    if availability.endswith("InStock"):
        return "in_stock"
    if availability.endswith(("OutOfStock", "Discontinued", "SoldOut")):
        return "sold_out"
    return "unknown"


def read_options(items: list) -> list[dict]:
    """사이즈 고르기 화면의 항목들 → [{'size', 'price'(없으면 None)}]. 가격이 없으면 즉시 구매할 매물이 없음."""
    options = []
    for item in items or []:
        lines = item.get("lines") or []
        if not lines or item.get("off"):
            continue
        size = lines[0]
        if PRICE.fullmatch(size.strip()) or len(size) > 20:
            continue  # 첫 줄이 가격이거나 긴 안내문이면 사이즈 칸이 아님
        rest = " ".join(lines[1:])
        price = parse_price(rest)
        if price is None and not (NO_ASK.search(rest) if rest else item.get("sheet")):
            continue  # 가격도 '구매입찰'도 없는 한 줄짜리는 옵션 창 안에서만 옵션으로 봄 (공유·관심 버튼 제외)
        if size in ("구매하기", "판매하기", "판매", "공유", "관심", "닫기", "확인", "취소"):
            continue
        option = {"size": size, "price": price}
        if price is None and rest:
            option["bid"] = True  # '구매입찰'만 보임 = 즉시 구매할 매물 없음 (누르면 입찰로 감)
        options.append(option)
    return options


def pick_option(options: list[dict], size: str, limit: int | None):
    """살 사이즈를 고릅니다. ('found', 옵션) / ('wait', 이유) / ('missing', 이유)

    - 사이즈를 넣었으면 그 사이즈만, 비웠으면 희망가 안에서 가장 싼 사이즈
    - 즉시 구매가(가격)가 없으면 매물이 없는 것 → 기다림 (재입고 감시)
    - 희망가를 넣었으면 그 가격 이하일 때만"""
    size = (size or "").strip()
    if size:
        match = next((o for o in options if o["size"].replace(" ", "") == size.replace(" ", "")), None)
        if match is None:
            names = ", ".join(o["size"] for o in options) or "없음"
            return "missing", f"사이즈 '{size}'가 없습니다 (있는 사이즈: {names})"
        candidates = [match]
    else:
        candidates = options
    priced = [o for o in candidates if o["price"] is not None]
    if not priced:
        return "wait", "즉시 구매할 매물 없음"
    cheapest = min(priced, key=lambda o: o["price"])
    if limit and cheapest["price"] > limit:
        return "wait", f"최저 {cheapest['price']:,}원 > 희망가 {limit:,}원"
    return "found", cheapest


async def read_select(page, pid: str, log=None) -> list[dict] | None:
    """사이즈 고르기 화면을 열어 사이즈·즉시 구매가를 읽습니다. 로그인이 풀렸으면 None."""
    await page.goto(SELECT_URL.format(pid), wait_until="domcontentloaded", timeout=LOAD_TIMEOUT_MS)
    if "/login" in urlparse(page.url).path:
        return None
    options = []
    for _ in range(CHECK_TRIES):
        options = read_options(await page.evaluate(OPTIONS_JS))
        if options:
            break
        await page.wait_for_timeout(CHECK_STEP_MS)
    if log:
        shown = ", ".join(f"{o['size']}={o['price']:,}" if o["price"] else f"{o['size']}=매물없음"
                          for o in options[:12])
        log(f"KREAM: 사이즈별 즉시 구매가 → {shown or '읽지 못함'}")
    return options


async def check(page, task: dict | None = None) -> str:
    """상품 페이지에서 살 수 있는지 봅니다. 사이즈나 희망가를 넣은 Task는 사이즈 고르기 화면에서
    그 사이즈의 즉시 구매가까지 확인합니다. (가격은 로그인해야 보임)"""
    from checkout import Decline

    try:
        await page.locator("button").first.wait_for(timeout=LOAD_TIMEOUT_MS)
    except Exception:
        pass
    state = "unknown"
    for _ in range(CHECK_TRIES):
        state = classify(await page.evaluate(STATE_JS))
        if state != "unknown":
            break
        await page.wait_for_timeout(CHECK_STEP_MS)
    task = task or {}
    if state != "in_stock" or not (task.get("size") or max_price(task)):
        return state
    pid = product_id(task.get("url", "") or page.url)
    if not pid:
        return state
    options = await read_select(page, pid)
    if options is None:
        return "in_stock"  # 로그인 전에는 가격을 못 봄 — 상품 전체 재고로 판단 (결제 단계에서 다시 확인)
    if not options:
        return state  # 사이즈 화면을 못 읽으면(브랜드 배송 상품 등) 상품 전체 재고로 판단
    verdict, detail = pick_option(options, task.get("size", ""), max_price(task))
    if verdict == "missing":
        raise Decline(detail)
    return "in_stock" if verdict == "found" else "sold_out"


async def describe(page) -> str:
    items = await page.locator("button:visible").evaluate_all(
        "els => els.map(e => `button${e.disabled ? '(off)' : ''} [${(e.innerText||'').trim().replace(/\\s+/g,' ')}]`)"
        ".filter(t => !t.endsWith('[]')).slice(0, 15)"
    )
    return " | ".join(items) or "보이는 버튼 없음"


# ── 로그인 ──────────────────────────────────────────────────────

ID_FIELD = "input[type=email]"
PASSWORD_FIELD = "input[type=password]"
LOGIN_WAIT_MS = 15000


async def login_state(page, default: str = "unknown") -> str:
    """'in', 'out', 'unknown'. (페이지를 옮기지 않습니다)
    로그인 전에는 위쪽에 '로그인' 링크(href=/login)가 있고, 로그인하면 '로그아웃'으로 바뀝니다."""
    if "/login" in urlparse(page.url).path:
        return "out"
    if await page.locator("a:visible").filter(has_text=LOGOUT_TEXT).count():
        return "in"
    if await page.locator('a[href="/login"]:visible').count():
        return "out"
    return default


async def login(page, user_id: str, password: str, log=None) -> str:
    """이메일 로그인. 'in', 'out', 'unknown' 중 하나."""
    await page.goto(LOGIN_URL, wait_until="domcontentloaded")
    field = page.locator(ID_FIELD).first
    try:
        await field.wait_for(state="visible", timeout=8000)
    except Exception:
        return await login_state(page, default="in")  # 로그인 칸이 없음 = 이미 로그인됨
    await field.fill(user_id)
    await page.locator(PASSWORD_FIELD).first.fill(password)
    await page.wait_for_timeout(200)  # 두 칸이 차야 '로그인' 버튼이 켜집니다
    button = page.locator("button:visible").filter(has_text=LOGIN_BUTTON).last
    try:
        if await button.count():
            await button.click(timeout=5000)
        else:
            await page.locator(PASSWORD_FIELD).first.press("Enter")
        await page.wait_for_url(lambda url: "/login" not in urlparse(url).path, timeout=LOGIN_WAIT_MS)
    except Exception:
        pass  # 비밀번호가 틀리거나 추가 인증이 뜨면 로그인 화면에 남음 → 창을 띄워 직접 로그인
    await page.wait_for_timeout(800)
    if "/login" in urlparse(page.url).path:
        return "out"
    return await login_state(page, default="in")


# ── 즉시 구매 ───────────────────────────────────────────────────

async def find_clickable(page, pattern, selector: str = CLICKABLE):
    for role in ("button", "link", "tab"):
        cand = page.get_by_role(role, name=pattern).first
        if await cand.count():
            return cand
    return page.locator(selector).filter(has_text=pattern).first


async def click_if_present(page, pattern, timeout_ms: int = STEP_TIMEOUT_MS) -> bool:
    target = await find_clickable(page, pattern)
    try:
        await target.wait_for(state="visible", timeout=timeout_ms)
        await target.click(timeout=5000)
        return True
    except Exception:
        return False


AGREE_JS = r"""() => {
  // '확인했습니다/동의/이해' 같은 확인 체크만 켭니다. (창고보관·포인트 사용 같은 선택 항목은 건드리지 않음)
  let ticked = 0;
  for (const box of document.querySelectorAll('input[type=checkbox], [role=checkbox]')) {
    if (box.offsetParent === null && !(box.labels && box.labels.length)) continue;
    const on = box.checked === true || box.getAttribute('aria-checked') === 'true';
    if (on) continue;
    const holder = (box.labels && box.labels[0]) || box.closest('label, li, div');
    const text = (holder && holder.innerText || '').slice(0, 200);
    if (!/확인|동의|이해|숙지/.test(text) || /창고|보관|포인트|쿠폰|마케팅|광고/.test(text)) continue;
    (box.labels && box.labels[0] || box).click();
    ticked++;
  }
  return ticked;
}"""


async def tick_agreements(page) -> int:
    """구매 전 확인 사항(확인·동의 체크)만 켭니다. 켠 개수를 돌려줍니다.
    (주문/결제 화면에 도착하면 더 누르지 않습니다 — 그 화면부터는 사용자가 직접)"""
    try:
        return await page.evaluate(AGREE_JS)
    except Exception:
        return 0


BID_TEXT = re.compile(r"입찰")                      # 구매 입찰·판매 입찰 — 절대 누르지 않음
PAY_TEXT = re.compile(r"결제하기")                    # 최종 결제 — 사용자가 직접
NEXT_TEXT = re.compile(r"^\s*(즉시\s*구매\s*(계속|하기)?|구매\s*계속|바로\s*구매|구매하기)\s*$")
ORDER_TEXT = re.compile(r"결제\s*(수단|방법)|배송\s*주소|최종\s*주문\s*정보|주문\s*/\s*결제")
MAX_STEPS = 6


def choose(options: list[dict], size: str, limit: int | None):
    """누를 옵션. 즉시 구매가가 보이면 가격으로(pick_option), 가격이 없는 옵션 창(브랜드 배송 상품)이면 이름으로.
    ('found', 옵션) / ('wait'|'missing', 이유)"""
    if any(o["price"] is not None or o.get("bid") for o in options):
        return pick_option(options, size, limit)  # 시세가 보이는 화면: 매물 있는 옵션만 (입찰로 가지 않음)
    size = (size or "").strip().replace(" ", "")
    if size:
        match = next((o for o in options if o["size"].replace(" ", "") == size), None)
        if match:
            return "found", match
        return "missing", f"옵션 '{size}'가 없습니다 (있는 옵션: {', '.join(o['size'] for o in options)})"
    if len(options) == 1:
        return "found", options[0]
    return "missing", "옵션이 여러 개인 상품입니다 — Task의 사이즈 칸에 옵션 이름을 넣어 주세요"


async def visible_text(page) -> str:
    try:
        return await page.locator("body").inner_text(timeout=2000)
    except Exception:
        return ""


async def click_next(page) -> str | None:
    """다음 단계 버튼(즉시 구매 계속·구매 계속·바로 구매·구매하기) 하나를 누릅니다.
    '입찰'이나 '결제하기'가 들어간 버튼은 누르지 않습니다. 누른 버튼 글자를 돌려줍니다."""
    buttons = page.locator("button:visible, a:visible, [role=button]:visible")
    for i in range(await buttons.count()):
        button = buttons.nth(i)
        try:
            text = " ".join((await button.inner_text(timeout=500)).split())
            if not NEXT_TEXT.match(text) or BID_TEXT.search(text) or PAY_TEXT.search(text):
                continue
            if await button.is_disabled():
                continue
            await button.click(timeout=3000)
            return text
        except Exception:
            continue
    return None


async def start_checkout(page, task: dict | None = None, log=None):
    """상품 페이지에서 '구매하기' → 그 옵션만 선택 → 즉시 구매로 주문/결제 화면까지. 그 페이지를 돌려줍니다.

    사람이 누르는 순서 그대로 진행합니다. '구매 입찰'(입찰 글자가 든 버튼)은 절대 누르지 않고,
    즉시 구매가가 없는(매물 없는) 옵션은 고르지 않습니다. 마지막 '결제하기'는 사용자가 직접 누릅니다.
    희망가를 넘는 가격이 보이면 Decline 합니다."""
    from checkout import Decline

    def note(msg: str) -> None:
        if log:
            log(f"KREAM: {msg}")

    task = task or {}
    limit = max_price(task)
    url = task.get("url", "")
    if url and urlparse(page.url).path != urlparse(url).path:
        await page.goto(url, wait_until="domcontentloaded", timeout=LOAD_TIMEOUT_MS)
    buy = page.locator("button:visible").filter(has_text=BUY_TEXT).first
    try:
        await buy.wait_for(state="visible", timeout=LOAD_TIMEOUT_MS)
        await buy.click(timeout=5000)
    except Exception:
        raise Decline("상품 페이지에서 '구매하기' 버튼을 누르지 못했습니다")
    note("구매하기 누름")
    product_path = urlparse(page.url).path
    moved = False
    for _ in range(int(LOAD_TIMEOUT_MS / 250)):  # 옵션 창이 뜨거나 구매 화면으로 넘어가길 기다림
        await page.wait_for_timeout(250)
        if urlparse(page.url).path != product_path or await page.evaluate(SHEET_JS):
            moved = True
            break
    if "/login" in urlparse(page.url).path:
        raise Decline("KREAM 로그인이 풀렸습니다 — Task를 다시 시작하면 다시 로그인합니다")
    if not moved:
        raise Decline("'구매하기'를 눌렀지만 옵션 창이 열리지 않았습니다")

    # 옵션(사이즈) 고르기: 열린 옵션 창이나 사이즈 고르기 화면 안에서만, 그 옵션 하나만 누릅니다
    options = []
    for _ in range(CHECK_TRIES):
        in_sheet = await page.evaluate(SHEET_JS)
        if in_sheet or urlparse(page.url).path.startswith("/buy"):
            options = [o for o in read_options(await page.evaluate(OPTIONS_JS))
                       if not BID_TEXT.search(o["size"]) and not BUY_TEXT.match(o["size"])]
        if options:
            break
        await page.wait_for_timeout(CHECK_STEP_MS)
    if options:
        verdict, chosen = choose(options, task.get("size", ""), limit)
        if verdict != "found":
            raise Decline(f"구매 직전 확인: {chosen}")
        price = f" · 즉시 구매가 {chosen['price']:,}원" if chosen["price"] else ""
        target = page.locator(CLICKABLE).filter(has_text=chosen["size"])
        if chosen["price"]:
            target = target.filter(has_text=f"{chosen['price']:,}")
        try:
            await target.first.click(timeout=5000)
        except Exception:
            raise Decline(f"옵션 '{chosen['size']}'를 누르지 못했습니다")
        note(f"옵션 {chosen['size']}{price} 선택")
        await page.wait_for_timeout(500)
    else:
        note("고를 옵션 목록이 보이지 않아 다음 단계로 진행합니다 (옵션 하나짜리 상품일 수 있음)")

    # 즉시 구매 → 주문/결제 화면까지 (입찰·결제하기는 누르지 않음)
    for _ in range(MAX_STEPS):
        if "/login" in urlparse(page.url).path:
            raise Decline("KREAM 로그인이 풀렸습니다 — Task를 다시 시작하면 다시 로그인합니다")
        body = await visible_text(page)
        instant = re.search(r"즉시\s*구매가\s*\n?\s*" + PRICE.pattern, body)
        if instant and limit:
            now = int(instant.group(1).replace(",", ""))
            if now > limit:
                raise Decline(f"즉시 구매가가 {now:,}원으로 올라 희망가 {limit:,}원을 넘었습니다")
        if ORDER_TEXT.search(body) and PAY_TEXT.search(body):
            note(f"주문/결제 화면 도착: {urlparse(page.url).path}")
            return page
        if await click_if_present(page, INSTANT_TAB, 800):  # '구매 입찰 / 즉시 구매' 탭이면 즉시 구매 쪽
            await page.wait_for_timeout(300)
        if await tick_agreements(page):
            note("구매 전 확인 사항 체크")
        clicked = await click_next(page)
        if not clicked:
            break
        note(f"'{clicked}' 누름")
        await page.wait_for_timeout(800)
    note(f"주문/결제 화면을 확인하지 못했습니다 — 지금 화면({urlparse(page.url).path})에서 직접 이어서 진행해 주세요")
    return page


# 주문 완료 화면 주소는 아직 직접 못 봐서 추정입니다 (구매 완료·구매 내역 화면이면 성공으로 봄)
ORDER_DONE_PATH = re.compile(r"^/(buy/.*(complete|success|result|done)|my/buying/\d+)", re.I)


def order_done(url: str) -> str | None:
    """주문 완료 화면이면 주문번호(모르면 빈 문자열), 아니면 None."""
    parts = urlparse(url or "")
    if parts.hostname not in HOSTS or not ORDER_DONE_PATH.match(parts.path or ""):
        return None
    query = parse_qs(parts.query)
    for key in ("orderId", "order_id", "transactionId", "id"):
        if query.get(key):
            return query[key][0]
    tail = [p for p in parts.path.split("/") if p]
    return tail[-1] if tail and tail[-1].isdigit() else ""

"""무료 로컬 AI(Ollama) 연결

PC에 Ollama(https://ollama.com)를 설치하고 모델을 받아 두면 치또치가 PC 안에서 AI에게 물어봅니다.
인터넷 AI 요금이 없고, 데이터가 PC 밖으로 나가지 않습니다. AI가 없거나 꺼져 있으면 모든 기능은 조용히 건너뜁니다.

쓰는 곳 (Setting → AI 연결에서 하나씩 켜고 끔)
1. explain: Decline이 나면 Task 로그를 읽고 원인·해결 방법을 한국어로 요약 → 디스코드 + 로그 파일
2. assist: 상품 페이지에서 사이트 판별이 안 될 때(확인 실패) 보이는 버튼·글자로 재고를 판단하고,
   무신사 상품 페이지에서 옵션·구매하기 버튼을 못 찾으면 AI가 고른 버튼을 누름.
   결제 화면(주문서·결제창)에서는 절대 쓰지 않습니다.
3. extract: New Task 창에서 상품 페이지나 붙여넣은 공지 글로 상품 이름·발매 시각·사이즈를 채움
"""
from __future__ import annotations

import asyncio
import json
import re
import urllib.request

DEFAULTS = {"enabled": False, "url": "http://localhost:11434", "model": "qwen3:4b",
            "explain": True, "assist": True, "extract": True}
TIMEOUT_S = 90  # 작은 모델도 그래픽카드 없이 첫 답은 오래 걸릴 수 있음
settings = dict(DEFAULTS)  # UI가 configure()로 바꿉니다 (엔진 스레드가 읽기만 함)
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # Ollama는 PC 안 — 시스템 프록시를 거치지 않음


def configure(values: dict | None) -> dict:
    settings.clear()
    settings.update({**DEFAULTS, **(values or {})})
    return settings


def on(feature: str) -> bool:
    return bool(settings.get("enabled") and settings.get(feature))


def _post(path: str, body: dict, timeout: float = TIMEOUT_S) -> dict:
    url = settings["url"].rstrip("/") + path
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with _direct.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def models(url: str | None = None, timeout: float = 5) -> list[str]:
    """설치된 모델 이름 목록 (연결 테스트). 연결이 안 되면 예외."""
    base = (url or settings["url"]).rstrip("/")
    with _direct.open(base + "/api/tags", timeout=timeout) as response:
        return [m["name"] for m in json.loads(response.read().decode("utf-8")).get("models", [])]


def is_cloud(model: str) -> bool:
    """Ollama의 유료 클라우드 모델(이름에 cloud가 붙음)인지. 치또치는 PC 안의 무료 모델만 씁니다."""
    return "cloud" in (model or "").lower()


def chat(prompt: str, system: str = "", as_json: bool = False, timeout: float = TIMEOUT_S) -> str:
    """한 번 묻고 답을 받습니다 (동기). 실패하면 예외."""
    if is_cloud(settings["model"]):
        raise ValueError(f"'{settings['model']}'은 유료 클라우드 모델입니다 — qwen3:4b 같은 PC용 모델을 쓰세요")
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = {"model": settings["model"], "messages": messages, "stream": False, "think": False,
            "options": {"temperature": 0.1}}
    if as_json:
        body["format"] = "json"
    answer = _post("/api/chat", body, timeout)["message"]["content"]
    return re.sub(r"<think>.*?</think>", "", answer, flags=re.S).strip()  # 생각 과정이 섞여 오면 뺌


def ask_json(prompt: str, system: str = "", timeout: float = TIMEOUT_S) -> dict:
    text = chat(prompt, system, as_json=True, timeout=timeout)
    match = re.search(r"\{.*\}", text, re.S)
    return json.loads(match.group(0) if match else text)


async def achat(*args, **kwargs) -> str:
    return await asyncio.to_thread(chat, *args, **kwargs)


async def aask_json(*args, **kwargs) -> dict:
    return await asyncio.to_thread(ask_json, *args, **kwargs)


# ── 1. Decline 원인 설명 ────────────────────────────────────────

EXPLAIN_SYSTEM = (
    "너는 쇼핑몰 자동 구매 봇 '치또치'의 로그를 읽고 사용자에게 설명하는 도우미야. "
    "한국어로, 기술 용어 없이, 5줄 이내로 답해. 형식:\n원인: …\n멈춘 단계: …\n해결 방법: …\n"
    "로그에 없는 내용은 지어내지 말고 모르면 모른다고 해. 비밀번호·개인정보는 절대 쓰지 마."
)


async def explain_decline(lines: list[str]) -> str:
    log = "\n".join(lines[-80:])[-6000:]  # 끝부분이 원인에 가까움
    return await achat(f"다음 Task 로그가 Decline으로 끝났어. 왜 그런지 설명해 줘.\n\n{log}", EXPLAIN_SYSTEM)


# ── 2. 상품 페이지 도우미 ─────────────────────────────────────

STOCK_SYSTEM = (
    "너는 쇼핑몰 상품 페이지의 버튼과 글자를 보고 지금 살 수 있는지 판단해. "
    'JSON만 답해: {"state": "in_stock" | "sold_out" | "unknown", "confidence": 0~1, "why": "짧은 이유"}. '
    "구매하기/바로구매 버튼이 켜져 있고 원하는 사이즈가 품절이 아니면 in_stock, 품절·재입고 알림·판매 종료면 sold_out, "
    "애매하면 unknown."
)
MIN_CONFIDENCE = 0.75


async def judge_stock(description: str, text: str, size: str = "") -> tuple[str, str]:
    """(상태, 이유). 확신이 낮으면 'unknown'."""
    want = f"원하는 사이즈: {size}\n" if size else ""
    data = await aask_json(f"{want}보이는 버튼: {description[:1500]}\n\n페이지 글자(앞부분):\n{text[:3000]}",
                           STOCK_SYSTEM, timeout=45)
    state = data.get("state")
    if state not in ("in_stock", "sold_out") or float(data.get("confidence", 0)) < MIN_CONFIDENCE:
        return "unknown", str(data.get("why", ""))[:100]
    return state, str(data.get("why", ""))[:100]


CLICKABLES_JS = r"""() => {
  document.querySelectorAll('[data-chittochi-ai]').forEach(e => e.removeAttribute('data-chittochi-ai'));
  const out = [];
  const els = [...document.querySelectorAll('button, a, [role=button], [role=option], [role=radio], label, li, [data-mds]')];
  for (const e of els) {
    if (!e.offsetParent) continue;
    const r = e.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) continue;
    const t = (e.innerText || e.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 60);
    if (!t) continue;
    out.push({i: out.length, tag: e.tagName.toLowerCase(), text: t, off: !!e.disabled || e.getAttribute('aria-disabled') === 'true'});
    e.setAttribute('data-chittochi-ai', String(out.length - 1));
    if (out.length >= 150) break;
  }
  return out;
}"""
CLICK_SYSTEM = (
    "너는 쇼핑몰 상품 페이지에서 눌러야 할 요소 하나를 고르는 도우미야. 요소 목록(번호·태그·글자)과 목표를 보고 "
    'JSON만 답해: {"index": 번호 또는 -1, "confidence": 0~1}. '
    "결제·주문 확정·결제하기·동의 버튼은 절대 고르지 마. 확실하지 않으면 -1."
)
NEVER_CLICK = re.compile(r"결제하기|주문\s*확정|동의하고|pay\s*now|place\s*order", re.I)


async def click_by_ai(page, goal: str, log=None) -> bool:
    """AI가 goal(예: "사이즈 'L' 옵션", "구매하기 버튼")에 맞는 요소를 골라 누릅니다. 눌렀으면 True."""
    items = await page.evaluate(CLICKABLES_JS)
    if not items:
        return False
    listing = "\n".join(f"{x['i']}. <{x['tag']}{' 꺼짐' if x['off'] else ''}> {x['text']}" for x in items)
    data = await aask_json(f"목표: {goal}\n\n요소 목록:\n{listing}", CLICK_SYSTEM, timeout=45)
    index = int(data.get("index", -1))
    if index < 0 or index >= len(items) or float(data.get("confidence", 0)) < MIN_CONFIDENCE:
        if log:
            log(f"AI: '{goal}'을(를) 확실히 고르지 못했습니다")
        return False
    if NEVER_CLICK.search(items[index]["text"]):
        if log:
            log(f"AI가 결제 관련 버튼을 골라 누르지 않았습니다: {items[index]['text']}")
        return False
    await page.locator(f'[data-chittochi-ai="{index}"]').first.click(timeout=5000)
    if log:
        log(f"AI: '{goal}' → [{items[index]['text']}] 눌렀습니다")
    return True


# ── 3. 상품 정보 채우기 ───────────────────────────────────────

EXTRACT_SYSTEM = (
    "너는 쇼핑몰 상품 페이지나 발매 공지 글에서 정보를 뽑는 도우미야. JSON만 답해: "
    '{"name": "상품 이름(40자 이내)", "release_at": "YYYY-MM-DD HH:MM" 또는 "", '
    '"sizes": ["사이즈", ...], "price": "가격 글자" 또는 ""}. '
    "발매/응모/오픈 시각이 글에 분명히 있을 때만 release_at을 채우고, 연도가 없으면 {year}년으로 해. 모르면 빈 값."
)


def extract_info(text: str, year: int) -> dict:
    """(동기) 글에서 상품 정보 추출."""
    data = ask_json(f"다음 글에서 정보를 뽑아 줘.\n\n{text[:6000]}", EXTRACT_SYSTEM.replace("{year}", str(year)))
    sizes = data.get("sizes") or []
    return {"name": str(data.get("name") or "")[:40].strip(),
            "release_at": str(data.get("release_at") or "").strip(),
            "sizes": [str(s).strip() for s in sizes if str(s).strip()][:30],
            "price": str(data.get("price") or "").strip()}


def page_text(url: str, timeout: float = 10) -> str:
    """(동기) 상품 페이지 HTML에서 제목·설명·본문 글자를 뽑습니다. (자바스크립트로 그리는 부분은 빠질 수 있음)"""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "ko-KR,ko"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        html = response.read(2_000_000).decode("utf-8", "ignore")
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    meta = re.findall(r'<meta[^>]+(?:name|property)="(?:description|og:title|og:description)"[^>]+content="([^"]*)"',
                      html, re.I)
    body = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    body = re.sub(r"\s+", " ", body)
    head = " / ".join([title.group(1).strip()] if title else []) + " / " + " / ".join(meta)
    return (head + "\n" + body)[:8000]

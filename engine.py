"""화면이 멈추지 않도록 브라우저와 Task를 별도 스레드에서 실행합니다.

창 종류 (모두 서로 독립된 Chrome, 각자 프로필 폴더를 씀)
- 계정 창(profiles/[사이트_]account_<아이디>): 계정 하나 = 창 하나 = Task 하나.
  · Account의 '실행'/'전체 로그인': 화면 없이(헤드리스) 로그인합니다. 실패하면 창을 화면에 띄워
    직접 로그인하게 하고, 로그인되면 창을 닫습니다.
  · Task: 화면 밖에(보이지 않게) 띄워 로그인 → 감시 → 결제까지 진행하고,
    네이버페이 비밀번호 키패드가 뜨면 그 창만 화면 안으로 가져옵니다.
    Task에 프록시를 지정하면 그 창 전체가 프록시를 쓰되, 네이버 주소는 항상 local로 접속합니다.
- 네이버 창(profiles/naver): Setting에서 네이버페이용 네이버 계정에 직접 로그인합니다. (항상 local)
  로그인 쿠키를 저장해 두었다가 Task마다 계정 창에 넣어 줍니다.
- 모든 창에 Setting에서 고른 확장 프로그램(예: easyPay_New)을 설치해 띄웁니다.
"""

import asyncio
import importlib
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright

import accounts as acc
import ai
import config as cfg
import history
import proxies as px
import stealth
from monitor import first_line
from taskrun import TaskRunner

SESSION_SAVE_SECONDS = 5
OFFSCREEN = (-32000, -32000)
OFFSCREEN_ARGS = [  # 화면 밖 창도 느려지지 않게 합니다
    f"--window-position={OFFSCREEN[0]},{OFFSCREEN[1]}",
    "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
]
EXTENSION_ARGS = ["--enable-unsafe-extension-debugging"]  # 설치된 Chrome에 확장 프로그램을 넣는 데 필요
# 여러 창을 동시에 띄울 때 브라우저의 배경 작업을 줄여 가볍게 합니다. (페이지·결제 동작에는 영향 없음)
PERF_ARGS = [
    "--disable-background-networking", "--disable-client-side-phishing-detection",
    "--disable-default-apps", "--disable-sync", "--disable-translate",
    "--no-first-run", "--no-default-browser-check", "--disable-component-update",
    "--disable-domain-reliability", "--mute-audio", "--metrics-recording-only",
]
WINDOW_SIZE_ARG = "--window-size=1280,900"  # 처음 창 크기 (쇼핑몰은 PC 화면으로)
# Task 창에서는 쇼핑몰(과 그 이미지 서버)의 이미지·글꼴·영상만 받지 않아 페이지가 빨리 뜹니다.
# 네이버페이·토스 등 결제 화면은 그림이 필요해서 막지 않습니다.
SHOP_ASSET_HOSTS = (r"playshop\.co\.kr|cafe24\.com|cafe24img\.com|shooook\.co\.kr|tune\.kr|cdn\.shopify\.com|"
                    r"vreview\.tv|kasina\.co\.kr|kasina-store\.com|"
                    r"musinsa\.com|msscdn\.net")  # 무신사 상품·주문서 이미지 (image/static.msscdn.net)
HEAVY_ASSETS = re.compile(
    rf"^https?://(?:[^/]*\.)?(?:{SHOP_ASSET_HOSTS})(?::\d+)?/[^?#]*"
    r"\.(?:png|jpe?g|gif|webp|avif|svg|ico|bmp|woff2?|ttf|otf|eot|mp4|webm|mov)(?:[?#]|$)", re.I)
KEYPAD_BOUNDS = {"left": 240, "top": 60, "width": 460, "height": 860}  # 먼저 휴대폰 너비로 띄워 화면이 잘리지 않게
KEYPAD_MARGIN = 12  # 키패드 둘레에 남길 여백(px)
LOGIN_BOUNDS = {"left": 160, "top": 40, "width": 1180, "height": 900}  # 직접 로그인용: 보통 크기 창
EXTENSION_WINDOW = {"width": 400, "height": 640}  # 키패드 옆에 띄우는 확장 프로그램 설정 창
# 설치된 확장 프로그램의 저장소에서 {start: bool} 꼴 값(easyPay의 '켜짐' 스위치)을 찾아 켭니다.
# easyPay는 설치 때마다 start를 끄므로(onInstalled), 봇이 설치 뒤 다시 켜 줍니다. START를 누를 필요가 없습니다.
# 하드코딩하지 않고 start 필드가 있는 값만 건드리므로, 다른 모양의 확장은 그대로 둡니다.
ARM_EXTENSION_JS = """
(extra) => new Promise((resolve) => {
  try {
    chrome.storage.sync.get(null, (all) => {
      const out = {}; let hit = false;
      for (const [k, v] of Object.entries(all || {})) {
        if (v && typeof v === 'object' && typeof v.start === 'boolean') {
          // 이미 켜져 있으면 startedAt 을 그대로 둡니다. easyPay 는 startedAt 이 바뀔 때마다
          // 자동입력을 '다시' 실행하므로, 값을 새로 찍으면 비밀번호가 두 번 입력됩니다.
          const alreadyOn = v.start === true && v.startedAt;
          out[k] = Object.assign({}, v, extra, {
            start: true, startedAt: alreadyOn ? v.startedAt : Date.now(),
          });
          hit = true;
        }
      }
      if (!hit) { resolve(false); return; }
      chrome.storage.sync.set(out, () => resolve(true));
    });
  } catch (e) { resolve(false); }
});
"""
# 키패드(비밀번호 입력 영역)를 찾아 화면 가운데로 옮기고, 그 크기와 창 테두리 크기를 돌려줍니다.
KEYPAD_FIND_JS = r"""() => {
  const shown = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 60 && r.height > 60 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const size = e => { const r = e.getBoundingClientRect(); return r.width * r.height; };
  let best = [...document.querySelectorAll('iframe')].find(f => shown(f) && /keypad|pin|passw|pwd|auth/i.test(f.src || ''));
  if (!best) {
    const named = [...document.querySelectorAll('[class*=keypad i], [id*=keypad i], [class*=pinpad i], [class*=secure_pad i]')]
      .filter(shown);
    // 이름에 keypad가 들어간 것 중 비밀번호 칸까지 감싸는 가장 바깥 영역
    best = named.sort((a, b) => size(b) - size(a))[0];
  }
  if (!best) {  // 숫자 0~9 버튼이 모여 있는 가장 작은 영역
    const keys = [...document.querySelectorAll('button, a, td, li, span, div')]
      .filter(e => e.childElementCount === 0 && /^\s*\d\s*$/.test(e.textContent) && shown(e.parentElement));
    let box = keys.length >= 10 ? keys[0].parentElement : null;
    while (box && keys.filter(k => box.contains(k)).length < 10) box = box.parentElement;
    best = box;
  }
  if (!best) return null;
  best.scrollIntoView({block: 'center', inline: 'center'});
  const r = best.getBoundingClientRect();
  return {w: r.width, h: r.height, x: r.left, y: r.top, ow: outerWidth - innerWidth, oh: outerHeight - innerHeight};
}"""
NAVER_LOGIN_URL = "https://nid.naver.com/nidlogin.login?url=https%3A%2F%2Fpay.naver.com%2F"
NAVER_AUTH_COOKIE = "NID_AUT"
HEADLESS, OFFSCREEN_MODE, VISIBLE = "headless", "offscreen", "visible"
MY_CHROME_CDP = "http://127.0.0.1:9222"  # 연결 모드: 내크롬_연결모드.bat 으로 켠 크롬의 디버깅 주소 (이 PC 안에서만)
DEFAULT_CLEAN_HOURS = 24  # 창 데이터(캐시·쿠키)를 지우는 기본 주기


async def window_bounds(page, bounds: dict) -> None:
    """페이지가 있는 Chrome 창의 위치·크기를 바꿉니다."""
    session = await page.context.new_cdp_session(page)
    try:
        target = await session.send("Browser.getWindowForTarget")
        await session.send("Browser.setWindowBounds", {"windowId": target["windowId"], "bounds": {"windowState": "normal"}})
        await session.send("Browser.setWindowBounds", {"windowId": target["windowId"], "bounds": bounds})
    finally:
        await session.detach()


async def new_window_page(context):
    """같은 크롬(같은 로그인)에 탭이 아니라 새 창을 하나 열어 그 페이지를 돌려줍니다. 안 되면 새 탭."""
    browser = context.browser
    if browser is not None:
        try:
            session = await browser.new_browser_cdp_session()
            try:
                async with context.expect_page(timeout=5000) as info:
                    await session.send("Target.createTarget", {"url": "about:blank", "newWindow": True})
                return await info.value
            finally:
                await session.detach()
        except Exception:
            pass
    return await context.new_page()


class Window:
    """독립 Chrome 창 하나. 로그인 쿠키를 저장하는 창은 다시 열 때 복원합니다."""

    def __init__(self, title: str, profile: Path, session: Path | None, log, on_close=None, on_page=None,
                 extensions=None, extra_settings=None):
        """on_page(page): 탭이 새로 열릴 때마다 호출 (로그인 상태 추적용)
        extensions(): 띄울 때 설치할 확장 프로그램 폴더 목록을 돌려주는 함수
        extra_settings(): 확장 저장소에 써 넣을 값(활성화·PIN 등)을 돌려주는 함수"""
        self.title, self.profile, self.session, self.log = title, profile, session, log
        self.on_close, self.on_page = on_close, on_page
        self.extensions = extensions or (lambda: [])
        self.extension_extra_fn = extra_settings or (lambda: {})
        self.context = None
        self.mode = None  # 지금 떠 있는 방식: headless / offscreen / visible
        self.proxy = None  # 지금 쓰는 프록시 (없으면 local)
        self.extension_pages: list[str] = []  # 설치한 확장 프로그램의 설정(팝업) 화면 주소
        self.extension_ids: list[str] = []  # 설치한 확장 프로그램 id
        self.lock = asyncio.Lock()
        self.stealth = True  # 자동화 흔적 줄이기 (stealth.py) — Engine.set_stealth로 바꿈

    @property
    def is_open(self) -> bool:
        return self.context is not None

    @property
    def offscreen(self) -> bool:
        return self.mode == OFFSCREEN_MODE

    async def open(self, playwright, mode: str = VISIBLE, proxy: dict | None = None):
        """이미 다른 방식(또는 다른 프록시)으로 떠 있으면 닫고 다시 띄웁니다."""
        async with self.lock:
            if self.context is not None and (self.mode != mode or self.proxy != proxy):
                await self._close()
            if self.context is None:
                self.profile.mkdir(parents=True, exist_ok=True)
                folders = [f for f in self.extensions() if Path(f, "manifest.json").exists()]
                args = (PERF_ARGS + (OFFSCREEN_ARGS if mode == OFFSCREEN_MODE else [])
                        + (EXTENSION_ARGS if folders else []))
                args.append(WINDOW_SIZE_ARG)
                options = {"proxy": px.to_playwright(proxy)} if proxy else {}
                args, ignore, extra = stealth.launch_options(self.stealth, args, ["--disable-extensions"])
                options.update(extra)
                context = await playwright.chromium.launch_persistent_context(
                    str(self.profile), channel="chrome", headless=mode == HEADLESS,
                    ignore_default_args=ignore, args=args,
                    no_viewport=True,  # 페이지가 실제 창 크기를 따릅니다 (키패드 창을 줄였을 때 잘리지 않게)
                    **options,
                )
                if self.stealth:
                    await stealth.apply(context, headless=mode == HEADLESS, log=self.log)
                self.context, self.mode, self.proxy = context, mode, proxy
                context.on("close", lambda *_: self.closed(context))
                context.on("page", self.new_page)
                await self.install(context, folders)
                if self.extension_ids:  # 키패드가 뜨기 전에 미리 켜 두면 뜨자마자 입력됩니다
                    asyncio.create_task(self._arm_after_install())
                if self.on_page:
                    for page in context.pages:
                        self.on_page(page)
                if self.session:
                    await self.restore_session(context)
                    asyncio.create_task(self.keep_session(context))
            return self.context

    async def install(self, context, folders):
        """확장 프로그램을 이 창에 설치합니다. (설치된 Chrome은 실행 옵션으로는 넣을 수 없어 개발자 도구 명령을 씁니다)"""
        self.extension_pages, self.extension_ids = [], []
        if not folders or context.browser is None:
            return
        try:
            session = await context.browser.new_browser_cdp_session()
            for folder in folders:
                result = await session.send("Extensions.loadUnpacked", {"path": str(folder)})
                if result.get("id"):
                    self.extension_ids.append(result["id"])
                    popup = extension_popup(folder)
                    if popup:
                        self.extension_pages.append(f"chrome-extension://{result['id']}/{popup}")
            await session.detach()
        except Exception as error:
            self.log(f"{self.title}: 확장 프로그램 설치 실패 ({type(error).__name__}) {first_line(error)}")

    async def arm_extensions(self, extra: dict | None = None) -> bool:
        """설치된 확장 프로그램을 켜고 설정을 써 넣습니다. (easyPay: 활성화·PIN·시작) 켠 게 있으면 True.

        extra: 확장 저장소에 함께 써 넣을 값 (활성화, 결제수단, PIN, 키패드 속도 등).
        설치 직후 onInstalled가 start를 다시 꺼서, 몇 번 더 써서 마지막에 켜진 상태가 남게 합니다."""
        if not self.extension_ids or self.context is None:
            return False
        payload = extra if extra is not None else self.extension_extra_fn()
        armed = False
        for attempt in range(16):  # 서비스워커가 뜨고 onInstalled(start=false)가 끝날 때까지
            targets = [w for w in self.context.service_workers if w.url.split("/")[2] in self.extension_ids]
            for worker in targets:
                try:
                    if await worker.evaluate(ARM_EXTENSION_JS, payload):
                        armed = True
                except Exception:
                    pass
            # 켜진 뒤에도 2번 더 써서 onInstalled의 start=false를 덮어씁니다
            if armed and attempt >= 2:
                return True
            await asyncio.sleep(0.2)
        return armed

    async def _arm_after_install(self):
        try:
            await self.arm_extensions()  # 설치 직후 한 번 켜 둠 (결제 페이지가 뜨기 전)
        except Exception:
            pass

    def new_page(self, page):
        if self.on_page:
            self.on_page(page)
        if self.offscreen:  # 팝업도 화면 밖에 둡니다
            asyncio.create_task(self.hide(page))

    async def hide(self, page):
        try:
            await window_bounds(page, {"left": OFFSCREEN[0], "top": OFFSCREEN[1]})
        except Exception:
            pass

    async def present(self, page):
        """사용자가 직접 조작(직접 로그인 등)하도록 창을 화면 안 보통 크기로 띄웁니다."""
        self.mode = VISIBLE
        try:
            await window_bounds(page, LOGIN_BOUNDS)
        except Exception as error:
            self.log(f"{self.title}: 창을 화면에 띄우지 못했습니다 ({type(error).__name__})")
        try:
            await page.bring_to_front()
        except Exception:
            pass

    async def reveal(self, page):
        """키패드 입력을 위해 이 페이지의 창을 화면 안으로 가져오고, 키패드만 보이게 창 크기를 맞춥니다."""
        self.mode = VISIBLE
        try:
            await window_bounds(page, KEYPAD_BOUNDS)
        except Exception as error:
            self.log(f"{self.title}: 창을 화면에 띄우지 못했습니다 ({type(error).__name__})")
        await page.bring_to_front()
        try:
            await self.fit_keypad(page)
        except Exception as error:  # 못 찾으면 휴대폰 너비 창 전체를 그대로 보여줍니다
            self.log(f"{self.title}: 키패드 크기에 맞추지 못했습니다 ({type(error).__name__})")
        # 확장 프로그램(easyPay 등)을 자동으로 켭니다. 키패드 옆에 설정 창은 띄우지 않습니다.
        # 설정(활성화 키·PIN)이 없어도 '켜짐'(start)만 써서 켜 두므로, 키패드만 화면에 남습니다.
        if not self.extension_ids:
            return
        try:
            if await self.arm_extensions():
                self.log(f"{self.title}: 확장 프로그램을 켰습니다.")
        except Exception as error:
            self.log(f"{self.title}: 확장 프로그램을 켜지 못했습니다 ({type(error).__name__})")

    async def open_extension_beside(self, page):
        """키패드 창 바로 옆에 확장 프로그램(easyPay 등) 설정 창을 띄웁니다. 거기서 START를 누르면 됩니다.

        easyPay는 설치될 때마다 START를 꺼 버리는데(onInstalled), 봇은 창을 띄울 때마다 설치하므로
        미리 눌러 둔 START는 남지 않습니다. 키패드가 뜬 지금 누르면 결제 탭을 찾아 바로 진행합니다."""
        if not self.extension_pages or self.context is None or self.context.browser is None:
            return
        session = await page.context.new_cdp_session(page)
        try:
            keypad = (await session.send("Browser.getWindowForTarget"))["bounds"]
        finally:
            await session.detach()
        left = keypad["left"] + keypad["width"] + 8
        browser = await self.context.browser.new_browser_cdp_session()
        try:
            for index, url in enumerate(self.extension_pages):
                await browser.send("Target.createTarget", {
                    "url": url, "newWindow": True, "background": False,
                    "left": left + index * 24, "top": keypad["top"] + index * 24,
                    "width": EXTENSION_WINDOW["width"], "height": EXTENSION_WINDOW["height"],
                })
        finally:
            await browser.detach()

    async def fit_keypad(self, page) -> bool:
        """창을 키패드 크기로 줄입니다. 키패드가 화면 아래에 붙은 창이면 위쪽이 잘려 나가 키패드만 남습니다."""
        found = None
        for _ in range(15):  # 키패드 애니메이션이 끝날 때까지 최대 약 1.5초 (키패드 iframe도 바깥 페이지에서 찾음)
            await page.wait_for_timeout(100)
            try:
                found = await page.evaluate(KEYPAD_FIND_JS)
            except Exception:
                found = None
            if found:
                break
        if not found:
            return False
        width = int(max(found["w"], 300) + found["ow"] + 2 * KEYPAD_MARGIN)
        height = int(found["h"] + found["oh"] + 2 * KEYPAD_MARGIN)
        bounds = {"left": KEYPAD_BOUNDS["left"], "top": KEYPAD_BOUNDS["top"],
                  "width": min(width, KEYPAD_BOUNDS["width"]), "height": min(height, KEYPAD_BOUNDS["height"])}
        await window_bounds(page, bounds)
        await page.wait_for_timeout(150)
        await page.evaluate(KEYPAD_FIND_JS)  # 창 크기가 바뀐 뒤 다시 가운데로
        return True

    async def clear_data(self, cookies: bool = True) -> None:
        """이 창에 쌓인 캐시와 (cookies=True면) 쿠키를 지웁니다. 창이 열려 있을 때만 됩니다."""
        if self.context is None:
            return
        page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        session = await self.context.new_cdp_session(page)
        try:
            await session.send("Network.clearBrowserCache")
            if cookies:
                await session.send("Network.clearBrowserCookies")
        finally:
            await session.detach()

    def closed(self, context):
        if self.context is context:
            self.context, self.mode = None, None
            if self.on_close:
                self.on_close(self)

    async def page(self, playwright, mode: str = VISIBLE, proxy: dict | None = None):
        """비어 있는 첫 탭이 있으면 그것을, 없으면 새 탭을 씁니다."""
        context = await self.open(playwright, mode, proxy)
        for page in context.pages:
            if page.url in ("about:blank", ""):
                return page
        return await context.new_page()

    async def restore_session(self, context):
        try:
            if self.session.exists():
                cookies = json.loads(self.session.read_text(encoding="utf-8"))
                if cookies:
                    await context.add_cookies(cookies)
        except Exception as error:
            self.log(f"{self.title}: 로그인 정보 복원 실패 ({type(error).__name__})")

    async def save_session(self, context):
        # 브라우저를 닫으면 사라지는 쿠키(로그인 세션)만 따로 저장합니다.
        cookies = [c for c in await context.cookies() if c.get("expires", -1) == -1]
        temp = self.session.with_suffix(".tmp")
        temp.write_text(json.dumps(cookies), encoding="utf-8")
        temp.replace(self.session)

    async def keep_session(self, context):
        while self.context is context:
            await asyncio.sleep(SESSION_SAVE_SECONDS)
            try:
                await self.save_session(context)
            except Exception:
                return  # 창이 닫히면 마지막 저장본을 유지합니다.

    async def _close(self):
        context = self.context
        if context is None:
            return
        if self.session:
            try:
                await self.save_session(context)
            except Exception:
                pass
        self.context, self.mode = None, None
        try:
            await context.close()
        except Exception:
            pass

    async def close(self):
        await self._close()


def extension_popup(folder) -> str:
    """확장 프로그램의 설정(아이콘을 눌렀을 때 뜨는) 화면 파일 이름"""
    try:
        manifest = json.loads(Path(folder, "manifest.json").read_text(encoding="utf-8-sig"))
    except Exception:
        return ""
    return (manifest.get("action") or manifest.get("browser_action") or {}).get("default_popup", "") \
        or manifest.get("options_page", "")


# 광고·방문 통계 스크립트 (주문·결제에 쓰이지 않음). 네이버·결제사 주소는 넣지 않습니다.
TRACKERS = re.compile(
    r"^https?://(?:[^/]*\.)?(?:facebook\.net|facebook\.com/tr|criteo\.com|criteo\.net|googletagmanager\.com|"
    r"google-analytics\.com|doubleclick\.net|analytics\.tiktok\.com|ads-twitter\.com|vreview\.tv|"
    r"t1\.kakaocdn\.net/kas|clarity\.ms|hotjar\.com|channel\.io)(?:[:/]|$)", re.I)


# 결제·키패드 화면은 그림이 키패드 숫자일 수 있어 절대 막지 않습니다
PAY_PAGE_HOSTS = re.compile(r"(?:^|\.)(?:musinsapayments\.com|naver\.com|kream\.co\.kr|tosspayments\.com)$", re.I)


def from_pay_page(request) -> bool:
    """이 요청을 보낸 화면(프레임)이 결제·키패드 화면인지. 알 수 없으면 True(막지 않음)."""
    try:
        host = urlparse(request.frame.url).hostname or ""
    except Exception:
        return True
    return bool(PAY_PAGE_HOSTS.search(host))


async def skip_heavy(route) -> None:
    if from_pay_page(route.request):
        await route.fallback()
    else:
        await route.abort()


async def block_heavy_assets(target) -> None:
    """Task 창(context) 또는 탭(page)을 빠르게: 쇼핑몰 이미지·글꼴, 광고·통계 스크립트를 받지 않습니다.
    결제·키패드 화면에서 보낸 요청은 그대로 둡니다."""
    await target.route(HEAVY_ASSETS, skip_heavy)
    await target.route(TRACKERS, lambda route: route.abort())


def safe_name(text: str) -> str:
    return re.sub(r"[^\w.-]+", "_", text, flags=re.UNICODE).strip("_")[:40] or "task"


class Engine:
    def __init__(self, base: Path, emit, log):
        """emit(kind, value): 화면에 상태를 전달합니다.
        ('account', (사이트, 아이디, 'checking'|'in'|'fail')) / ('task', (Task id, 단계, 메모))
        ('task_end', (Task id, 로그 파일)) / ('naver', 'in'|'out') / ('bell', None) / ('purchase', ...)
        """
        self.base, self.emit, self.log = base, emit, log
        self.profiles = base / "profiles"  # 로그인 정보: 절대 공유하지 마세요
        self.task_logs = base / "logs" / "tasks"
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.playwright = None
        # 계정 관련 키는 모두 (사이트, 아이디)
        self.account_windows: dict[tuple[str, str], Window] = {}
        self.login_states: dict[tuple[str, str], str] = {}  # 마지막으로 확인한 로그인 상태
        self.accounts: dict[str, list[dict]] = {}
        self.extensions: list[str] = []  # 모든 창에 설치할 확장 프로그램 폴더
        self.ext_license = ""  # easyPay 활성화 키
        self.ext_pin = ""  # 네이버페이 간편비밀번호 (키패드 자동입력용)
        self.clean_interval = DEFAULT_CLEAN_HOURS * 3600  # 창 데이터(캐시·쿠키)를 이 간격마다 지웁니다
        self.clean_file = self.profiles / "cleaned.json"  # 프로필별 마지막 정리 시각
        self.notifier = None  # 화면에서 넣어 줍니다
        self.orders_seen: set[tuple[str, str, str]] = set()  # 같은 주문 완료 페이지를 새로고침해도 한 번만 알림
        self.tasks: dict[str, asyncio.Task] = {}  # Task id → 실행 중인 작업
        self.busy: dict[tuple[str, str], str] = {}  # (사이트, 아이디) → 그 계정 창을 쓰는 Task id
        self.naver_file = self.profiles / "naver_cookies.json"  # 네이버페이용 네이버 로그인 쿠키
        # '내 크롬': 화면에 보이는 크롬 창 하나 (profiles/my_chrome). 여기서 한 번 로그인하면 계속 유지되고,
        # '내 크롬에서 실행'을 켠 Task는 이 창에 새 탭을 열어 진행합니다. 캐시·쿠키 정리를 하지 않습니다.
        self.my_window = Window("내 크롬", self.profiles / "my_chrome", None, log,
                                extensions=lambda: self.extensions, extra_settings=self.extension_extra)
        self.naver_window = Window("네이버", self.profiles / "naver", None, log, on_page=self.naver_tracker,
                                   on_close=lambda _w: self.emit("naver", self.naver_state()),
                                   extensions=lambda: self.extensions, extra_settings=self.extension_extra)
        self.start_lock = asyncio.Lock()
        self.stealth = True

    def set_stealth(self, enabled: bool):
        """자동화 흔적 줄이기 켜기/끄기. 다음에 여는 창부터 적용됩니다.
        (연결 모드로 붙는 사용자의 크롬에는 손대지 않습니다 — 원래 일반 크롬이라 필요 없음)"""
        self.stealth = bool(enabled)
        for window in [self.naver_window, self.my_window, *self.account_windows.values()]:
            window.stealth = self.stealth

    def run(self, coroutine):
        """화면 스레드에서 호출합니다."""
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    async def driver(self):
        async with self.start_lock:
            if self.playwright is None:
                self.playwright = await async_playwright().start()
            return self.playwright

    async def set_extensions(self, folders: list[str]):
        """다음에 여는 창부터 적용됩니다."""
        self.extensions = list(folders)

    def set_extension_auth(self, license_key: str, pin: str):
        """easyPay 활성화 키와 네이버페이 PIN. 다음에 켜는 창부터 자동으로 써 넣습니다."""
        self.ext_license, self.ext_pin = (license_key or "").strip(), (pin or "").strip()

    def extension_extra(self) -> dict:
        """확장 저장소에 써 넣을 값. 활성화 키가 있으면 활성화, PIN이 있으면 네이버페이 자동입력."""
        extra: dict = {}
        if self.ext_license:  # run.js는 라이선스를 검사하지 않고, 팝업만 loggedIn을 봅니다
            extra.update(loggedIn=True, expiredDate=None, license=self.ext_license)
        if self.ext_pin:
            extra.update(paymentType="npay", npayAccountInfos=self.ext_pin, npayKeypadSpeed=1)
        return extra

    def set_clean_interval(self, hours: float):
        self.clean_interval = max(float(hours), 1) * 3600  # 최소 1시간

    # ── 창 데이터 정리 ──────────────────────────────────────────

    def _cleaned(self) -> dict:
        try:
            return json.loads(self.clean_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _mark_cleaned(self, folder: str, when: float):
        data = self._cleaned()
        data[folder] = when
        self.profiles.mkdir(parents=True, exist_ok=True)
        self.clean_file.write_text(json.dumps(data), encoding="utf-8")

    async def maybe_clean(self, window: Window) -> None:
        """정리 주기가 지났으면 이 창의 캐시·쿠키를 지웁니다. (쿠키를 지워도 Task가 다시 로그인합니다)

        처음 보는 창은 지우지 않고 시각만 기록합니다. (갓 로그인한 창을 바로 지워 다시 로그인하게 만들지 않도록)
        """
        folder = window.profile.name
        last = self._cleaned().get(folder)
        if last is None:  # 처음 여는 창 — 지우지 않고 기준 시각만 남깁니다
            self._mark_cleaned(folder, time.time())
            return
        if time.time() - last < self.clean_interval:
            return
        try:
            await window.clear_data(cookies=True)
            self._mark_cleaned(folder, time.time())
            self.log(f"{window.title}: 쌓인 캐시·쿠키를 정리했습니다. (다시 로그인합니다)")
        except Exception as error:
            self.log(f"{window.title}: 데이터 정리 실패 ({type(error).__name__}) {first_line(error)}")

    async def clean_all_now(self) -> None:
        """지금 모두 정리: 열려 있는 계정 창은 바로 지우고, 닫힌 창은 다음에 열 때 지워지게 합니다."""
        data = self._cleaned()
        for key, window in list(self.account_windows.items()):
            if window.is_open and key not in self.busy:
                try:
                    await window.clear_data(cookies=True)
                    data[window.profile.name] = time.time()
                    self.log(f"{window.title}: 캐시·쿠키를 정리했습니다.")
                except Exception as error:
                    self.log(f"{window.title}: 데이터 정리 실패 ({type(error).__name__})")
        # 닫혀 있는 창은 '오래 전에 정리됨'으로 표시해 다음에 열 때 지워지게 합니다
        for site, items in self.accounts.items():
            for account in items:
                folder = acc.profile_name(account["id"], site)
                if (site, account["id"]) not in self.account_windows or not self.account_windows[(site, account["id"])].is_open:
                    data[folder] = 0
        self.profiles.mkdir(parents=True, exist_ok=True)
        self.clean_file.write_text(json.dumps(data), encoding="utf-8")
        self.log("창 데이터 정리를 예약했습니다. 열려 있던 창은 지금, 나머지는 다음 실행 때 정리됩니다.")

    # ── 계정 창 ─────────────────────────────────────────────────

    @staticmethod
    def module(site: str):
        return importlib.import_module(f"sites.{site}")

    @staticmethod
    def name(site: str, user_id: str) -> str:
        return f"[{cfg.site_title(site)}] {user_id}"

    def set_state(self, site: str, user_id: str, state: str):
        self.login_states[(site, user_id)] = state
        self.emit("account", (site, user_id, state))

    def tracker(self, site: str, user_id: str):
        """계정 창에서 주문 완료 페이지가 뜨면 구매 성공을 알립니다. (직접 결제해도 반영됨)"""
        async def read(page):
            try:
                if urlparse(page.url).hostname not in cfg.SITE_HOSTS.get(site, ()):
                    return
                order = self.module(site).order_done(page.url)
                if order is not None:
                    await self.purchased(site, user_id, order)
            except Exception:
                pass  # 읽는 중에 화면이 바뀌거나 창이 닫힌 경우

        return lambda page: page.on("domcontentloaded", read)

    async def purchased(self, site: str, user_id: str, order: str, product: str = "상품"):
        """주문이 완료되면 구매 웹훅으로 알립니다. 같은 주문은 한 번만 보냅니다."""
        key = (site, user_id, order or f"{product}@{datetime.now():%Y%m%d%H%M}")
        if key in self.orders_seen:
            return
        self.orders_seen.add(key)
        number = f" (주문번호 {order})" if order else ""
        self.log(f"{self.name(site, user_id)}: 구매 성공 — {product}{number}")
        self.emit("purchase", (site, user_id, product, order))
        if self.notifier:
            await self.notifier.send_purchase(
                f"🎉 구매 성공: {product}\n사이트: {cfg.site_title(site)} · 계정: {user_id}{number}"
            )

    async def set_accounts(self, accounts: dict[str, list[dict]]):
        """화면에서 계정 목록이 바뀌면 호출합니다. 지운 계정의 창은 닫습니다."""
        self.accounts = {site: [dict(a) for a in items] for site, items in accounts.items()}
        keep = {(site, a["id"]) for site, items in self.accounts.items() for a in items}
        for key in [k for k in self.account_windows if k not in keep]:
            await self.account_windows.pop(key).close()

    def account_window(self, site: str, account: dict) -> Window:
        user_id = account["id"]
        key = (site, user_id)
        if key not in self.account_windows:
            folder = acc.profile_name(user_id, site)
            self.account_windows[key] = Window(
                f"계정 {self.name(site, user_id)}", self.profiles / folder, self.profiles / f"{folder}.session.json",
                self.log,
                on_page=self.tracker(site, user_id),
                extensions=lambda: self.extensions, extra_settings=self.extension_extra,
            )
            self.account_windows[key].stealth = self.stealth
        return self.account_windows[key]

    async def open_extension_settings(self, site: str, account: dict):
        """그 계정의 Chrome 창을 화면에 띄우고 확장 프로그램 설정 화면을 탭으로 엽니다.
        (확장 프로그램 설정은 계정 창마다 따로 저장되고, 다시 켜도 남습니다)"""
        key = (site, account["id"])
        if key in self.busy:
            self.log(f"{self.name(site, account['id'])}: Task가 이 계정 창을 쓰고 있어 열지 않습니다.")
            return
        if not self.extensions:
            self.log("설치할 확장 프로그램이 없습니다. Setting → 확장 프로그램에서 폴더를 추가하세요.")
            return
        window = self.account_window(site, account)
        page = await window.page(await self.driver(), VISIBLE)
        if not window.extension_pages:
            self.log(f"{self.name(site, account['id'])}: 확장 프로그램 설정 화면을 찾지 못했습니다.")
            return
        await page.goto(window.extension_pages[0])
        for extra in window.extension_pages[1:]:
            await (await window.context.new_page()).goto(extra)
        await page.bring_to_front()
        self.log(f"{self.name(site, account['id'])}: 확장 프로그램 설정 창을 열었습니다. 설정한 뒤 창을 닫으세요.")

    # ── 네이버페이 계정 ─────────────────────────────────────────

    def naver_cookies(self) -> list[dict]:
        try:
            return json.loads(self.naver_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def naver_state(self) -> str:
        return "in" if any(c.get("name") == NAVER_AUTH_COOKIE for c in self.naver_cookies()) else "out"

    async def save_naver_cookies(self) -> None:
        context = self.naver_window.context
        if context is None:
            return
        cookies = [c for c in await context.cookies() if c.get("domain", "").lstrip(".").endswith("naver.com")]
        self.profiles.mkdir(parents=True, exist_ok=True)
        temp = self.naver_file.with_suffix(".tmp")
        temp.write_text(json.dumps(cookies), encoding="utf-8")
        temp.replace(self.naver_file)
        self.emit("naver", self.naver_state())

    def naver_tracker(self, page):
        async def read(_page):
            try:
                await self.save_naver_cookies()
            except Exception:
                pass

        page.on("domcontentloaded", read)

    async def naver_login(self):
        """네이버 로그인 창을 화면에 엽니다. (항상 local — 프록시 없음)"""
        page = await self.naver_window.page(await self.driver(), VISIBLE)
        await page.goto(NAVER_LOGIN_URL, wait_until="domcontentloaded")
        await page.bring_to_front()
        self.log("네이버 로그인 창을 열었습니다. 로그인한 뒤 창을 닫아도 됩니다.")

    async def attached_chrome(self):
        """디버깅 포트(127.0.0.1:9222)를 켜고 실행 중인 크롬이 있으면 그 크롬의 창(context)에 연결합니다. 없으면 None.

        크롬 136부터는 보안 때문에 '기본 프로필'로 켠 크롬은 디버깅 포트가 열리지 않습니다.
        그래서 내크롬_연결모드.bat 처럼 --user-data-dir(따로 쓰는 프로필)과 함께 켠 크롬만 연결됩니다.
        포트는 이 PC 안(127.0.0.1)에서만 열립니다."""
        browser = getattr(self, "attached_browser", None)
        if browser is not None and browser.is_connected() and browser.contexts:
            return browser.contexts[0]
        try:
            browser = await (await self.driver()).chromium.connect_over_cdp(MY_CHROME_CDP, timeout=1500)
        except Exception:
            self.attached_browser = None
            return None
        self.attached_browser = browser
        return browser.contexts[0] if browser.contexts else await browser.new_context()

    async def my_context(self):
        """'내 크롬'의 창: 실행 중인 크롬(연결 모드)이 있으면 그것, 없으면 치또치가 띄우는 내 크롬 창. (context, 연결 모드인지)"""
        context = await self.attached_chrome()
        if context is not None:
            return context, True
        return await self.my_window.open(await self.driver(), VISIBLE), False

    async def show_page(self, page, attached: bool):
        """연결 모드면 창 크기는 건드리지 않고 앞으로만 가져옵니다."""
        if attached:
            try:
                await page.bring_to_front()
            except Exception:
                pass
        else:
            await self.my_window.present(page)

    async def open_my_chrome(self):
        """'내 크롬'을 화면에 엽니다. 여기서 쇼핑몰에 직접 로그인해 두면 '내 크롬에서 실행' Task가 그대로 씁니다."""
        context, attached = await self.my_context()
        page = context.pages[0] if context.pages else await context.new_page()
        await self.show_page(page, attached)
        if attached:
            self.log("실행 중인 크롬(연결 모드)에 연결했습니다. '내 크롬에서 실행' Task는 이 크롬에 새 탭을 엽니다.")
        else:
            self.log("내 크롬 창을 열었습니다. 쇼핑몰에 로그인해 두면 '내 크롬에서 실행' Task가 그 로그인을 씁니다.")

    async def naver_logout(self):
        await self.naver_window.close()
        self.naver_file.unlink(missing_ok=True)
        self.emit("naver", "out")
        self.log("네이버페이 계정 연결을 해제했습니다.")

    # ── Task ───────────────────────────────────────────────────

    def running(self, task_id: str) -> bool:
        job = self.tasks.get(task_id)
        return bool(job and not job.done())

    async def start_task(self, task: dict, site: dict, proxy: dict | None = None):
        """Task 하나를 시작합니다. task: 상품 정보 + 'site' 키 / proxy: 이 Task의 프록시 (없으면 local)"""
        if getattr(self.module(task["site"]), "MY_CHROME_ONLY", False) and not task.get("my_chrome"):
            # 로그인에 보안문자가 있는 스토어(CJ온스타일)는 한 번 로그인해 둔 '내 크롬'에서만 돌립니다
            task = {**task, "my_chrome": True}
            self.log(f"[{cfg.site_title(task['site'])}] 로그인 보안문자 때문에 '내 크롬'에서 실행합니다")
        task_id, key = task["id"], (task["site"], task.get("account", ""))
        if task.get("my_chrome"):  # 내 크롬은 창(로그인)이 하나라 같은 스토어 Task는 한 번에 하나만
            key = (task["site"], "@my_chrome")
        if self.running(task_id):
            return
        account = next((a for a in self.accounts.get(task["site"], []) if a["id"] == task.get("account")), None)
        reason = None
        if account is None:
            reason = "계정을 찾을 수 없습니다 — Task를 수정해 계정을 골라 주세요"
        elif key in self.busy:
            reason = ("내 크롬에서 같은 스토어 Task가 이미 실행 중입니다" if task.get("my_chrome")
                      else "같은 계정을 쓰는 다른 Task가 실행 중입니다")
        if reason:
            self.emit("task", (task_id, "decline", reason))
            self.emit("task_end", (task_id, ""))
            return
        self.busy[key] = task_id
        self.tasks[task_id] = asyncio.create_task(self.run_task(task, site, account, proxy))

    async def run_task(self, task: dict, site: dict, account: dict, proxy: dict | None = None):
        task_id, site_key = task["id"], task["site"]
        mine = bool(task.get("my_chrome"))
        window = self.my_window if mine else self.account_window(site_key, account)
        busy_key = (site_key, "@my_chrome") if mine else (site_key, account["id"])
        pages, mode = [], []

        async def show_mine(page):
            await self.show_page(page, bool(mode and mode[0]))

        async def open_page():
            if mine:  # 화면에 보이는 내 크롬(또는 연결 모드 크롬)에 새 탭으로 (프록시·정리 없음)
                context, attached = await self.my_context()
                mode.append(attached)
                page = await new_window_page(context)
                pages.append(page)
                # 이 Task 탭만 이미지·글꼴을 막습니다 (결제 팝업은 새 탭이라 영향 없음, 내 크롬의 다른 탭도 그대로)
                await block_heavy_assets(page)
                return page
            context = await window.open(await self.driver(), OFFSCREEN_MODE, proxy)
            await self.maybe_clean(window)  # 정리 주기가 지났으면 캐시·쿠키를 먼저 지웁니다
            cookies = self.naver_cookies()
            if cookies:
                await context.add_cookies(cookies)  # 정리 뒤 네이버 쿠키를 다시 넣습니다
            await block_heavy_assets(context)
            return await context.new_page()

        async def complete(order):
            await self.purchased(site_key, account["id"], order, task["name"])

        def on_stage(stage, note):
            if stage in ("check", "login") and not note:  # Task 로그인 확인·시도를 Account 화면에도 반영
                self.set_state(site_key, account["id"], "checking")
            elif stage == "monitor":
                self.set_state(site_key, account["id"], "in")
            elif stage == "decline" and note.startswith("로그인"):
                self.set_state(site_key, account["id"], "fail")
            self.emit("task", (task_id, stage, note))

        runner = TaskRunner(
            task, site, account, open_page=open_page,
            reveal=show_mine if mine else window.reveal, show=show_mine if mine else window.present,
            checker=self.module(site_key), notifier=self.notifier, on_stage=on_stage,
            on_found=lambda: self.emit("bell", None), on_complete=complete,
            on_keypad=lambda: self.emit("keypad", None),
        )
        if mine:
            runner.say("내 크롬 창에서 실행합니다 (프록시 없음)")
        else:
            runner.say(f"프록시: {px.mask(proxy)}{' (네이버는 local)' if proxy else ''}")
        try:
            await runner.run()
        except asyncio.CancelledError:
            pass
        finally:
            path = self.save_task_log(task, account["id"], runner)
            self.log(f"Task 종료 [{runner.result}]: {runner.title} → {path.name}")
            try:  # 구매 기록 한 줄 (실패해도 Task 정리는 계속)
                history.record(self.task_logs.parent, history.make_row(task, account["id"], runner, path))
            except Exception as error:
                self.log(f"구매 기록 저장 실패 ({type(error).__name__}): {runner.title}")
            if runner.result == "decline" and ai.on("explain"):
                job = asyncio.create_task(self.explain_decline(runner, path))
                self.background = getattr(self, "background", set())
                self.background.add(job)  # 끝나기 전에 사라지지 않게 잡아 둡니다
                job.add_done_callback(self.background.discard)
            if mine:
                # 내 크롬 창은 닫지 않습니다. 결제까지 가지 못한 탭만 닫고, 결제 화면 탭은 사용자가 닫게 둡니다.
                if runner.result != "complete" and not any("■ Processing order" in line for line in runner.lines):
                    for page in pages:
                        try:
                            await page.close()
                        except Exception:
                            pass
            elif window.offscreen:  # 화면에 띄운 창(키패드)은 사용자가 닫게 둡니다
                await window.close()
            self.busy.pop(busy_key, None)
            self.tasks.pop(task_id, None)
            self.emit("task_end", (task_id, str(path)))

    async def explain_decline(self, runner, path: Path):
        """AI가 Decline 원인을 읽기 쉽게 정리해 디스코드로 보내고 로그 파일 끝에 붙입니다. (실패하면 조용히 건너뜀)"""
        try:
            summary = await ai.explain_decline(runner.lines)
        except Exception as error:
            self.log(f"AI Decline 분석 실패 ({type(error).__name__}): {runner.title}")
            return
        if not summary:
            return
        with path.open("a", encoding="utf-8") as file:
            file.write(f"\n=== AI 분석 ({ai.settings['model']}) ===\n{summary}\n")
        await self.notifier.send(f"🤖 Decline 분석: {runner.title}\n{summary[:1500]}")

    def save_task_log(self, task: dict, user_id: str, runner) -> Path:
        """Task가 끝나면 진행 기록을 logs/tasks/날짜/에 파일로 저장합니다."""
        now = datetime.now()
        folder = self.task_logs / f"{now:%Y-%m-%d}"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{now:%H%M%S}_{task['site']}_{safe_name(user_id)}_{safe_name(task['name'])}_{runner.result}.log"
        path.write_text("\n".join(runner.lines) + "\n", encoding="utf-8")
        return path

    async def stop_task(self, task_id: str):
        job = self.tasks.get(task_id)
        if job and not job.done():
            job.cancel()

    async def stop_all(self):
        for task_id in list(self.tasks):
            await self.stop_task(task_id)

    async def close(self):
        jobs = [job for job in self.tasks.values() if not job.done()]
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        windows = [self.naver_window, *self.account_windows.values()]
        await asyncio.gather(*(w.close() for w in windows), return_exceptions=True)
        if self.playwright:
            await self.playwright.stop()

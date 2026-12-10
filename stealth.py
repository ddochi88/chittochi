"""자동화 흔적 줄이기 (stealth)

봇은 원래부터 '설치된 Chrome + 계정별 프로필'을 써서 일반 Chrome과 거의 같습니다.
여기서는 Playwright가 붙이는 자동화 표시만 지웁니다.

- 실행 옵션: `--enable-automation`(상단 '자동화 소프트웨어가 제어 중' 표시) 빼기,
  `--disable-blink-features=AutomationControlled`(navigator.webdriver = true 끄기)
- 페이지 스크립트: navigator.webdriver를 일반 Chrome처럼 false로, 언어 목록·알림 권한 불일치 정리
- 화면 없는(헤드리스) 창: User-Agent의 'HeadlessChrome'을 'Chrome'으로 바꿈

보안문자(CAPTCHA)를 풀거나 우회하지는 않습니다. 보안문자가 뜨면 기존처럼 창을 띄워 직접 해결합니다.
Setting(Streamlit 화면의 사이드바)에서 끌 수 있습니다. (config.json의 "stealth")
"""

import re

LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled"]
IGNORE_DEFAULT_ARGS = ["--enable-automation"]
LOCALE, TIMEZONE = "ko-KR", "Asia/Seoul"
LANGUAGES = ["ko-KR", "ko", "en-US", "en"]

# 모든 프레임에서 페이지 스크립트보다 먼저 실행됩니다. (네이버페이 키패드·확장 프로그램 동작에는 손대지 않음)
INIT_SCRIPT = r"""
(() => {
  const define = (obj, key, getter) => {
    try { Object.defineProperty(obj, key, {get: getter, configurable: true}); } catch (e) {}
  };
  // 일반 Chrome은 navigator.webdriver 가 false 입니다
  define(Navigator.prototype, 'webdriver', () => false);
  // 언어 목록이 비어 있거나 영어만 있으면 한국어 Chrome과 맞춥니다
  try {
    if (!navigator.languages || navigator.languages.length === 0 || navigator.languages.length < 2) {
      define(Navigator.prototype, 'languages', () => __LANGUAGES__);
    }
  } catch (e) {}
  // 헤드리스에서 Notification.permission 과 permissions.query 결과가 어긋나는 것을 맞춥니다
  try {
    const query = navigator.permissions && navigator.permissions.query;
    if (query) {
      navigator.permissions.query = function (params) {
        if (params && params.name === 'notifications' && typeof Notification !== 'undefined') {
          return Promise.resolve({state: Notification.permission, onchange: null});
        }
        return query.call(this, params);
      };
    }
  } catch (e) {}
})();
""".replace("__LANGUAGES__", str(LANGUAGES).replace("'", '"'))


def launch_options(enabled: bool, args: list[str], ignore: list[str]) -> tuple[list[str], list[str], dict]:
    """(실행 옵션, 뺄 기본 옵션, 추가 설정)을 돌려줍니다. 꺼져 있으면 받은 그대로."""
    if not enabled:
        return list(args), list(ignore), {}
    merged = list(args) + [a for a in LAUNCH_ARGS if a not in args]
    dropped = list(ignore) + [a for a in IGNORE_DEFAULT_ARGS if a not in ignore]
    return merged, dropped, {"locale": LOCALE, "timezone_id": TIMEZONE}


def clean_user_agent(user_agent: str) -> str:
    """'HeadlessChrome/131.0…' → 'Chrome/131.0…'"""
    return re.sub(r"HeadlessChrome/", "Chrome/", user_agent or "")


async def apply(context, headless: bool = False, log=None) -> None:
    """창(컨텍스트)에 stealth 스크립트를 넣습니다. 이미 열린 탭은 다음 페이지 이동부터 적용됩니다."""
    await context.add_init_script(INIT_SCRIPT)
    if not headless:
        return
    try:
        page = context.pages[0] if context.pages else await context.new_page()
        user_agent = await page.evaluate("navigator.userAgent")
        fixed = clean_user_agent(user_agent)
        if fixed != user_agent:
            # 모든 요청 헤더의 User-Agent를 바꿉니다 (JS의 navigator.userAgent도 함께 바뀜)
            await context.set_extra_http_headers({"User-Agent": fixed})
            await context.add_init_script(
                "(() => { try { Object.defineProperty(Navigator.prototype, 'userAgent',"
                f" {{get: () => {fixed!r}, configurable: true}}); }} catch (e) {{}} }})();")
    except Exception as error:
        if log:
            log(f"stealth: User-Agent 정리 실패 ({type(error).__name__})")

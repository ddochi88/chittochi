import asyncio

import stealth


def test_launch_options_on_adds_flags_and_keeps_given():
    args, ignore, extra = stealth.launch_options(True, ["--a"], ["--disable-extensions"])
    assert args == ["--a", "--disable-blink-features=AutomationControlled"]
    assert ignore == ["--disable-extensions", "--enable-automation"]
    assert extra == {"locale": "ko-KR", "timezone_id": "Asia/Seoul"}


def test_launch_options_off_changes_nothing():
    assert stealth.launch_options(False, ["--a"], ["--disable-extensions"]) == (["--a"], ["--disable-extensions"], {})


def test_launch_options_no_duplicates():
    args, ignore, _ = stealth.launch_options(True, stealth.LAUNCH_ARGS, stealth.IGNORE_DEFAULT_ARGS)
    assert args == stealth.LAUNCH_ARGS and ignore == stealth.IGNORE_DEFAULT_ARGS


def test_clean_user_agent():
    ua = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/131.0.0.0 Safari/537.36"
    assert "HeadlessChrome" not in stealth.clean_user_agent(ua)
    assert "Chrome/131.0.0.0" in stealth.clean_user_agent(ua)


class FakePage:
    async def evaluate(self, _js):
        return "Mozilla/5.0 HeadlessChrome/131.0.0.0 Safari/537.36"


class FakeContext:
    def __init__(self):
        self.scripts, self.headers, self.pages = [], None, [FakePage()]

    async def add_init_script(self, script):
        self.scripts.append(script)

    async def set_extra_http_headers(self, headers):
        self.headers = headers


def test_apply_headful_only_adds_script():
    context = FakeContext()
    asyncio.run(stealth.apply(context, headless=False))
    assert context.scripts == [stealth.INIT_SCRIPT] and context.headers is None


def test_apply_headless_fixes_user_agent():
    context = FakeContext()
    asyncio.run(stealth.apply(context, headless=True))
    assert context.headers == {"User-Agent": "Mozilla/5.0 Chrome/131.0.0.0 Safari/537.36"}
    assert len(context.scripts) == 2 and "Chrome/131.0.0.0" in context.scripts[1]

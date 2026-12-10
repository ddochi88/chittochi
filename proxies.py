"""프록시 목록 읽기·확인

입력 형식 (한 줄에 하나): host:port  또는  host:port:아이디:비밀번호
Task에 프록시를 지정하면 그 Task의 계정 창 전체가 프록시를 쓰지만,
네이버(네이버페이·네이버 로그인) 주소는 본인인증이 뜨지 않도록 항상 프록시 없이(local) 접속합니다.
"""

import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import config as cfg

FILE = "proxies.json"  # 프록시 아이디·비밀번호가 들어 있어 config.json과 따로 둡니다 — 공유하지 마세요

# 프록시를 거치지 않을 주소 — 네이버페이 진입부터는 항상 local
NAVER_BYPASS = ".naver.com, naver.com, .pstatic.net, .naver.net, .navercorp.com"
TEST_URL = "https://playshop.co.kr/"
TEST_TIMEOUT_S = 10


def parse_lines(text: str) -> tuple[list[dict], list[str]]:
    """(프록시 목록, 잘못된 줄)"""
    proxies, bad = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "://" in line:  # http://host:port 처럼 붙여넣은 경우
            line = line.split("://", 1)[1]
        parts = line.split(":")
        if len(parts) not in (2, 4) or not parts[0] or not parts[1].isdigit():
            bad.append(raw.strip())
            continue
        item = {"id": uuid.uuid4().hex[:8], "host": parts[0], "port": int(parts[1])}
        if len(parts) == 4:
            item["username"], item["password"] = parts[2], parts[3]
        proxies.append(item)
    return proxies, bad


def load(base: Path) -> list[dict]:
    data = cfg.read_json(base / FILE, [])
    return [p for p in data if isinstance(p, dict) and p.get("id") and p.get("host") and p.get("port")]


def save(base: Path, items: list[dict]) -> None:
    cfg.write_json(base / FILE, items)


def find(items: list[dict], proxy_id: str | None) -> dict | None:
    return next((p for p in items if p["id"] == proxy_id), None) if proxy_id else None


def address(proxy: dict) -> str:
    return f"{proxy['host']}:{proxy['port']}"


def mask(proxy: dict | None) -> str:
    """Task 표에 보일 짧은 표시: 프록시가 없으면 local, 있으면 앞 3자리만"""
    if not proxy:
        return "local"
    return f"{proxy['host'][:3]}•••"


def to_playwright(proxy: dict | None) -> dict | None:
    """Chrome 실행 설정. 네이버 주소는 프록시를 거치지 않습니다."""
    if not proxy:
        return None
    settings = {"server": f"http://{address(proxy)}", "bypass": NAVER_BYPASS}
    if proxy.get("username"):
        settings["username"] = proxy["username"]
        settings["password"] = proxy.get("password", "")
    return settings


def check(proxy: dict, url: str = TEST_URL, timeout: float = TEST_TIMEOUT_S) -> tuple[bool, str]:
    """프록시로 쇼핑몰에 접속해 봅니다. (성공 여부, '123ms' 또는 오류 종류)"""
    auth = f"{proxy['username']}:{proxy.get('password', '')}@" if proxy.get("username") else ""
    server = f"http://{auth}{address(proxy)}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": server, "https": server}))
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    started = time.perf_counter()
    try:
        opener.open(request, timeout=timeout).close()
    except urllib.error.HTTPError as error:  # 접속은 됐지만 응답 코드가 오류
        if error.code in (403, 407, 429):
            return False, f"HTTP {error.code}"
    except Exception as error:
        return False, type(error).__name__
    return True, f"{(time.perf_counter() - started) * 1000:.0f}ms"

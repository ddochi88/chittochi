"""설정(config.json)과 알림 비밀값(secrets.json) 읽기·저장, 입력값 확인"""

import copy
import json
from pathlib import Path
from urllib.parse import urlparse

APP_NAME = "치또치"
APP_VERSION = "v" + (Path(__file__).parent / "VERSION").read_text(encoding="utf-8").strip()  # VERSION 파일이 기준 (깃허브 업데이트도 이걸 봄)
MIN_INTERVAL = 30  # 최소 확인 주기(초). 더 짧으면 403/429(접속 거부·제한) 위험 — README의 "최소 30초"와 맞춤
MAX_TASKS = 10  # 사이트를 통틀어 만들 수 있는 Task 수 (독립 Chrome 창 10개와 맞춤)
DEFAULT_CLEAN_HOURS = 24  # 창 데이터(캐시·쿠키) 정리 주기
# 지원 사이트 목록. 사이트를 추가할 때는 여기와 sites/<키>.py, config.json의 sites에 넣습니다.
SITES = {
    "playshop": {"title": "PlayShop", "domain": "playshop.co.kr", "hosts": ("playshop.co.kr", "www.playshop.co.kr")},
    "tune": {"title": "Tune", "domain": "tune.kr", "hosts": ("tune.kr", "www.tune.kr")},
    "kasina": {"title": "Kasina", "domain": "kasina.co.kr", "hosts": ("www.kasina.co.kr", "kasina.co.kr")},
    # 무신사는 2025-10부터 네이버페이를 받지 않아 무신사페이로 결제합니다. 상품번호(goodsNo)만 넣어도 됩니다.
    "musinsa": {"title": "무신사", "domain": "musinsa.com", "hosts": ("www.musinsa.com", "musinsa.com"),
                "payment": "무신사페이", "product_url": "https://www.musinsa.com/products/{}"},
    # KREAM은 자체 결제 화면이라 봇은 주문/결제 화면까지 가고, 결제는 직접 누릅니다. 상품번호만 넣어도 됩니다.
    "kream": {"title": "KREAM", "domain": "kream.co.kr", "hosts": ("kream.co.kr", "www.kream.co.kr"),
              "payment": "KREAM 결제 (직접)", "product_url": "https://kream.co.kr/products/{}"},
    # CJ온스타일: item.cjonstyle.com 링크는 display.cjonstyle.com 으로 넘어갑니다. 상품번호만 넣어도 됩니다.
    "cjonstyle": {"title": "CJ온스타일", "domain": "cjonstyle.com",
                  "hosts": ("item.cjonstyle.com", "display.cjonstyle.com", "www.cjonstyle.com", "cjonstyle.com"),
                  "payment": "CJ온스타일 결제", "product_url": "https://display.cjonstyle.com/p/item/{}"},
}
SITE_HOSTS = {key: site["hosts"] for key, site in SITES.items()}
SECRET_KEYS = ("monitor_webhook", "purchase_webhook", "extension_license", "npay_pin", "github_repo", "github_token")
DEFAULT_CONFIG = {
    "sites": {"playshop": {"enabled": True, "interval_seconds": 30, "products": []}},
}


def read_json(path: Path, default):
    if not path.exists():
        return copy.deepcopy(default)
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data) -> None:
    """쓰는 도중 꺼져도 파일이 깨지지 않도록 임시 파일에 쓴 뒤 바꿉니다."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def load_config(path: Path) -> dict:
    data = read_json(path, DEFAULT_CONFIG)
    for old in ("watch_windows", "discord_user_id"):  # 예전 버전 설정 (감시 창 수, 디스코드 멘션 ID)
        data.pop(old, None)
    data.setdefault("groups", [])  # Task 그룹 이름 목록
    data.setdefault("auto_update", True)
    data.setdefault("ai", {})  # 무료 로컬 AI(Ollama) 연결 설정 — ai.DEFAULTS 참고  # 켤 때 깃허브에서 새 버전 확인·적용
    data.setdefault("extensions", [])  # 봇의 모든 Chrome 창에 설치할 확장 프로그램 폴더
    data.setdefault("clean_interval_hours", DEFAULT_CLEAN_HOURS)  # 창 데이터 정리 주기
    data.setdefault("stealth", True)  # 자동화 흔적 줄이기 (stealth.py)
    data.setdefault("ui_theme", "dark_mint")  # 화면 테마 (ui_common.THEMES)
    sites = data.setdefault("sites", {})
    for key in SITES:  # 새로 지원하게 된 사이트는 빈 목록으로 추가
        sites.setdefault(key, copy.deepcopy(DEFAULT_CONFIG["sites"]["playshop"]))
    return data


def load_secrets(base: Path) -> dict:
    """감시·구매 웹훅을 읽습니다.

    예전 버전의 디스코드 웹훅(secrets.json의 discord_webhook, 또는 restock의 webhook.txt)은
    Task 웹훅으로 이어 씁니다. 텔레그램 설정은 더 쓰지 않습니다.
    """
    path = base / "secrets.json"
    data = read_json(path, {})
    legacy = base / "webhook.txt"
    if not data.get("monitor_webhook"):
        if data.get("discord_webhook"):
            data["monitor_webhook"] = data["discord_webhook"]
        elif not path.exists() and legacy.exists():
            data["monitor_webhook"] = legacy.read_text(encoding="utf-8-sig")
    return {key: str(data.get(key, "")).strip() for key in SECRET_KEYS}


def save_secrets(base: Path, secrets: dict) -> None:
    """준 키만 바꾸고 나머지(웹훅·활성화 키·PIN)는 그대로 둡니다."""
    current = read_json(base / "secrets.json", {})
    merged = {key: str(secrets.get(key, current.get(key, "")) or "").strip() for key in SECRET_KEYS}
    write_json(base / "secrets.json", merged)


def clamp_interval(seconds) -> int:
    """숫자가 아니면 ValueError, 최소 주기보다 짧으면 최소 주기로 맞춥니다."""
    return max(int(seconds), MIN_INTERVAL)


def interval_for(site: dict, product: dict) -> int:
    """상품별 주기가 있으면 그것을, 없으면 사이트 기본 주기를 씁니다."""
    return clamp_interval(product.get("interval_seconds") or site["interval_seconds"])


def is_product_url(site_key: str, url: str) -> bool:
    parts = urlparse(url)
    return parts.scheme == "https" and parts.hostname in SITE_HOSTS.get(site_key, ())


def site_for(url: str) -> str | None:
    """주소가 어느 사이트 것인지 돌려줍니다. 모르는 주소면 None."""
    host = urlparse(url).hostname
    return next((key for key, hosts in SITE_HOSTS.items() if host in hosts), None)


def payment_of(key: str) -> str:
    """이 스토어의 결제수단 이름. 따로 없으면 네이버페이."""
    return SITES.get(key, {}).get("payment", "네이버페이")


def normalize_product(site_key: str, text: str) -> str:
    """상품번호만 넣으면 그 스토어의 상품 주소로 바꿉니다. (예: 무신사 7328239)"""
    text = (text or "").strip()
    template = SITES.get(site_key, {}).get("product_url")
    if template and text.isdigit():
        return template.format(text)
    return text


def site_title(key: str) -> str:
    return SITES.get(key, {}).get("title", key)

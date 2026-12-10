"""사이트별 계정(아이디:비밀번호) 읽기·저장

accounts.json = {"playshop": [{"id": ..., "password": ...}, ...], "다른사이트": [...]}
비밀번호가 그대로 저장됩니다. 절대 다른 사람에게 보내지 마세요.
"""

import hashlib
import re
from pathlib import Path

import config as cfg

FILE = "accounts.json"
MAX_ACCOUNTS = 10  # 사이트마다


def parse_lines(text: str) -> tuple[list[dict], list[str]]:
    """'아이디:비밀번호' 줄들을 읽습니다. 비밀번호에 ':'가 있어도 첫 ':'로만 나눕니다.

    (계정 목록, 잘못된 줄 목록)을 돌려줍니다.
    """
    accounts, bad = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        user, sep, password = line.partition(":")
        user = user.strip()
        if not sep or not user or not password:
            bad.append(line)
            continue
        accounts.append({"id": user, "password": password})
    return accounts, bad


def merge(current: list[dict], new: list[dict]) -> list[dict]:
    """같은 아이디는 새 비밀번호로 바꾸고(이름은 유지), 새 아이디는 뒤에 붙입니다."""
    result = [dict(a) for a in current]
    index = {a["id"]: i for i, a in enumerate(result)}
    for account in new:
        if account["id"] in index:
            result[index[account["id"]]]["password"] = account["password"]
        else:
            index[account["id"]] = len(result)
            result.append(dict(account))
    return result


def clean(items) -> list[dict]:
    """id·password는 꼭 있어야 하고, name(사용자가 붙인 이름)은 있으면 남깁니다."""
    result = []
    for a in items:
        if isinstance(a, dict) and a.get("id") and a.get("password"):
            item = {"id": str(a["id"]), "password": str(a["password"])}
            if str(a.get("name", "")).strip():
                item["name"] = str(a["name"]).strip()
            result.append(item)
    return result


def display_name(account: dict | None, fallback: str = "") -> str:
    """Task 표 등에 보일 계정 이름. 이름이 없으면 아이디."""
    if not account:
        return fallback
    return account.get("name") or account["id"]


def load(base: Path) -> dict[str, list[dict]]:
    """사이트별 계정 목록. 지원 사이트는 계정이 없어도 빈 목록으로 들어 있습니다."""
    data = cfg.read_json(base / FILE, {})
    if isinstance(data, list):  # 예전 형식(사이트 구분 없음)은 PlayShop 계정이었습니다
        data = {"playshop": data}
    result = {key: [] for key in cfg.SITES}
    for key, items in data.items():
        if isinstance(items, list):
            result[key] = clean(items)
    return result


def save(base: Path, accounts: dict[str, list[dict]]) -> None:
    cfg.write_json(base / FILE, {key: clean(items) for key, items in accounts.items()})


def profile_name(user_id: str, site: str = "playshop") -> str:
    """계정별 Chrome 프로필 폴더 이름. 아이디가 달라지면 폴더도 달라집니다.
    (PlayShop은 예전 폴더 이름을 그대로 써서 로그인 상태가 이어집니다)"""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", user_id)[:30]
    digest = hashlib.sha1(user_id.encode("utf-8")).hexdigest()[:6]
    prefix = "" if site == "playshop" else f"{site}_"
    return f"{prefix}account_{safe}_{digest}"

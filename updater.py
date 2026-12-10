"""치또치 깃허브 자동 업데이트

깃허브 저장소의 VERSION이 지금보다 높으면 저장소 코드를 zip으로 받아 프로그램 파일만 바꿉니다.
사용자 데이터(Task·계정·프록시·웹훅·로그인 정보·로그·가상환경)는 그대로 두고,
바꾸기 전 프로그램 파일은 _backup/v지금버전/ 에 보관합니다.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
# 업데이트해도 건드리지 않는 것 (사용자 데이터·환경)
KEEP = {
    "config.json", "secrets.json", "accounts.json", "proxies.json", "profiles", "logs", "_backup", ".venv",
    ".git", "last_error.log", "webhook.txt", "chrome_profile", "session.json", "__pycache__",
}
API = os.environ.get("CHITTOCHI_GH_API", "https://api.github.com") + "/repos/{repo}"  # 테스트 때만 바꿈
REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
_cache = {"at": 0.0, "key": None, "data": None}


def parse_ver(text) -> tuple[int, int, int]:
    match = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in match.groups()) if match else (0, 0, 0)


def current_version(base: Path = BASE) -> str:
    path = base / "VERSION"
    return path.read_text(encoding="utf-8").strip() if path.exists() else "0.0.0"


def clean_repo(text: str) -> str:
    """'https://github.com/a/b(.git)' 이나 'a/b' 를 'a/b' 로. 이상하면 ValueError."""
    repo = (text or "").strip().removeprefix("https://").removeprefix("github.com/").removesuffix(".git").strip("/")
    if not REPO_RE.match(repo):
        raise ValueError("저장소는 '아이디/저장소이름' 형식으로 넣어 주세요. (예: ddochi88/chittochi)")
    return repo


def latest_notes(changelog: str) -> str:
    """CHANGELOG.md 맨 위 '## ' 항목 하나."""
    parts = re.split(r"(?m)^## ", changelog or "")
    return "## " + parts[1].strip() if len(parts) > 1 else ""


def _gh(url, token, accept="application/vnd.github.raw", timeout=15) -> bytes:
    headers = {"Accept": accept, "User-Agent": "chittochi-updater", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as response:
        return response.read()


def remote_latest(repo, token, branch="main", max_age=600, force=False) -> dict:
    """저장소의 VERSION 과 최신 변경 내용. 너무 자주 묻지 않도록 10분 동안 기억합니다."""
    key = (repo, bool(token), branch)
    if not force and _cache["key"] == key and time.time() - _cache["at"] < max_age:
        return _cache["data"]
    base = API.format(repo=repo)
    version = _gh(f"{base}/contents/VERSION?ref={branch}", token).decode().strip()
    try:
        notes = latest_notes(_gh(f"{base}/contents/CHANGELOG.md?ref={branch}", token).decode("utf-8", "ignore"))
    except Exception:
        notes = ""
    data = {"version": version, "notes": notes}
    _cache.update(at=time.time(), key=key, data=data)
    return data


def error_text(error) -> str:
    code = getattr(error, "code", None)
    if code in (401, 403):
        return "깃허브 토큰이 틀렸거나 권한이 없어요. Setting에서 다시 넣어 주세요."
    if code == 404:
        return "저장소를 찾지 못했어요. 저장소 이름과 토큰의 저장소 권한을 확인해 주세요."
    if isinstance(error, ValueError):
        return str(error)
    return f"깃허브에 연결하지 못했어요 ({type(error).__name__})."


def _root_in_zip(names: list[str]) -> str:
    """zip 안의 프로그램 폴더 위치. 맨 위, 'storeshop/', 깃허브가 만든 'ddochi88-chittochi-abc123/' 모두 지원."""
    for name in names:
        if name.startswith("/") or ".." in Path(name).parts or ":" in name:
            raise ValueError("올바르지 않은 업데이트 파일입니다.")
    for prefix in [""] + sorted({n.split("/")[0] + "/" for n in names if "/" in n}):
        if f"{prefix}ui.py" in names and f"{prefix}VERSION" in names:
            return prefix
    raise ValueError("치또치 업데이트 파일이 아닙니다 (ui.py / VERSION 없음).")


def apply(zip_path, base: Path = BASE) -> tuple[str, str]:
    """zip을 적용합니다. (이전 버전, 새 버전)을 돌려줍니다."""
    old = current_version(base)
    with zipfile.ZipFile(zip_path) as archive, tempfile.TemporaryDirectory() as tmp:
        root = _root_in_zip(archive.namelist())
        new = archive.read(root + "VERSION").decode().strip()
        if parse_ver(new) <= parse_ver(old):
            raise ValueError(f"지금 버전(v{old})보다 높은 버전이 아닙니다 (v{new}).")
        archive.extractall(tmp)
        source = Path(tmp) / root if root else Path(tmp)

        backup = base / "_backup" / f"v{old}"
        shutil.rmtree(backup, ignore_errors=True)
        backup.mkdir(parents=True, exist_ok=True)
        for item in base.iterdir():
            if item.name in KEEP:
                continue
            (shutil.copytree if item.is_dir() else shutil.copy2)(item, backup / item.name)

        for item in source.iterdir():
            if item.name in KEEP:
                continue
            dest = base / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
            elif not (dest.is_file() and dest.read_bytes() == item.read_bytes()):
                shutil.copy2(item, dest)
    return old, new


def apply_remote(repo, token, branch="main", base: Path = BASE) -> tuple[str, str]:
    """깃허브에서 최신 코드를 받아 적용합니다."""
    data = _gh(f"{API.format(repo=repo)}/zipball/{branch}", token, accept="application/vnd.github+json", timeout=120)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "update.zip"
        path.write_bytes(data)
        result = apply(path, base)
    _cache.update(at=0.0, key=None, data=None)
    return result

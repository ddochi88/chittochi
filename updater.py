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


# 새 버전에 없으면 지우는 프로그램 파일 (이전 버전에서 없앤 모듈이 남아 import되는 것을 막음).
# 사용자가 넣어 둔 다른 파일은 건드리지 않도록 파이썬 파일만 정리합니다. 지운 파일도 _backup에 남습니다.
PRUNE_SUFFIXES = {".py"}


def _program_items(base: Path):
    return [item for item in base.iterdir() if item.name not in KEEP]


def _backup_program(base: Path, version: str) -> Path:
    """지금 프로그램 파일을 _backup/v버전/ 에 복사합니다."""
    backup = base / "_backup" / f"v{version}"
    shutil.rmtree(backup, ignore_errors=True)
    backup.mkdir(parents=True, exist_ok=True)
    for item in _program_items(base):
        (shutil.copytree if item.is_dir() else shutil.copy2)(item, backup / item.name)
    return backup


def _install(source: Path, base: Path) -> None:
    """source의 프로그램 파일로 base를 바꿉니다. source에 없는 .py 파일은 지웁니다."""
    for item in source.iterdir():
        if item.name in KEEP:
            continue
        dest = base / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        elif not (dest.is_file() and dest.read_bytes() == item.read_bytes()):
            shutil.copy2(item, dest)
    for path in stale_files(source, base):
        path.unlink()


def stale_files(source: Path, base: Path) -> list[Path]:
    """base에는 있지만 source(새 프로그램)에는 없는 .py 파일. KEEP 폴더(.venv·profiles 등)는 보지 않습니다."""
    stale = []
    for path in base.rglob("*"):
        rel = path.relative_to(base)
        if rel.parts[0] in KEEP or "__pycache__" in rel.parts or not path.is_file():
            continue
        if path.suffix in PRUNE_SUFFIXES and not (source / rel).exists():
            stale.append(path)
    return sorted(stale)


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
        _backup_program(base, old)
        _install(source, base)
    return old, new


def backups(base: Path = BASE) -> list[str]:
    """되돌릴 수 있는 이전 버전 목록 (높은 버전부터). 지금 버전과 같은 것은 빼고, VERSION이 있는 것만."""
    folder = base / "_backup"
    if not folder.is_dir():
        return []
    now = current_version(base)
    found = [item.name[1:] for item in folder.iterdir()
             if item.is_dir() and item.name.startswith("v") and (item / "VERSION").is_file() and (item / "ui.py").is_file()]
    return sorted((v for v in found if v != now), key=parse_ver, reverse=True)


def rollback(version: str | None = None, base: Path = BASE) -> tuple[str, str]:
    """_backup/v버전/ 의 프로그램으로 되돌립니다 (기본: 가장 최근 백업). (지금 버전, 되돌린 버전)을 돌려줍니다.
    지금 버전도 _backup에 남기므로 다시 앞으로 갈 수 있습니다. 사용자 데이터는 건드리지 않습니다."""
    choices = backups(base)
    if not choices:
        raise ValueError("되돌릴 이전 버전이 없습니다 (_backup 폴더가 비어 있음).")
    version = version or choices[0]
    if version not in choices:
        raise ValueError(f"_backup 에 v{version} 이 없습니다.")
    now = current_version(base)
    with tempfile.TemporaryDirectory() as tmp:
        # 백업 폴더를 먼저 따로 복사해 둡니다 (지금 버전 백업이 같은 이름을 덮어써도 안전하게)
        source = Path(tmp) / "restore"
        shutil.copytree(base / "_backup" / f"v{version}", source)
        _backup_program(base, now)
        _install(source, base)
    return now, current_version(base)


def apply_remote(repo, token, branch="main", base: Path = BASE) -> tuple[str, str]:
    """깃허브에서 최신 코드를 받아 적용합니다."""
    data = _gh(f"{API.format(repo=repo)}/zipball/{branch}", token, accept="application/vnd.github+json", timeout=120)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "update.zip"
        path.write_bytes(data)
        result = apply(path, base)
    _cache.update(at=0.0, key=None, data=None)
    return result

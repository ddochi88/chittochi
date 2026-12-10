import zipfile

import pytest

import updater


def make_zip(path, files, prefix="ddochi88-chittochi-abc123/"):
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(prefix + name, text)
    return path


@pytest.fixture
def install(tmp_path):
    base = tmp_path / "bot"
    base.mkdir()
    (base / "VERSION").write_text("2.1.0")
    (base / "ui.py").write_text("old ui")
    (base / "config.json").write_text('{"mine": 1}')
    (base / "accounts.json").write_text("secret accounts")
    (base / "profiles").mkdir()
    (base / "profiles" / "cookie").write_text("login")
    return base


def test_apply_replaces_program_keeps_data(tmp_path, install):
    package = make_zip(tmp_path / "u.zip", {
        "VERSION": "2.2.0", "ui.py": "new ui", "sites/new.py": "x",
        "config.json": '{"theirs": 1}', "accounts.json": "should not land",
    })
    assert updater.apply(package, install) == ("2.1.0", "2.2.0")
    assert (install / "ui.py").read_text() == "new ui"
    assert (install / "sites" / "new.py").exists()
    assert (install / "VERSION").read_text() == "2.2.0"
    assert (install / "config.json").read_text() == '{"mine": 1}'
    assert (install / "accounts.json").read_text() == "secret accounts"
    assert (install / "profiles" / "cookie").read_text() == "login"
    assert (install / "_backup" / "v2.1.0" / "ui.py").read_text() == "old ui"
    assert not (install / "_backup" / "v2.1.0" / "accounts.json").exists()


def test_apply_refuses_same_or_older(tmp_path, install):
    package = make_zip(tmp_path / "u.zip", {"VERSION": "2.1.0", "ui.py": "same"})
    with pytest.raises(ValueError):
        updater.apply(package, install)
    assert (install / "ui.py").read_text() == "old ui"


def test_apply_refuses_unsafe_or_foreign_zip(tmp_path, install):
    with pytest.raises(ValueError):
        updater.apply(make_zip(tmp_path / "a.zip", {"../evil.py": "x", "VERSION": "9.0.0", "ui.py": ""}), install)
    with pytest.raises(ValueError):
        updater.apply(make_zip(tmp_path / "b.zip", {"VERSION": "9.0.0", "app.py": ""}), install)


def test_versions_and_repo_names():
    assert updater.parse_ver("v2.10.1") > updater.parse_ver("2.9.9")
    assert updater.clean_repo("https://github.com/ddochi88/chittochi.git") == "ddochi88/chittochi"
    assert updater.clean_repo(" ddochi88/chittochi ") == "ddochi88/chittochi"
    with pytest.raises(ValueError):
        updater.clean_repo("치또치")
    assert updater.latest_notes("# 변경\n\n## 2.1.0\n- a\n\n## 2.0.0\n- b") == "## 2.1.0\n- a"


def test_apply_removes_python_files_dropped_from_new_version(tmp_path, install):
    (install / "sites").mkdir()
    (install / "sites" / "gone.py").write_text("old site")
    (install / "notes.txt").write_text("user note")
    (install / ".venv").mkdir()
    (install / ".venv" / "lib.py").write_text("venv")
    package = make_zip(tmp_path / "u.zip", {"VERSION": "2.2.0", "ui.py": "new ui", "sites/kept.py": "k"})
    updater.apply(package, install)
    assert not (install / "sites" / "gone.py").exists()
    assert (install / "sites" / "kept.py").exists()
    assert (install / "notes.txt").read_text() == "user note"  # .py가 아닌 사용자 파일은 그대로
    assert (install / ".venv" / "lib.py").exists()  # KEEP 폴더는 보지 않음
    assert (install / "_backup" / "v2.1.0" / "sites" / "gone.py").read_text() == "old site"


def test_rollback_restores_previous_and_keeps_data(tmp_path, install):
    (install / "old_only.py").write_text("old module")
    updater.apply(make_zip(tmp_path / "u.zip", {"VERSION": "2.2.0", "ui.py": "new ui", "new_only.py": "n"}), install)
    assert not (install / "old_only.py").exists()
    assert updater.backups(install) == ["2.1.0"]

    assert updater.rollback(base=install) == ("2.2.0", "2.1.0")
    assert (install / "ui.py").read_text() == "old ui"
    assert (install / "old_only.py").read_text() == "old module"
    assert not (install / "new_only.py").exists()
    assert (install / "config.json").read_text() == '{"mine": 1}'
    assert (install / "profiles" / "cookie").read_text() == "login"
    # 되돌리기 전 버전도 백업되어 다시 앞으로 갈 수 있음
    assert updater.backups(install) == ["2.2.0"]
    assert (install / "_backup" / "v2.2.0" / "ui.py").read_text() == "new ui"


def test_rollback_without_backup_or_unknown_version(install):
    with pytest.raises(ValueError):
        updater.rollback(base=install)
    (install / "_backup" / "v1.0.0").mkdir(parents=True)
    (install / "_backup" / "v1.0.0" / "VERSION").write_text("1.0.0")
    (install / "_backup" / "v1.0.0" / "ui.py").write_text("ui 1")
    with pytest.raises(ValueError):
        updater.rollback("0.9.0", base=install)
    assert updater.rollback("1.0.0", base=install) == ("2.1.0", "1.0.0")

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

import pytest

import accounts as acc
import config as cfg


def test_parse_lines_splits_on_first_colon():
    found, bad = acc.parse_lines(" user1:pass1 \n\nuser2:pa:ss:2\n")
    assert found == [{"id": "user1", "password": "pass1"}, {"id": "user2", "password": "pa:ss:2"}]
    assert bad == []


@pytest.mark.parametrize("line", ["nocolon", ":pw", "id:", "  :  "])
def test_parse_lines_reports_bad_lines(line):
    found, bad = acc.parse_lines(line)
    assert found == [] and bad == [line.strip()]


def test_merge_updates_password_and_appends():
    current = [{"id": "a", "password": "1"}, {"id": "b", "password": "2"}]
    merged = acc.merge(current, [{"id": "b", "password": "new"}, {"id": "c", "password": "3"}])
    assert merged == [{"id": "a", "password": "1"}, {"id": "b", "password": "new"}, {"id": "c", "password": "3"}]
    assert current[1]["password"] == "2"  # 원본은 바뀌지 않음


def test_save_and_load_roundtrip_by_site(tmp_path):
    data = {"playshop": [{"id": "한글아이디", "password": "p:w"}], "othershop": [{"id": "b", "password": "1"}]}
    acc.save(tmp_path, data)
    assert acc.load(tmp_path) == {**data, "tune": [], "kasina": [], "musinsa": [], "kream": [], "cjonstyle": []}


def test_load_missing_gives_empty_list_per_site(tmp_path):
    assert acc.load(tmp_path) == {key: [] for key in cfg.SITES}


def test_old_list_format_becomes_playshop(tmp_path):
    cfg.write_json(tmp_path / acc.FILE, [{"id": "a"}, {"id": "b", "password": "x"}, "junk"])
    assert acc.load(tmp_path)["playshop"] == [{"id": "b", "password": "x"}]


def test_profile_name_is_safe_and_unique():
    a, b = acc.profile_name("user/one"), acc.profile_name("user_one")
    assert a != b
    assert all(ch.isalnum() or ch in "_.-" for ch in a)


def test_profile_name_keeps_playshop_folder_and_separates_other_sites():
    assert acc.profile_name("id1").startswith("account_")  # 예전 PlayShop 폴더 그대로
    assert acc.profile_name("id1", "othershop").startswith("othershop_account_")


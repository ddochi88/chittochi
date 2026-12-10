import accounts as acc
import proxies as px


def test_parse_lines():
    items, bad = px.parse_lines("1.2.3.4:8080\nhttp://proxy.kr:3128:user:p@ss\n\nnope\n1.2.3.4:abc\na:1:b")
    assert [(p["host"], p["port"]) for p in items] == [("1.2.3.4", 8080), ("proxy.kr", 3128)]
    assert items[1]["username"] == "user" and items[1]["password"] == "p@ss"
    assert bad == ["nope", "1.2.3.4:abc", "a:1:b"]
    assert len({p["id"] for p in items}) == 2


def test_mask_shows_local_or_first_three():
    assert px.mask(None) == "local"
    assert px.mask({"host": "211.234.10.5", "port": 80}) == "211•••"


def test_playwright_settings_keep_naver_local():
    assert px.to_playwright(None) is None
    settings = px.to_playwright({"host": "1.2.3.4", "port": 8080, "username": "u", "password": "p"})
    assert settings["server"] == "http://1.2.3.4:8080"
    assert settings["username"] == "u" and settings["password"] == "p"
    assert ".naver.com" in settings["bypass"] and ".pstatic.net" in settings["bypass"]


def test_save_and_load(tmp_path):
    items, _ = px.parse_lines("1.2.3.4:8080:u:p")
    items[0]["name"] = "서울1"
    px.save(tmp_path, items)
    assert px.load(tmp_path) == items
    assert px.find(items, items[0]["id"]) == items[0] and px.find(items, None) is None


def test_account_name_is_kept():
    items = acc.clean([{"id": "a", "password": "p", "name": " 홍길동 "}, {"id": "b", "password": "q", "name": ""}])
    assert items == [{"id": "a", "password": "p", "name": "홍길동"}, {"id": "b", "password": "q"}]
    merged = acc.merge(items, [{"id": "a", "password": "new"}])
    assert merged[0] == {"id": "a", "password": "new", "name": "홍길동"}  # 비밀번호만 바뀌고 이름은 유지
    assert acc.display_name(merged[0]) == "홍길동" and acc.display_name(merged[1]) == "b"

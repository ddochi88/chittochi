import json

import pytest

import config as cfg


def test_interval_uses_product_value_then_site_default():
    site = {"interval_seconds": 45}
    assert cfg.interval_for(site, {}) == 45
    assert cfg.interval_for(site, {"interval_seconds": 120}) == 120


def test_interval_never_below_minimum():
    assert cfg.interval_for({"interval_seconds": 5}, {}) == cfg.MIN_INTERVAL
    assert cfg.interval_for({"interval_seconds": 60}, {"interval_seconds": 1}) == cfg.MIN_INTERVAL
    assert cfg.clamp_interval("40") == 40


@pytest.mark.parametrize("bad", ["abc", "12.5", ""])
def test_clamp_interval_rejects_non_numbers(bad):
    with pytest.raises(ValueError):
        cfg.clamp_interval(bad)


@pytest.mark.parametrize(
    "url, ok",
    [
        ("https://playshop.co.kr/product/x/2091/", True),
        ("https://www.playshop.co.kr/product/x/2091/", True),
        ("http://playshop.co.kr/product/x/2091/", False),
        ("https://playshop.co.kr.evil.com/product/x/", False),
        ("https://example.com/", False),
    ],
)
def test_product_url(url, ok):
    assert cfg.is_product_url("playshop", url) is ok


def test_load_config_default_when_missing(tmp_path):
    data = cfg.load_config(tmp_path / "none.json")
    assert data["sites"]["playshop"]["products"] == []
    data["sites"]["playshop"]["products"].append({"x": 1})
    assert cfg.DEFAULT_CONFIG["sites"]["playshop"]["products"] == []  # 기본값이 오염되지 않음


def test_write_and_load_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    data = {"sites": {"playshop": {"interval_seconds": 30, "products": [{"name": "한글"}]}}}
    cfg.write_json(path, data)
    loaded = cfg.load_config(path)
    assert loaded["sites"]["playshop"] == data["sites"]["playshop"]
    assert loaded["sites"]["tune"]["products"] == []  # 새로 지원하게 된 사이트는 빈 목록으로 추가
    assert not path.with_suffix(".tmp").exists()


def test_old_settings_are_dropped(tmp_path):
    path = tmp_path / "config.json"
    cfg.write_json(path, {"discord_user_id": "123", "watch_windows": 10, "sites": {}})
    data = cfg.load_config(path)
    assert set(data) == {"sites", "groups", "extensions", "clean_interval_hours", "auto_update", "ai", "stealth", "ui_theme"}
    assert data["sites"]["playshop"]["products"] == []  # 지원 사이트는 빈 목록으로 채워짐


def test_site_for_url():
    assert cfg.site_for("https://www.playshop.co.kr/product/x/1/") == "playshop"
    assert cfg.site_for("https://example.com/") is None
    assert cfg.site_title("playshop") == "PlayShop"


def test_secrets_fall_back_to_legacy_webhook_txt(tmp_path):
    (tmp_path / "webhook.txt").write_text("﻿https://discord.com/api/webhooks/1/a\n", encoding="utf-8")
    secrets = cfg.load_secrets(tmp_path)
    assert secrets["monitor_webhook"] == "https://discord.com/api/webhooks/1/a"
    assert secrets["purchase_webhook"] == "" and secrets["extension_license"] == "" and secrets["npay_pin"] == ""


def test_old_discord_webhook_becomes_monitor_webhook(tmp_path):
    cfg.write_json(tmp_path / "secrets.json", {
        "discord_webhook": "https://discord.com/api/webhooks/old", "telegram_token": "t", "telegram_chat_id": "1",
    })
    assert cfg.load_secrets(tmp_path)["monitor_webhook"] == "https://discord.com/api/webhooks/old"


def test_secrets_file_wins_over_legacy(tmp_path):
    (tmp_path / "webhook.txt").write_text("https://discord.com/api/webhooks/old", encoding="utf-8")
    cfg.save_secrets(tmp_path, {"monitor_webhook": "m", "purchase_webhook": "p"})
    secrets = cfg.load_secrets(tmp_path)
    assert secrets["monitor_webhook"] == "m" and secrets["purchase_webhook"] == "p"
    assert set(json.loads((tmp_path / "secrets.json").read_text(encoding="utf-8"))) == set(cfg.SECRET_KEYS)


def test_save_secrets_keeps_other_keys(tmp_path):
    cfg.save_secrets(tmp_path, {"extension_license": "0123789", "npay_pin": "123456"})
    cfg.save_secrets(tmp_path, {"monitor_webhook": "m", "purchase_webhook": "p"})  # 웹훅만 저장
    secrets = cfg.load_secrets(tmp_path)
    assert secrets["extension_license"] == "0123789" and secrets["npay_pin"] == "123456"  # 활성화 키·PIN 유지

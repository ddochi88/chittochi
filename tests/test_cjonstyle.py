import config as cfg
from sites import cjonstyle as cj


def test_urls_and_registration():
    url = "https://item.cjonstyle.com/nfront/item/2076142333?channelCode=30002002"
    assert cfg.site_for(url) == "cjonstyle"
    assert cfg.is_product_url("cjonstyle", url)
    assert cj.item_number(url) == "2076142333"
    assert cj.item_number("https://display.cjonstyle.com/p/item/2076142333?channelCode=30002002") == "2076142333"
    assert cfg.normalize_product("cjonstyle", "2076142333") == "https://display.cjonstyle.com/p/item/2076142333"


def signals(**kw):
    base = {"buy": False, "openSoon": "", "soldBtn": False, "single": None, "options": [], "availability": ""}
    return {**base, **kw}


def test_open_soon_is_not_buyable_even_if_jsonld_says_instock():
    s = signals(openSoon="오픈예정 12/16(수) 20:45", availability="https://schema.org/InStock")
    assert cj.classify(s) == "sold_out"


def test_single_item():
    assert cj.classify(signals(buy=True, single={"sold": False})) == "in_stock"
    assert cj.classify(signals(buy=True, single={"sold": True})) == "sold_out"
    assert cj.classify(signals(soldBtn=True)) == "sold_out"
    assert cj.classify(signals()) == "unknown"


def test_options_by_wanted_name():
    options = [{"name": "베라블랙/M(55-66)", "sold": True}, {"name": "베라블랙/L(77-88)", "sold": False}]
    s = signals(buy=True, options=options)
    assert cj.classify(s) == "in_stock"
    assert cj.classify(s, "베라블랙/M") == "sold_out"
    assert cj.classify(s, "베라블랙 / L") == "in_stock"
    assert cj.classify(s, "아이보리") == "unknown"


def test_pages():
    assert cj.on_login_page("https://base.cjonstyle.com/p/page/account/login?returnUrl=x")
    assert not cj.on_order_page("https://display.cjonstyle.com/p/item/1")
    assert cj.on_order_page("https://order.cjonstyle.com/p/order/sheet")
    assert cj.order_done("https://display.cjonstyle.com/p/item/1") is None
    assert cj.order_done("https://order.cjonstyle.com/p/order/complete?ordNo=20261216123") == "20261216123"
    assert cj.order_done("https://evil.example.com/order/complete") is None
    assert cj.MANUAL_PAY and cj.MY_CHROME_ONLY

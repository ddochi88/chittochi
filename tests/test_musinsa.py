import config as cfg
from sites import musinsa

SALE = {"saleType": "SALE", "buy": True, "buyOn": True, "buyText": "구매하기", "dropdowns": 1, "soldText": False}
OPTIONS = [{"name": "M", "sold": True}, {"name": "L", "sold": False}, {"name": "XL", "sold": False}]


def test_size_specific_stock():
    assert musinsa.classify(SALE, OPTIONS, "L") == "in_stock"
    assert musinsa.classify(SALE, OPTIONS, "M") == "sold_out"  # 고른 사이즈만 품절
    assert musinsa.classify(SALE, OPTIONS, "") == "in_stock"  # 사이즈 안 넣으면 하나라도 있으면
    assert musinsa.classify(SALE, [{"name": "M", "sold": True}], "") == "sold_out"
    assert musinsa.classify(SALE, OPTIONS, "XXL") == "unknown"  # 없는 이름은 결제 단계에서 자세히 알림


def test_whole_product_states():
    assert musinsa.classify({**SALE, "dropdowns": 0}, None) == "in_stock"
    assert musinsa.classify({**SALE, "dropdowns": 0, "buyText": "품절", "buyOn": False}, None) == "sold_out"
    assert musinsa.classify({**SALE, "saleType": "SOLD_OUT", "buyOn": False}, None) == "sold_out"
    assert musinsa.classify({**SALE, "buy": False, "soldText": True}, None) == "sold_out"
    assert musinsa.classify({**SALE, "buy": False}, None) == "unknown"


def test_option_names():
    assert musinsa.option_names("L") == ["L"]
    assert musinsa.option_names(" Black / L ") == ["Black", "L"]
    assert musinsa.option_names("") == []


def test_order_done():
    assert musinsa.order_done("https://www.musinsa.com/order/order-form") is None
    assert musinsa.order_done("https://www.musinsa.com/order/complete?ordNo=2026121012345") == "2026121012345"
    assert musinsa.order_done("https://www.musinsa.com/order/order-complete/202612") == "202612"
    assert musinsa.order_done("https://evil.com/order/complete?ordNo=1") is None


def test_goods_number_becomes_url_and_payment():
    assert cfg.normalize_product("musinsa", " 7328239 ") == "https://www.musinsa.com/products/7328239"
    assert cfg.is_product_url("musinsa", cfg.normalize_product("musinsa", "7328239"))
    assert cfg.normalize_product("playshop", "123") == "123"
    assert cfg.payment_of("musinsa") == "무신사페이"
    assert cfg.payment_of("playshop") == "네이버페이"


def test_two_level_names():
    assert musinsa.option_names("그레이/XL") == ["그레이", "XL"]
    assert "있는 옵션: M, L(품절)" in musinsa.missing("XL", [{"name": "M", "sold": False}, {"name": "L", "sold": True}])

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


def test_count_stock_finds_exact_number():
    calls = []

    def is_out(item, quantity, center):
        calls.append((quantity, center))
        stock = {1: 0, 2: 37}[center]  # 1번 센터엔 없고 2번 센터에 37개
        return quantity > stock

    assert musinsa.count_stock(is_out, 1) == (37, False)
    assert len(calls) < 15  # 하나씩 세지 않고 반씩 좁힘


def test_count_stock_cap_and_sold_out():
    assert musinsa.count_stock(lambda i, q, c: q > 10 ** 6, 1) == (musinsa.STOCK_CAP, True)
    assert musinsa.count_stock(lambda i, q, c: True, 1) == (0, False)


def test_stock_counts_uses_option_names():
    stock = {11: 3, 12: 0}

    def fetch(url, body=None):
        if body is None:
            return {"data": {"optionItems": [
                {"no": 11, "goodsNo": 7069848, "activated": True, "isDeleted": False,
                 "optionValues": [{"name": "그레이"}, {"name": "XL"}]},
                {"no": 12, "goodsNo": 7069848, "activated": True, "isDeleted": False,
                 "optionValues": [{"name": "블랙"}, {"name": "M"}]},
                {"no": 13, "goodsNo": 999, "optionValues": [{"name": "다른상품"}]},
            ]}}
        return {"data": {"isOutOfStock": body["quantity"] > stock[body["optionItemNo"]]}}

    rows = musinsa.stock_counts("https://www.musinsa.com/products/7069848", fetch)
    assert rows == [{"name": "그레이/XL", "count": 3, "capped": False}, {"name": "블랙/M", "count": 0, "capped": False}]
    assert musinsa.goods_number("7069848") == "7069848"

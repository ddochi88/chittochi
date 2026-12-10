from sites import kasina

import config as cfg


def test_classify_sizes():
    # 사이즈가 있는 상품: 살 수 있는 사이즈가 하나라도 있으면 구매 가능
    assert kasina.classify({"chips": 3, "avail": 1, "buy": True}) == "in_stock"
    assert kasina.classify({"chips": 3, "avail": 0, "buy": True}) == "sold_out"  # 모든 사이즈 품절
    # 사이즈가 없는 상품: 구매 버튼이 켜져 있으면 구매 가능
    assert kasina.classify({"chips": 0, "avail": 1, "buy": True}) == "in_stock"
    assert kasina.classify({"chips": 0, "avail": 0, "buy": False}) == "unknown"
    assert kasina.classify({}) == "unknown"


def test_button_texts():
    assert kasina.BUY_TEXT.search("구매하기") and not kasina.BUY_TEXT.search("구매 후기")
    assert kasina.SOLD_TEXT.search("품절") and kasina.SOLD_TEXT.search("SOLD OUT")
    assert kasina.NAVER_PAY.search("네이버페이") and kasina.NAVER_PAY.search("Naver Pay")
    assert kasina.PAY_NOW.search("결제하기") and kasina.PAY_NOW.search("129,000원 결제하기")
    assert not kasina.PAY_NOW.search("결제하기 전 확인")
    assert kasina.LOGIN_BUTTON.search("Login") and not kasina.LOGIN_BUTTON.search("Login 실패")


def test_kasina_urls_belong_to_kasina():
    assert cfg.is_product_url("kasina", "https://www.kasina.co.kr/product-detail/138250799")
    assert cfg.site_for("https://www.kasina.co.kr/product-detail/1") == "kasina"
    assert cfg.site_title("kasina") == "Kasina"
    assert not cfg.is_product_url("kasina", "https://tune.kr/products/1")


def test_order_done_guesses():
    assert kasina.order_done("https://www.kasina.co.kr/order/complete") == ""
    assert kasina.order_done("https://www.kasina.co.kr/order-complete/987654") == "987654"
    assert kasina.order_done("https://www.kasina.co.kr/product-detail/1") is None
    assert kasina.order_done("https://evil.com/order/complete") is None

from sites import tune

import config as cfg


def test_classify():
    assert tune.classify(sold=True, buy=False, reserve=False) == "sold_out"
    assert tune.classify(sold=False, buy=True, reserve=False) == "in_stock"
    assert tune.classify(sold=False, buy=False, reserve=True) == "reserve"
    assert tune.classify(sold=True, buy=True, reserve=False) == "unknown"
    assert tune.classify(sold=False, buy=False, reserve=False) == "unknown"


def test_button_texts():
    assert tune.BUY_TEXT.search("Add to Cart") and tune.BUY_TEXT.search("구매하기") and tune.BUY_TEXT.search("BUY NOW")
    assert not tune.BUY_TEXT.search("구매 후기")
    assert tune.SOLD_TEXT.search("SOLD OUT") and tune.SOLD_TEXT.search("품절")
    assert tune.RESERVE_TEXT.search("예약 주문") and tune.RESERVE_TEXT.search("Pre-order")
    assert tune.CHECKOUT_NOW.search("Checkout Now 369,000원")
    assert tune.ADD_TO_CART.search("Add to Cart") and not tune.ADD_TO_CART.search("Add to Cart 완료")
    assert tune.PAY_NOW.search("369,000원 결제하기") and tune.EMAIL_LOGIN.search("이메일로 계속하기")


def test_tune_urls_belong_to_tune():
    assert cfg.is_product_url("tune", "https://tune.kr/products/performa-jane-prm-vb262xsesn09")
    assert cfg.site_for("https://www.tune.kr/x") == "tune"
    assert not cfg.is_product_url("tune", "https://playshop.co.kr/product/1")


def test_order_done_guesses():
    assert tune.order_done("https://tune.kr/checkout/complete") == ""
    assert tune.order_done("https://tune.kr/account/orders/123456") == "123456"
    assert tune.order_done("https://tune.kr/checkout") is None
    assert tune.order_done("https://tune.kr/products/abc") is None
    assert tune.order_done("https://evil.com/checkout/complete") is None

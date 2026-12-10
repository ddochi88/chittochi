from sites import kream

import checkout
import config as cfg


def test_classify_from_button_and_json_ld():
    # 실제 페이지(2026-12): 품절 상품은 버튼이 '일시 품절', JSON-LD는 OutOfStock
    assert kream.classify({"sold": True, "buy": False, "availability": "https://schema.org/OutOfStock"}) == "sold_out"
    assert kream.classify({"sold": False, "buy": True, "availability": "https://schema.org/InStock"}) == "in_stock"
    # 버튼을 아직 못 읽었으면 JSON-LD로
    assert kream.classify({"sold": False, "buy": False, "availability": "https://schema.org/InStock"}) == "in_stock"
    assert kream.classify({"sold": False, "buy": False, "availability": "https://schema.org/Discontinued"}) == "sold_out"
    assert kream.classify({"sold": False, "buy": False, "availability": ""}) == "unknown"
    assert kream.classify({}) == "unknown"


def test_read_options_and_pick():
    items = [
        {"lines": ["모든 사이즈", "112,000"], "off": False},
        {"lines": ["250", "125,000"], "off": False},
        {"lines": ["260", "118,000"], "off": False},
        {"lines": ["270", "구매입찰"], "off": False},  # 판매 매물 없음
        {"lines": ["280", "99,000"], "off": True},     # 눌리지 않는 칸은 제외
        {"lines": ["구매하시기 전에 꼭 확인하세요 아주 긴 안내 문장입니다"], "off": False},
    ]
    options = kream.read_options(items)
    sizes = {o["size"]: o["price"] for o in options}
    assert sizes["250"] == 125000 and sizes["260"] == 118000 and sizes["270"] is None
    assert "280" not in sizes
    real = [o for o in options if o["size"] != "모든 사이즈"]
    # 사이즈 지정 + 희망가
    assert kream.pick_option(real, "260", 120000) == ("found", {"size": "260", "price": 118000})
    assert kream.pick_option(real, "250", 120000)[0] == "wait"          # 희망가보다 비쌈
    assert kream.pick_option(real, "270", None)[0] == "wait"            # 매물 없음 → 재입고 기다림
    assert kream.pick_option(real, "300", None)[0] == "missing"         # 없는 사이즈
    # 사이즈를 비우면 희망가 안에서 가장 싼 사이즈
    assert kream.pick_option(real, "", 130000) == ("found", {"size": "260", "price": 118000})
    assert kream.pick_option(real, "", 100000)[0] == "wait"


def test_max_price_and_product_id():
    assert kream.max_price({"max_price": 150000}) == 150000
    assert kream.max_price({"max_price": "150,000원"}) == 150000
    assert kream.max_price({}) is None and kream.max_price({"max_price": "abc"}) is None
    assert kream.product_id("https://kream.co.kr/products/1109909") == "1109909"
    assert kream.product_id("https://kream.co.kr/products/1109909?size=260") == "1109909"
    assert kream.product_id("https://kream.co.kr/") is None
    assert kream.parse_price("즉시 구매가 118,000원") == 118000


def test_kream_urls_belong_to_kream():
    assert cfg.is_product_url("kream", "https://kream.co.kr/products/1109909")
    assert cfg.site_for("https://kream.co.kr/products/1") == "kream"
    assert cfg.site_title("kream") == "KREAM"
    assert cfg.normalize_product("kream", "1109909") == "https://kream.co.kr/products/1109909"
    assert cfg.payment_of("kream") != "네이버페이"  # KREAM만 돌릴 때는 네이버 로그인 없이 시작
    assert not cfg.is_product_url("kream", "https://kream.co.kr.evil.com/products/1")


def test_order_done_guesses():
    assert kream.order_done("https://kream.co.kr/buy/1109909/complete?orderId=777") == "777"
    assert kream.order_done("https://kream.co.kr/my/buying/123456") == "123456"
    assert kream.order_done("https://kream.co.kr/products/1109909") is None
    assert kream.order_done("https://evil.com/buy/1/complete") is None


def test_result_text_read_on_buy_pages():
    # KREAM 결제 흐름(/buy/...)의 실패 문구도 Decline으로 읽습니다
    assert checkout.read_result("https://kream.co.kr/buy/1/payment", "결제에 실패했습니다", kream.order_done)[0] == "decline"
    # 상품 페이지의 글자는 판별에 쓰지 않음
    assert checkout.read_result("https://kream.co.kr/products/1", "결제가 완료되었습니다", kream.order_done) is None


def test_single_line_buttons_only_count_inside_option_sheet():
    page_buttons = [{"lines": ["공유"], "off": False, "sheet": False}, {"lines": ["FREE"], "off": False, "sheet": False}]
    assert kream.read_options(page_buttons) == []  # 상품 페이지의 공유·관심 버튼 등은 옵션이 아님
    sheet = [{"lines": ["FREE"], "off": False, "sheet": True}, {"lines": ["닫기"], "off": False, "sheet": True}]
    assert kream.read_options(sheet) == [{"size": "FREE", "price": None}]


def test_choose_brand_option_without_price():
    # 브랜드 배송 상품(예: 1109909 장갑, FREE 하나): 가격 없는 옵션 창이면 이름으로 고름
    assert kream.choose([{"size": "FREE", "price": None}], "", None) == ("found", {"size": "FREE", "price": None})
    assert kream.choose([{"size": "FREE", "price": None}], "FREE", None)[0] == "found"
    assert kream.choose([{"size": "S", "price": None}, {"size": "M", "price": None}], "", None)[0] == "missing"
    assert kream.choose([{"size": "S", "price": None}, {"size": "M", "price": None}], "M", None)[1]["size"] == "M"
    # 가격이 보이면 희망가 규칙(pick_option)을 따름 — 매물 없는 옵션은 고르지 않음(입찰로 가지 않게)
    assert kream.choose([{"size": "260", "price": None, "bid": True}], "260", None)[0] == "wait"
    assert kream.read_options([{"lines": ["270", "구매입찰"], "off": False}])[0]["bid"] is True


def test_never_clicks_bid_or_final_pay():
    for text in ("즉시 구매 계속", "구매 계속", "바로 구매", "구매하기", "즉시 구매"):
        assert kream.NEXT_TEXT.match(text)
    for text in ("구매 입찰 계속", "구매 입찰하기", "판매 입찰"):
        assert not kream.NEXT_TEXT.match(text) or kream.BID_TEXT.search(text)
    assert kream.BID_TEXT.search("구매 입찰 계속")
    assert not kream.NEXT_TEXT.match("19,800원 결제하기") and kream.PAY_TEXT.search("결제하기")

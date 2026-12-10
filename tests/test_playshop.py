"""PlayShop 판별 테스트: 실제 상품 페이지 구조를 본뜬 HTML을 브라우저에 띄워 확인합니다."""

import pytest
import pytest_asyncio
from playwright.async_api import async_playwright

from sites import playshop

STYLE = "<style>.displaynone{display:none}</style>"
MENU_OUT = '<div class="top"><a href="/member/login.html">로그인</a><a href="/member/join.html">회원가입</a></div>'
MENU_IN = '<div class="top"><a href="/exec/front/Member/logout/">로그아웃</a><a href="/myshop/">마이쇼핑</a></div>'


def product_html(buy_hidden: bool, reserve: bool, sold: bool, menu=MENU_OUT) -> str:
    """2026-11 기준 PlayShop 상품 페이지 구매 영역 구조"""
    a_class = "btnSubmit action-buy sizeL" + (" displaynone" if buy_hidden else "")
    buy_span = '<span id="actionBuy"' + (' class="displaynone"' if reserve else "") + ">바로 구매</span>"
    reserve_span = '<span id="actionReserve"' + ("" if reserve else ' class="displaynone"') + ">예약 주문</span>"
    sold_button = '<button type="button" class="btnEm sizeL disabled ">SOLD OUT</button>' if sold else ""
    return f"""{STYLE}{menu}
    <div class="xans-product-action productAction"><div class="ec-base-button gColumn">
      <button type="button" class="btnNormal sizeL actionCart displaynone" id="actionCart">장바구니</button>
      <a href="#none" class="{a_class}">{buy_span}{reserve_span}<span class="displaynone">정기배송 신청</span></a>
      {sold_button}
    </div></div>"""


@pytest_asyncio.fixture
async def page():
    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(channel="chrome", headless=True)
        except Exception as error:  # Chrome이 없는 PC
            pytest.skip(f"Chrome 실행 불가: {error}")
        yield await browser.new_page()
        await browser.close()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(playshop, "CHECK_STEP_MS", 20)
    monkeypatch.setattr(playshop, "READY_TIMEOUT_MS", 2000)


ORDER_FORM = """
<div id="ec-jigsaw-area-paymethod">
  <input id="addr_paymethod0" name="addr_paymethod" value="tcash" type="radio" checked><label for="addr_paymethod0">토스</label>
  <input id="addr_paymethod2" name="addr_paymethod" value="naverpay" type="radio"><label for="addr_paymethod2">네이버페이</label>
</div>
<input type="checkbox" id="allAgree" style="display:none">
<input type="checkbox" id="chk_purchase_agreement0" style="display:none">
<input type="checkbox" id="mallAgree" style="display:none">
<button type="button" id="btn_payment">결제하기</button>
<script>
  // 카페24처럼 전체 동의를 누르면 개별 동의가 함께 체크됩니다
  document.querySelector('#allAgree').addEventListener('click', e => {
    for (const id of ['chk_purchase_agreement0', 'mallAgree']) document.getElementById(id).checked = e.target.checked;
  });
</script>"""


@pytest.mark.parametrize(
    "sold, buy, reserve, expected",
    [
        (True, False, False, "sold_out"),
        (False, True, False, "in_stock"),
        (False, False, True, "reserve"),
        (False, True, True, "reserve"),
        (True, True, False, "unknown"),
        (False, False, False, "unknown"),
    ],
)
def test_classify(sold, buy, reserve, expected):
    assert playshop.classify(sold, buy, reserve) == expected


async def test_sold_out_page(page):
    await page.set_content(product_html(buy_hidden=True, reserve=False, sold=True))
    assert await playshop.check(page) == "sold_out"


async def test_in_stock_page(page):
    await page.set_content(product_html(buy_hidden=False, reserve=False, sold=False))
    assert await playshop.check(page) == "in_stock"


async def test_reserve_page(page):
    await page.set_content(product_html(buy_hidden=False, reserve=True, sold=False))
    assert await playshop.check(page) == "reserve"


async def test_conflicting_page_is_unknown(page):
    await page.set_content(product_html(buy_hidden=False, reserve=False, sold=True))
    assert await playshop.check(page) == "unknown"
    assert "SOLD OUT" in await playshop.describe(page)


async def test_page_without_buy_area_times_out(page):
    await page.set_content("<p>점검 중</p>")
    with pytest.raises(Exception):
        await playshop.check(page)


async def test_in_stock_is_read_immediately(page):
    import time

    await page.set_content(product_html(buy_hidden=False, reserve=False, sold=False))
    started = time.perf_counter()
    assert await playshop.check(page) == "in_stock"
    assert time.perf_counter() - started < 0.5  # 고정 대기 없이 바로


async def test_sold_out_is_confirmed_a_few_times(page):
    """처음 잠깐 품절로 보였다가 스크립트가 구매 버튼을 띄우면 구매 가능으로 읽어야 합니다."""
    html = product_html(buy_hidden=True, reserve=False, sold=True) + """<script>
      setTimeout(() => { document.querySelector('a.action-buy').classList.remove('displaynone');
                         document.querySelector('button.disabled').remove(); }, 30);</script>"""
    await page.set_content(html)
    assert await playshop.check(page) == "in_stock"


async def test_order_form_picks_naverpay_and_agrees(page):
    await page.set_content(ORDER_FORM)
    assert await page.evaluate(playshop.CHOSEN_JS) == "tcash"
    await playshop.choose_naverpay(page)  # 보이는 '네이버페이' 항목을 눌러 고름
    await page.evaluate(playshop.AGREE_JS)
    assert await page.evaluate(playshop.CHOSEN_JS) == "naverpay"
    checked = await page.evaluate("""() => ['allAgree', 'chk_purchase_agreement0', 'mallAgree']
        .map(id => document.getElementById(id).checked)""")
    assert checked == [True, True, True]


async def test_order_form_that_ignores_radio_change_declines(page):
    """스킨이 결제수단을 되돌리면(실제로 토스로 결제창이 떴던 경우) 결제하지 않고 멈춥니다."""
    from checkout import Decline

    await page.set_content(ORDER_FORM + """<script>
      document.querySelector('#addr_paymethod2').addEventListener('change', () => {
        setTimeout(() => { document.querySelector('#addr_paymethod0').checked = true; }, 0); });</script>""")
    playshop_wait = playshop.choose_naverpay(page)
    with pytest.raises(Decline):
        await playshop_wait


def test_cart_merge_question_is_cancelled():
    question = "동일상품이 장바구니에 1개 있습니다. 함께 구매하시겠습니까?\n'취소'를 누를 경우 현재 선택한 수량만 구매됩니다."
    assert playshop.answer_dialog(question) is False  # 취소 = 지금 상품만 구매
    assert playshop.answer_dialog("결제를 진행하시겠습니까?") is True
    assert playshop.answer_dialog("") is True


async def test_login_state(page):
    await page.set_content(product_html(True, False, True, menu=MENU_OUT))
    assert await playshop.login_state(page) == "out"
    await page.set_content(product_html(True, False, True, menu=MENU_IN))
    assert await playshop.login_state(page) == "in"
    await page.set_content("<p>메뉴 없음</p>")
    assert await playshop.login_state(page) == "unknown"

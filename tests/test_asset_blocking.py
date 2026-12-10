import engine


class Frame:
    def __init__(self, url):
        self.url = url


class Request:
    def __init__(self, frame_url=None):
        self._frame_url = frame_url

    @property
    def frame(self):
        if self._frame_url is None:
            raise RuntimeError("service worker")
        return Frame(self._frame_url)


def test_musinsa_images_are_heavy_assets():
    assert engine.HEAVY_ASSETS.match("https://image.msscdn.net/images/goods_img/1/1_500.jpg")
    assert engine.HEAVY_ASSETS.match("https://static.msscdn.net/fonts/Pretendard.woff2")
    assert not engine.HEAVY_ASSETS.match("https://static.msscdn.net/app/main.js")  # 스크립트는 받음


def test_pay_pages_are_never_blocked():
    assert engine.from_pay_page(Request("https://pay.musinsapayments.com/mps/payment/mpay/1"))
    assert engine.from_pay_page(Request("https://new-m.pay.naver.com/orders"))
    assert engine.from_pay_page(Request())  # 알 수 없으면 막지 않음
    assert not engine.from_pay_page(Request("https://www.musinsa.com/order/order-form"))
    assert not engine.from_pay_page(Request("https://notmusinsapayments.com.evil.io/"))

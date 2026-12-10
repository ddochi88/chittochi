import urllib.error

import notify

MONITOR = "https://discord.com/api/webhooks/111/monitor-secret"
PURCHASE = "https://discord.com/api/webhooks/222/purchase-secret"


def test_webhook_validation():
    assert notify.is_discord_webhook(MONITOR)
    assert not notify.is_discord_webhook("http://discord.com/api/webhooks/1/a")
    assert not notify.is_discord_webhook("https://discord.com.evil.com/api/webhooks/1/a")
    assert not notify.is_discord_webhook("https://discord.com/channels/1")


def test_payload_blocks_everyone_ping():
    payload = notify.discord_payload("@everyone 재고")
    assert payload == {"content": "@everyone 재고", "allowed_mentions": {"parse": []}}


class Recorder:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, url, payload):
        self.calls.append((url, payload))
        if self.fail:
            raise urllib.error.HTTPError(url, 404, "nf", None, None)


async def test_monitor_and_purchase_go_to_separate_webhooks():
    post = Recorder()
    notifier = notify.Notifier(log=lambda _: None, post=post)
    notifier.configure(MONITOR, PURCHASE)
    assert await notifier.send("재고 발견", mention=True)
    assert await notifier.send_purchase("구매 성공")
    assert [url for url, _ in post.calls] == [MONITOR, PURCHASE]
    assert post.calls[1][1]["content"] == "구매 성공"


async def test_missing_webhook_returns_false_and_logs():
    logs = []
    notifier = notify.Notifier(log=logs.append, post=Recorder())
    notifier.configure(MONITOR, "")
    assert not await notifier.send_purchase("x")
    assert logs == ["구매 웹훅이 설정되지 않아 메시지를 보내지 못했습니다."]


async def test_failure_returns_false_and_secret_not_logged():
    logs = []
    notifier = notify.Notifier(log=logs.append, post=Recorder(fail=True))
    notifier.configure(MONITOR, PURCHASE)
    assert not await notifier.send("x")
    assert logs == ["Task 웹훅 전송 실패: HTTPError 404"]
    assert all("secret" not in line for line in logs)

"""디스코드 웹훅 알림

웹훅은 두 개를 따로 씁니다.
- Task 웹훅: 재고 발견, 발매 알림, 키패드 입력 요청, Decline, 연속 실패 경고
- 구매 웹훅: 결제가 완료됐을 때 (Complete · 구매 성공)
"""

import asyncio
import json
import urllib.request
from urllib.parse import urlparse

DISCORD_HOSTS = ("discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com")
USER_AGENT = "storeshop-alert/2.0"
TIMEOUT_SECONDS = 10
CHANNEL_NAMES = {"monitor": "Task 웹훅", "purchase": "구매 웹훅"}


def is_discord_webhook(url: str) -> bool:
    parts = urlparse(url)
    return (
        parts.scheme == "https"
        and parts.hostname in DISCORD_HOSTS
        and parts.path.startswith("/api/webhooks/")
    )


def discord_payload(text: str) -> dict:
    """본문의 @everyone 같은 표시로 다른 사람이 울리지 않게 합니다."""
    return {"content": text, "allowed_mentions": {"parse": []}}


def post_json(url: str, payload: dict) -> None:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS).close()


class Notifier:
    def __init__(self, log=print, post=post_json):
        self.log, self.post = log, post
        self.webhooks = {"monitor": "", "purchase": ""}

    def configure(self, monitor_webhook: str = "", purchase_webhook: str = ""):
        self.webhooks = {"monitor": monitor_webhook, "purchase": purchase_webhook}

    async def send(self, text: str, mention: bool = False, channel: str = "monitor") -> bool:
        """Task 웹훅으로 보냅니다. (mention은 예전 호출 방식과 맞추기 위해 받기만 합니다)"""
        return await self.send_to(channel, text)

    async def send_purchase(self, text: str) -> bool:
        return await self.send_to("purchase", text)

    async def send_to(self, channel: str, text: str) -> bool:
        url, name = self.webhooks.get(channel, ""), CHANNEL_NAMES.get(channel, channel)
        if not url:
            self.log(f"{name}이 설정되지 않아 메시지를 보내지 못했습니다.")
            return False
        try:
            await asyncio.to_thread(self.post, url, discord_payload(text))
            return True
        except Exception as error:
            # 웹훅 주소가 로그에 남지 않도록 오류 종류만 기록합니다.
            self.log(f"{name} 전송 실패: {type(error).__name__} {getattr(error, 'code', '')}".rstrip())
            return False

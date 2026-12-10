"""AI(Ollama) 연결 테스트 — 가짜 Ollama 서버로 실제 AI 없이 확인합니다."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import ai


class FakeOllama(BaseHTTPRequestHandler):
    answer = "{}"
    requests = []

    def log_message(self, *args):
        pass

    def reply(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply({"models": [{"name": "qwen3:4b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.requests.append(body)
        self.reply({"message": {"role": "assistant", "content": FakeOllama.answer}})


@pytest.fixture
def ollama():
    server = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    FakeOllama.requests.clear()
    ai.configure({"enabled": True, "url": f"http://127.0.0.1:{server.server_port}"})
    yield FakeOllama
    server.shutdown()
    ai.configure({})


def test_off_by_default():
    ai.configure({})
    assert not ai.on("explain")
    ai.configure({"enabled": True, "explain": False})
    assert ai.on("assist") and not ai.on("explain")


def test_models_and_chat(ollama):
    assert ai.models() == ["qwen3:4b"]
    ollama.answer = "<think>음…</think>원인: 품절"
    assert ai.chat("왜?") == "원인: 품절"  # 생각 과정은 뺌
    sent = ollama.requests[-1]
    assert sent["model"] == "qwen3:4b" and sent["stream"] is False


async def test_judge_stock_needs_confidence(ollama):
    ollama.answer = '{"state": "in_stock", "confidence": 0.9, "why": "구매하기 켜짐"}'
    assert await ai.judge_stock("button [구매하기]", "본문") == ("in_stock", "구매하기 켜짐")
    ollama.answer = '{"state": "in_stock", "confidence": 0.4, "why": "애매"}'
    assert (await ai.judge_stock("button [구매하기]", "본문"))[0] == "unknown"  # 확신이 낮으면 따르지 않음


async def test_explain_decline_sends_log_tail(ollama):
    ollama.answer = "원인: 로그인 실패"
    lines = [f"줄 {i}" for i in range(200)] + ["■ Decline — 로그인 실패"]
    assert await ai.explain_decline(lines) == "원인: 로그인 실패"
    prompt = ollama.requests[-1]["messages"][-1]["content"]
    assert "로그인 실패" in prompt and "줄 0\n" not in prompt  # 끝부분만 보냄


def test_extract_info(ollama):
    ollama.answer = json.dumps({"name": "빈티지 팬츠", "release_at": "2026-12-12 10:00",
                                "sizes": ["M", "L", ""], "price": "95,200원"})
    info = ai.extract_info("12/12 오전 10시 발매", 2026)
    assert info == {"name": "빈티지 팬츠", "release_at": "2026-12-12 10:00", "sizes": ["M", "L"], "price": "95,200원"}


class FakeLocator:
    def __init__(self, page, selector):
        self.page, self.selector = page, selector
        self.first = self

    async def click(self, **_):
        self.page.clicked.append(self.selector)


class FakePage:
    def __init__(self, items):
        self.items, self.clicked = items, []

    async def evaluate(self, _js):
        return self.items

    def locator(self, selector):
        return FakeLocator(self, selector)


async def test_click_by_ai_never_presses_payment(ollama):
    page = FakePage([{"i": 0, "tag": "button", "text": "장바구니", "off": False},
                     {"i": 1, "tag": "button", "text": "88,560원 결제하기", "off": False}])
    ollama.answer = '{"index": 1, "confidence": 0.99}'
    assert await ai.click_by_ai(page, "구매하기 버튼") is False
    assert page.clicked == []
    page.items[1]["text"] = "구매하기"
    assert await ai.click_by_ai(page, "구매하기 버튼") is True
    assert page.clicked == ['[data-chittochi-ai="1"]']


def test_cloud_models_refused(ollama):
    ai.configure({"enabled": True, "url": ai.settings["url"], "model": "gpt-oss:120b-cloud"})
    with pytest.raises(ValueError):
        ai.chat("hi")
    assert ollama.requests == []  # 유료 클라우드 모델로는 아예 보내지 않음
    assert ai.is_cloud("gemma4:cloud") and not ai.is_cloud("qwen3:4b")

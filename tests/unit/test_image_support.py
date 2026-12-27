"""Whether a model can see is found out, not configured (PK-9)."""

from __future__ import annotations

import asyncio
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterator, List

import pytest

from src.cli.doctor_cmd import check_images
from src.core.inference import image_support, llm_manager
from src.core.inference.image_support import can_see, configured, eye_test, passed
from src.core.inference.provider_schema import normalize_providers_payload
from src.core.mcp.mcp_content import read_picture


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    image_support.forget()
    monkeypatch.setattr(image_support, "_entry", lambda provider: None)
    yield
    image_support.forget()


def stripes(messages: List[Dict[str, Any]]) -> List[str]:
    """What somebody with eyes answers: the colors in the picture that was sent."""
    import zlib

    url = messages[0]["content"][0]["image_url"]["url"]
    data = base64.b64decode(url.split(",", 1)[1])
    at = data.index(b"IDAT") + 4
    row = zlib.decompress(data[at:])[1 : 1 + image_support._WIDTH * 3]
    third = image_support._WIDTH // 3 * 3
    names = {bytes(value): name for name, value in image_support._COLORS.items()}
    return [names[row[i * third : i * third + 3]] for i in range(3)]


def _model(monkeypatch: pytest.MonkeyPatch, answer: Any) -> List[Any]:
    calls: List[Any] = []

    async def call(**kwargs: Any) -> Dict[str, Any]:
        calls.append(kwargs)
        text = answer(kwargs["messages"])
        return {"choices": [{"message": {"role": "assistant", "content": text}}]}

    monkeypatch.setattr(llm_manager, "call_model", call)
    return calls


def test_the_picture_is_real_and_the_answer_is_not_easy_to_guess() -> None:
    seen = set()
    for _ in range(60):
        messages, colors = eye_test()
        assert stripes(messages) == colors and len(set(colors)) == 3
        seen.add(tuple(colors))
    data = base64.b64decode(messages[0]["content"][0]["image_url"]["url"].split(",", 1)[1])
    assert read_picture(data) is not None and len(seen) > 10


def test_a_model_with_eyes_is_asked_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _model(monkeypatch, lambda messages: "<think>hm, red?</think>" + ", ".join(stripes(messages)).title() + ".")
    assert [asyncio.run(can_see("basalt", "qwen4-35b-a3b")) for _ in range(3)] == [True] * 3
    assert len(calls) == 1


@pytest.mark.parametrize("answer", ["no picture", "", "I see colors", "red green blue yellow red red"])
def test_a_blind_model_is_not_believed(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    _model(monkeypatch, lambda messages: answer)
    assert asyncio.run(can_see("basalt", "blind")) is False


def test_a_server_that_refuses_means_no(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_messages: Any) -> str:
        raise OSError("400")

    _model(monkeypatch, refuse)
    assert asyncio.run(can_see("basalt", "old")) is False
    assert asyncio.run(can_see(None, None)) is False


def test_the_provider_entry_decides_without_asking(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _model(monkeypatch, lambda messages: "")
    entry = {"image_models": ["qwen4-*"]}
    monkeypatch.setattr(image_support, "_entry", lambda provider: entry)
    assert asyncio.run(can_see("basalt", "Qwen4-35b-a3b")) and not asyncio.run(can_see("basalt", "llama"))
    assert not calls and configured({}, "x") is None and configured({"image_models": []}, "x") is False
    nested = {"providers": {"b": {"options": {"type": "openai_compat", "imageModels": ["a"]}, "models": {}}}}
    assert normalize_providers_payload(nested)[0]["image_models"] == ["a"]


def test_the_order_counts() -> None:
    assert passed("Red, green, blue", ["red", "green", "blue"]) and not passed("green red blue", ["red", "green", "blue"])


@pytest.mark.parametrize(("status", "sees"), [(200, True), (400, False)])
def test_doctor_tells_it(status: int, sees: bool, capsys: pytest.CaptureFixture[str]) -> None:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None: ...

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            text = " ".join(stripes(body["messages"]))
            reply = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
            self.send_response(status)
            self.send_header("content-length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        code = check_images("basalt", "m", f"http://127.0.0.1:{server.server_port}/v1")
    finally:
        server.shutdown()
        server.server_close()
    assert (code == 0) is sees and ("m can see pictures" in capsys.readouterr().out) is sees

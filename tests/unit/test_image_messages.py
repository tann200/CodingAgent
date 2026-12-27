"""Stored pictures are shown to a model that can see, and only to it (PK-10)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from src.core.inference import image_messages
from src.core.inference.image_messages import picture_tokens, with_pictures
from src.core.inference.tokenizer import count_messages_tokens
from src.core.mcp.mcp_content import PICTURES, split_content, store_pictures
from tests.unit.test_mcp_pictures import block, png


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    async def yes(*_: Any) -> bool:
        return True

    monkeypatch.setattr(image_messages, "can_see", yes)
    return SimpleNamespace(working_dir=str(tmp_path))


def _turn(run: Any, number: int, pictures: int = 1) -> List[Dict[str, Any]]:
    blocks = [block(png(1200, 750, seed=number * 10 + i)) for i in range(pictures)]
    text, found = split_content([{"type": "text", "text": "Rendered."}, *blocks])
    result = store_pictures(run, {"ok": True, "output": text, PICTURES: found})
    return [
        {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{number}", "function": {"name": "render", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": f"c{number}", "content": json.dumps(result)},
    ]


def _send(run: Any, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return asyncio.run(with_pictures(messages, run, "basalt", "qwen4"))


def _pictures(messages: List[Dict[str, Any]]) -> int:
    return json.dumps(messages).count("data:image/png;base64,")


def test_the_picture_comes_right_after_the_result(run: Any) -> None:
    messages = [{"role": "user", "content": "Make it round."}, *_turn(run, 1), {"role": "assistant", "content": "Now I see it."}]
    before = json.dumps(messages)
    sent = _send(run, messages)
    assert [m["role"] for m in sent] == ["user", "assistant", "tool", "user", "assistant"]
    assert [part["type"] for part in sent[3]["content"]] == ["text", "image_url"]
    assert json.dumps(messages) == before and "base64" not in before, "the history stays as it is"


def test_results_of_one_turn_stay_together(run: Any) -> None:
    one, two = _turn(run, 1), _turn(run, 2)
    calls = {"role": "assistant", "content": "", "tool_calls": one[0]["tool_calls"] + two[0]["tool_calls"]}
    sent = _send(run, [calls, one[1], two[1]])
    assert [m["role"] for m in sent] == ["assistant", "tool", "tool", "user"] and _pictures(sent) == 2


def test_only_the_newest_and_the_beginning_rarely_changes(run: Any) -> None:
    messages: List[Dict[str, Any]] = [{"role": "user", "content": "Go"}]
    last: List[Dict[str, Any]] = []
    changes = 0
    for number in range(1, 13):
        messages += _turn(run, number)
        sent = _send(run, messages)
        assert min(number, 3) <= _pictures(sent) <= 5
        changes += sent[: len(last)] != last
        last = sent
    assert changes <= 12 // 3, "the prompt cache survives most turns"


def test_a_blind_model_gets_words(run: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    async def no(*_: Any) -> bool:
        return False

    monkeypatch.setattr(image_messages, "can_see", no)
    sent = _send(run, _turn(run, 1))
    assert _pictures(sent) == 0 and len(sent) == 2 and "cannot see pictures" in sent[1]["content"]


def test_no_question_without_a_picture(run: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(*_: Any) -> bool:
        raise AssertionError("asked")

    monkeypatch.setattr(image_messages, "can_see", never)
    messages = [{"role": "user", "content": "Look into docs/images/ please"}, {"role": "tool", "tool_call_id": "a", "content": "ok"}]
    assert _send(run, messages) is messages


@pytest.mark.parametrize("line", [
    "[picture 1: 4x3 png, ../../images/aaaaaaaaaaaaaaaaaaaa.png]",
    "[picture 1: 4x3 png, .codingAgent/images/secret.png]",
    "[picture 1: 4x3 png, .codingAgent/images/aaaaaaaaaaaaaaaaaaaa.png]",
    "[picture 1: 4x3 png, .codingAgent/images/bbbbbbbbbbbbbbbbbbbb.png]",
])
def test_other_files_are_never_sent(run: Any, line: str) -> None:
    folder = Path(run.working_dir) / ".codingAgent/images"
    folder.mkdir(parents=True)
    (folder / "bbbbbbbbbbbbbbbbbbbb.png").write_text("API_KEY=1", encoding="utf-8")
    (folder / "secret.png").write_bytes(png())
    assert _pictures(_send(run, [{"role": "tool", "tool_call_id": "a", "content": line}])) == 0


def test_room_is_kept_for_them(run: Any) -> None:
    sent = _send(run, _turn(run, 1, pictures=2))
    assert run._picture_tokens == 2 * picture_tokens(1200, 750) == 2_400
    assert 2_000 < count_messages_tokens(sent) < 5_000, "base64 is not counted as text"

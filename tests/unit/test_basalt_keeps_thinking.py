"""Basalt gets the model's earlier thinking back (FA26-35).

Without it, Basalt's Qwen template writes an empty ``<think></think>`` for every
earlier step, so conclusions that were only thought were lost one turn later.
"""

from __future__ import annotations

import contextlib
from typing import Any, Dict, List

import pytest

from src.core.inference.adapters import openai_compat_adapter as mod
from src.core.inference.thinking_utils import sends_thinking_back

HISTORY: List[Dict[str, Any]] = [
    {"role": "user", "content": "Fix it"},
    {"role": "assistant", "content": "", "reasoning_content": "The cause is skipping.py:240.",
     "thinking_blocks": [{"type": "thinking", "thinking": "x"}],
     "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "grep", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "c1", "content": "3 matches"},
]


def _sent(monkeypatch: pytest.MonkeyPatch, provider: Dict[str, Any], **kwargs: Any) -> List[Dict[str, Any]]:
    seen: List[Any] = []

    class Stop(Exception):
        pass

    adapter = mod.OpenAICompatibleAdapter.__new__(mod.OpenAICompatibleAdapter)
    adapter.provider = provider  # type: ignore[attr-defined]
    adapter.name = str(provider["name"])
    adapter.models, adapter.default_model = [], None
    original = mod.OpenAICompatibleAdapter._preprocess_messages

    def spy(messages: Any, **kw: Any) -> Any:
        seen.append(original(messages, **kw))
        raise Stop

    monkeypatch.setattr(adapter, "_preprocess_messages", spy, raising=False)
    with contextlib.suppress(Exception):  # the adapter may turn Stop into an error answer
        adapter.generate(HISTORY, model="qwen4-35b-a3b", **kwargs)
    return list(seen[0])


def test_the_35b_on_basalt_gets_its_thinking_back(monkeypatch: pytest.MonkeyPatch) -> None:
    step = _sent(monkeypatch, {"name": "basalt"}, policy_tier="standard")[1]
    assert step["reasoning_content"] == "The cause is skipping.py:240."
    assert "thinking_blocks" not in step


@pytest.mark.parametrize(("provider", "tier"), [
    ({"name": "openai"}, "frontier"),      # these APIs answer with HTTP 400
    ({"name": "lm_studio"}, "standard"),
    ({"name": "basalt"}, "compact"),       # 32,768 tokens and no thinking limit yet (FA26-30)
    ({"name": "basalt"}, "nano"),
])
def test_others_are_unchanged(monkeypatch: pytest.MonkeyPatch, provider: Dict[str, Any], tier: str) -> None:
    assert "reasoning_content" not in _sent(monkeypatch, provider, policy_tier=tier)[1]


def test_it_can_be_turned_off() -> None:
    assert sends_thinking_back({"name": "Basalt"}, {"policy_tier": "standard"})
    assert not sends_thinking_back({"name": "basalt", "keep_thinking": False}, {"policy_tier": "standard"})
    assert not sends_thinking_back(None, {})

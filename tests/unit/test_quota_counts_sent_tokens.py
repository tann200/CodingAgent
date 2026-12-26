"""FA26-18: the history limit counts only what is sent to the model.

Evidence: rerun 2, pytest-440.  Up to 11 of the oldest steps were dropped at a
98k limit while the prompts were below 48k tokens.  The difference was the
model's own reasoning: it is counted, but both adapters remove it before
sending.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from src.core.context.message_assembly import truncate_conversation_to_quota
from src.core.inference.adapters.anthropic_adapter import AnthropicAdapter
from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter


def _tokens(text: str) -> int:
    return len(text) // 4


def _steps(count: int, *, reasoning: int, output: int) -> List[Dict[str, Any]]:
    messages: List[Dict[str, Any]] = []
    for i in range(count):
        messages += [
            {"role": "assistant", "content": "", "reasoning_content": "r" * reasoning,
             "tool_calls": [{"id": f"c{i}", "type": "function",
                             "function": {"name": "read_file", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": f"c{i}", "content": "x" * output},
        ]
    return messages


def test_reasoning_does_not_push_out_old_steps() -> None:
    conversation = _steps(20, reasoning=2_000, output=400)
    sent = [{k: v for k, v in m.items() if k != "reasoning_content"} for m in conversation]
    quota = sum(_tokens(json.dumps(m)) for m in sent) + 100

    kept = truncate_conversation_to_quota(
        conversation=conversation, conversation_quota=quota, token_estimator=_tokens)

    assert len(kept) == len(conversation)


def test_sent_content_is_still_limited() -> None:
    conversation = _steps(20, reasoning=0, output=4_000)
    kept = truncate_conversation_to_quota(
        conversation=conversation, conversation_quota=5_000, token_estimator=_tokens)
    assert 0 < len(kept) < len(conversation)
    assert kept[-1]["tool_call_id"] == "c19"
    assert sum(_tokens(json.dumps(m)) for m in kept) <= 5_000


def test_adapters_do_not_send_reasoning() -> None:
    """The rule above is only right while this holds."""
    message = {"role": "assistant", "content": "a", "reasoning_content": "secret plan"}
    for adapter in (OpenAICompatibleAdapter, AnthropicAdapter):
        assert "secret plan" not in json.dumps(adapter._preprocess_messages([message]))

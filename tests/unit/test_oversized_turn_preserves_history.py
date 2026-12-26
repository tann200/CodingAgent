"""FA26-4 regression: one oversized turn must not erase the whole conversation.

Audit 2026-12-26: ``truncate_conversation_to_quota`` stopped at the first
group that did not fit -- even when that group was the newest one -- so a
single runaway turn (the faceoff's 200,919-token reasoning generation, or
one huge tool result) dropped the ENTIRE history and the run restarted
from scratch.  The card fix, in order:

1. before the fit loop, any group larger than ``quota // 4`` sheds its
   ``reasoning_content`` (``thinking_blocks`` are left alone);
2. if the NEWEST group still exceeds the quota and has ``tool_calls``, its
   message contents are shortened -- messages are never removed, so
   call/result pairs stay intact;
3. every dropped group is logged as a warning.

Trap honoured: step 2 shrinks ONLY ``tool_calls`` groups -- shrinking an
arbitrary oversized message would keep text the prompt-cache budget pin
expects to be dropped entirely (``test_prompt_cache_and_context_budget.py``).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

from src.core.context.message_assembly import truncate_conversation_to_quota

# Roughly 4 chars per token, matching the repo's coarse estimator pattern.
_QUOTA = 90_000
_HUGE_CHARS = 480_000  # ~120,000 tokens


def _est(text: str) -> int:
    return len(text) // 4


def _normal_turns() -> List[Dict[str, Any]]:
    msgs: List[Dict[str, Any]] = []
    for i in range(5):
        msgs.append({"role": "user", "content": f"normal question {i}"})
        msgs.append({"role": "assistant", "content": f"normal answer {i}"})
    return msgs


def _contents(truncated: List[Dict[str, Any]]) -> List[str]:
    return [str(m.get("content") or "") for m in truncated]


def test_oversized_reasoning_turn_preserves_history() -> None:
    """Card scenario A: 5 normal turns + one ~120k-token reasoning turn."""
    conversation = _normal_turns()
    conversation.append(
        {
            "role": "assistant",
            "content": "",
            "reasoning_content": "r" * _HUGE_CHARS,
        }
    )

    truncated = truncate_conversation_to_quota(
        conversation=conversation,
        conversation_quota=_QUOTA,
        token_estimator=_est,
    )

    # Every turn stays -- nothing is erased by one oversized turn.
    contents = _contents(truncated)
    for i in range(5):
        assert f"normal question {i}" in contents, f"turn {i} was erased"
        assert f"normal answer {i}" in contents, f"turn {i} was erased"
    assert len(truncated) == 11, f"expected all 11 messages, got {len(truncated)}"

    # The reasoning turn survives with its reasoning_content shed.
    reasoning_msg = truncated[-1]
    assert reasoning_msg["role"] == "assistant"
    assert not reasoning_msg.get("reasoning_content"), (
        "runaway reasoning_content must be shed from an oversized group"
    )


def test_oversized_reasoning_turn_shed_only_above_quarter_quota() -> None:
    """Step 1 applies above quota // 4; smaller reasoning is kept verbatim."""
    conversation = [
        {
            "role": "assistant",
            "content": "answer",
            "reasoning_content": "small reasoning",  # ~14 tokens << 90_000 // 4
        }
    ]
    truncated = truncate_conversation_to_quota(
        conversation=conversation,
        conversation_quota=_QUOTA,
        token_estimator=_est,
    )
    assert truncated[0]["reasoning_content"] == "small reasoning"


def test_thinking_blocks_are_left_alone() -> None:
    """Card trap: ``thinking_blocks`` are never touched by the reasoning shed.

    An oversized group sheds its ``reasoning_content`` only; the structured
    thinking blocks survive verbatim (and, once small enough, keep the turn).
    """
    conversation = [
        {
            "role": "assistant",
            "content": "answer",
            "thinking_blocks": [{"text": "tb" * 1000}],
            "reasoning_content": "r" * _HUGE_CHARS,
        }
    ]
    truncated = truncate_conversation_to_quota(
        conversation=conversation,
        conversation_quota=_QUOTA,
        token_estimator=_est,
    )
    assert len(truncated) == 1, "the shed reasoning must let the turn fit"
    assert truncated[0]["thinking_blocks"] == [{"text": "tb" * 1000}]
    assert not truncated[0].get("reasoning_content")


def test_oversized_tool_result_turn_preserves_history() -> None:
    """Card scenario B: repeat with a huge tool result instead of reasoning."""
    conversation = _normal_turns()
    conversation.append(
        {
            "role": "assistant",
            "content": "reading the file",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": '{"path": "big.txt"}',
                    },
                }
            ],
        }
    )
    conversation.append(
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": "t" * _HUGE_CHARS,
        }
    )

    truncated = truncate_conversation_to_quota(
        conversation=conversation,
        conversation_quota=_QUOTA,
        token_estimator=_est,
    )

    # Every turn stays: 5 normal turns (10 msgs) + assistant + tool.
    assert len(truncated) == 12, f"expected all 12 messages, got {len(truncated)}"
    contents = _contents(truncated)
    for i in range(5):
        assert f"normal question {i}" in contents
        assert f"normal answer {i}" in contents

    # Call/result pairing is intact and the result is shortened, not removed.
    assistant = next(m for m in truncated if m.get("tool_calls"))
    tool_msg = next(m for m in truncated if m.get("role") == "tool")
    assert tool_msg["tool_call_id"] == assistant["tool_calls"][0]["id"]
    assert 0 < len(tool_msg["content"]) < _HUGE_CHARS
    # The whole truncated conversation now fits the quota.
    total = sum(_est(json.dumps(m, default=str)) for m in truncated)
    assert total <= _QUOTA


def test_input_conversation_is_not_mutated() -> None:
    """The shrink must work on copies -- the caller's history stays intact."""
    conversation = _normal_turns()
    conversation.append(
        {
            "role": "assistant",
            "content": "",
            "reasoning_content": "r" * _HUGE_CHARS,
        }
    )
    snapshot = [dict(m) for m in conversation]

    truncate_conversation_to_quota(
        conversation=conversation,
        conversation_quota=_QUOTA,
        token_estimator=_est,
    )

    assert conversation == snapshot


def test_dropped_groups_are_logged() -> None:
    """Card rule: log a warning whenever groups are dropped.

    A non-tool_calls oversized newest group is NOT shrunk (trap), so with an
    impossible quota everything is dropped -- and the drop must be loud.
    """
    captured: List[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record)

    handler = _Capture(level=logging.WARNING)
    target_logger = logging.getLogger("src.core.context.message_assembly")
    target_logger.addHandler(handler)
    try:
        conversation = _normal_turns()
        conversation.append({"role": "user", "content": "x" * _HUGE_CHARS})
        truncated = truncate_conversation_to_quota(
            conversation=conversation,
            conversation_quota=10,
            token_estimator=_est,
        )
    finally:
        target_logger.removeHandler(handler)

    assert truncated == []
    assert captured, "dropped groups must be logged as warnings"
    assert any("FA26-4" in r.getMessage() for r in captured)

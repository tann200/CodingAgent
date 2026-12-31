"""Basalt gets the model's earlier thinking back (FA26-35, FA26-86).

Without it, Basalt's Qwen template writes an empty ``<think></think>`` for every
earlier step, so conclusions that were only thought were lost one turn later.

FA26-86: the thoughts must also survive the task boundary.  The earlier task's
last request included them, so the next task's request that drops them diverges
at the first dropped thought and the server reads everything after it again.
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


# ---------------------------------------------------------------------------
# FA26-86: the thoughts survive the task boundary
# ---------------------------------------------------------------------------
#
# The earlier task's last request included its thoughts (FA26-35 sends them
# back on Basalt; the Anthropic adapter replays signed thinking blocks).  The
# task-boundary sync wrote the final history back into the MessageManager
# carrying only tool_calls/tool_call_id/name, so the next task's request
# dropped them: the prefix diverged at the first dropped thought and the
# server read everything after it again.


def test_the_thought_of_the_earlier_task_survives_the_task_boundary() -> None:
    from types import SimpleNamespace

    from src.core.orchestration.inference_loop_responses import (
        _sync_msg_mgr_with_final_history,
    )
    from src.core.orchestration.message_manager import MessageManager

    mgr = MessageManager()
    mgr.append("user", "Fix it")
    orch = SimpleNamespace(msg_mgr=mgr)

    final_history = [
        dict(HISTORY[0]),  # user "Fix it"
        dict(HISTORY[1]),  # assistant with reasoning_content + thinking_blocks
        dict(HISTORY[2]),  # tool result
        {"role": "assistant", "content": "Fixed."},
    ]
    _sync_msg_mgr_with_final_history(orch, {"history": final_history})

    kept = [m for m in mgr.messages if m.get("tool_calls")]
    assert len(kept) == 1, "the new turns were appended"
    assert kept[0].get("reasoning_content") == "The cause is skipping.py:240.", (
        "the thought was left out at the boundary"
    )
    assert kept[0].get("thinking_blocks") == [{"type": "thinking", "thinking": "x"}], (
        "the signed blocks were left out at the boundary"
    )
    # The next task builds its history from the MessageManager: the earlier
    # task's turns are all there, thoughts included.
    assert [m.get("role") for m in mgr.messages] == ["user", "assistant", "tool", "assistant"]


def test_the_compaction_branch_carries_the_thoughts_too() -> None:
    from types import SimpleNamespace

    from src.core.memory.compaction_marker import (
        is_compaction_summary,
        serialize_compaction_summary,
    )
    from src.core.orchestration.inference_loop_responses import (
        _sync_msg_mgr_with_final_history,
    )
    from src.core.orchestration.message_manager import MessageManager

    mgr = MessageManager()
    mgr.append("user", "Fix it")
    mgr.append("assistant", "First answer")  # a previous message of the same task
    orch = SimpleNamespace(msg_mgr=mgr)

    # A compacted history: the summary replaces the older turns, the newest
    # turns stay.  migrate_history keeps a non-marker turn with its fields.
    final_history = [
        serialize_compaction_summary("the plan so far", source="test"),
        dict(HISTORY[1]),
    ]
    _sync_msg_mgr_with_final_history(orch, {"history": final_history})

    assert any(is_compaction_summary(m) for m in mgr.messages), "the summary replaced the history"
    kept = [m for m in mgr.messages if m.get("tool_calls")]
    assert len(kept) == 1
    assert kept[0].get("reasoning_content") == "The cause is skipping.py:240."
    assert kept[0].get("thinking_blocks") == [{"type": "thinking", "thinking": "x"}]

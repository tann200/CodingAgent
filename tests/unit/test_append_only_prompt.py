"""FA26-F4: every request extends the previous one, so engines can reuse it.

Evidence: 8% of the prompt was reused in rerun 2 (pytest-440); 1.45 million
tokens were read again.  The first test drives the real frontier loop.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

import src.core.orchestration.graph.nodes.frontier_loop_node as loop
from src.core.context.prompt_ledger import PromptLedger, keep_sent_notes, shorten_old_outputs
from src.core.context.token_truncation import estimate_text_tokens
from src.core.orchestration.graph.runtime_policy import STANDARD_RUNTIME_POLICY

_NAMES = ("read_file", "edit_file_atomic", "write_file", "bash", "grep")
_TOOLS = [
    {"type": "function", "function": {
        "name": name, "description": "d",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}
    for name in _NAMES
]


async def _requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, turns: int, lines: int,
) -> List[List[Dict[str, Any]]]:
    """Requests that a scripted model receives from the real loop."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    text = "\n".join(f"value_{n} = {n}" for n in range(lines))
    captured: List[List[Dict[str, Any]]] = []

    async def model(**kwargs: Any) -> Dict[str, Any]:
        captured.append(copy.deepcopy(kwargs["messages"]))
        step = len(captured) - 1
        if step >= turns:
            return {"choices": [{"message": {"role": "assistant", "content": "done"}}]}
        # An edit changes the phase note, which is what used to move.
        name = "edit_file_atomic" if step % 6 == 4 else "read_file"
        call = {"id": f"c{step}", "type": "function", "function": {
            "name": name, "arguments": json.dumps({"path": f"m{step}.py"})}}
        return {"choices": [{"finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": "", "reasoning_content": f"step {step}",
            "tool_calls": [call]}}]}

    async def tool(orch: Any, call: Any, tier: Any, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        path = json.loads(json.dumps(call["arguments"])).get("path", "")
        return {"ok": True, "result": {"status": "ok", "path": path, "content": f"# {path}\n{text}"}}

    monkeypatch.setattr(loop, "resolve_effective_tool_schemas", lambda *a, **k: _TOOLS)
    monkeypatch.setattr(
        loop, "resolve_provider_and_governor", lambda o, s: ("basalt", "qwen4-35b-a3b", True, None))
    monkeypatch.setattr(
        "src.core.orchestration.provider_capabilities.resolve_provider_capabilities",
        lambda o: {"supports_native_tools": True, "provider_supports_parallel_tools": True})
    monkeypatch.setattr("src.core.inference.provider_context.get_context_budget", lambda **k: 100_000)
    monkeypatch.setattr(loop, "call_model", model)
    monkeypatch.setattr(loop, "execute_raw_tool", tool)
    monkeypatch.setattr(loop, "refresh_index_after_write", lambda *a, **k: None)
    orch = SimpleNamespace(
        working_dir=str(tmp_path), _session_modified_files=set(), _session_read_files=set(),
        event_bus=None, cancel_event=None, adapter=None)
    policy = {**STANDARD_RUNTIME_POLICY.to_policy_dict(), "turn_limit": turns + 5}
    await loop.frontier_loop_node(
        {"task": "Fix the bug in m1.py", "history": [], "working_dir": str(tmp_path),
         "model_tier": "medium", "runtime": {"policy": policy}, "max_tool_calls": turns + 5,
         "retrieved_snippets": []},
        {"configurable": {"orchestrator": orch}})
    return captured


def _reused(before: List[Dict[str, Any]], after: List[Dict[str, Any]]) -> bool:
    return after[:len(before)] == before


@pytest.mark.asyncio
async def test_each_request_extends_the_previous_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests = await _requests(tmp_path, monkeypatch, turns=12, lines=20)
    assert len(requests) >= 12
    notes = {m["content"] for m in requests[-1] if "<turn_state>" in str(m["content"])}
    assert notes, "the scenario must contain at least one note"
    for before, after in zip(requests, requests[1:]):
        assert _reused(before, after)


@pytest.mark.asyncio
async def test_old_outputs_are_shortened_in_few_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests = await _requests(tmp_path, monkeypatch, turns=40, lines=300)
    sizes = [sum(estimate_text_tokens(str(m["content"])) for m in r) for r in requests]
    assert max(sizes) < 52_000, "the history must still be limited"
    assert any("cleared to save context" in str(m["content"]) for m in requests[-1])
    breaks = [i for i, (a, b) in enumerate(zip(requests, requests[1:])) if not _reused(a, b)]
    assert 1 <= len(breaks) <= 6, breaks


# -- the ledger itself ------------------------------------------------------


def _step(i: int) -> List[Dict[str, Any]]:
    return [
        {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}"}]},
        {"role": "tool", "tool_call_id": f"c{i}", "content": f"out {i}"},
    ]


_HEAD = [{"role": "system", "content": "s"}, {"role": "user", "content": "<task>x</task>"}]


def _note(text: str) -> Dict[str, Any]:
    return {"role": "user", "content": f"<turn_state>\n{text}\n</turn_state>"}


def test_changed_note_is_added_and_names_what_it_replaces() -> None:
    orch = SimpleNamespace()
    first = keep_sent_notes(orch, [], [*_HEAD, _note("plan")])
    history = _step(1)
    second = keep_sent_notes(orch, history, [*_HEAD, *history, _note("review")])
    assert second[:len(first)] == first
    assert second[-1]["content"].startswith("(This replaces the earlier turn state note.)")
    assert "review" in second[-1]["content"]


def test_finished_plan_is_withdrawn() -> None:
    orch = SimpleNamespace()
    anchor = {"role": "user", "content": "ACTIVE PLAN (step 1 of 2):\n  1. [>] a"}
    keep_sent_notes(orch, [], [*_HEAD, anchor])
    out = keep_sent_notes(orch, _step(1), [*_HEAD, *_step(1)])
    assert out[-1]["content"] == "(The earlier plan note no longer applies.)"


def test_replaced_history_starts_over() -> None:
    orch = SimpleNamespace()
    history = _step(1) + _step(2)
    keep_sent_notes(orch, history, [*_HEAD, *history, _note("a")])
    # Compaction: a shorter history with other messages.
    compacted = [{"role": "user", "content": "summary"}]
    messages = [*_HEAD, *compacted, _note("a")]
    assert keep_sent_notes(orch, compacted, messages) == messages


def test_dropped_oldest_steps_keep_the_rest_aligned() -> None:
    orch = SimpleNamespace()
    history = _step(1)
    keep_sent_notes(orch, history, [*_HEAD, *history, _note("a")])
    history = _step(1) + _step(2) + _step(3)
    # The quota dropped step 1: the note behind it now follows the task.
    out = keep_sent_notes(orch, history, [*_HEAD, *_step(2), *_step(3), _note("a")])
    assert [m["role"] for m in out if m.get("tool_calls") or m["role"] == "tool"] == [
        "assistant", "tool", "assistant", "tool"]
    calls = [i for i, m in enumerate(out) if m.get("tool_calls")]
    assert all(out[i + 1]["role"] == "tool" for i in calls), "a note must not split a tool pair"


def test_without_orchestrator_nothing_changes() -> None:
    messages = [*_HEAD, _note("a")]
    assert keep_sent_notes(None, [], messages) == messages
    seen: List[int] = []

    def shorten(items: List[Dict[str, Any]], keep: int) -> List[Dict[str, Any]]:
        seen.append(keep)
        return items

    assert shorten_old_outputs(None, _step(1), token_budget=100_000, shorten=shorten) == _step(1)
    assert seen == [38_000]


def test_shortened_output_stays_shortened() -> None:
    orch = SimpleNamespace(_prompt_ledger=PromptLedger())
    history = [{"role": "tool", "tool_call_id": f"c{i}", "content": "word " * 4_000} for i in range(12)]

    def shorten(items: List[Dict[str, Any]], keep: int) -> List[Dict[str, Any]]:
        return [{**m, "content": "short"} if i < 6 else m for i, m in enumerate(items)]

    first = shorten_old_outputs(orch, history, token_budget=100_000, shorten=shorten)
    assert first[0]["content"] == "short"

    def fail(items: List[Dict[str, Any]], keep: int) -> List[Dict[str, Any]]:
        raise AssertionError("no new step is due")

    again = shorten_old_outputs(orch, [*history, *_step(1)], token_budget=100_000, shorten=fail)
    assert again[:12] == first
    assert history[0]["content"] != "short", "the stored history is not changed"

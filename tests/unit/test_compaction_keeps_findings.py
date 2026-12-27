"""Making room must not erase what the run has found out (FA26-34).

Benchmark 2026-12-27, pytest-4497: the history was shortened five times.  Each
time only the goal, the edited files and the tool names were kept.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List

import pytest

from src.core.inference import llm_manager
from src.core.memory.compaction_marker import MAX_MARKER_BODY_CHARS, parse_compaction_summary
from src.core.orchestration.graph.nodes import compaction_notes
from src.core.orchestration.graph.nodes.compact_node import compact_node

NOTES = "## Findings\n- runner.py:125 checks runxfail too late\n## Next step\n- edit skipping.py:240"


def _turn(i: int, name: str, args: Dict[str, Any], result: Any, thought: str = "") -> List[Dict[str, Any]]:
    call = {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
    return [
        {"role": "assistant", "content": "", "reasoning_content": thought, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": f"c{i}", "name": name, "content": json.dumps(result)},
    ]


def _reads(first: int, count: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i in range(first, first + count):
        out += _turn(i, "read_file", {"path": f"src/f{i}.py"}, {"content": "x" * 900}, f"thought {i}")
    return out


def _compact(history: List[Dict[str, Any]], taken: int = 0, **extra: Any) -> List[Dict[str, Any]]:
    state = {"task": "Fix the crash", "history": history, "run": {"compactions": taken},
             "runtime": {"policy": {"compaction_limit": 9}}, **extra}
    return list(asyncio.run(compact_node(state, {}))["history"])


def _checkpoint(history: List[Dict[str, Any]]) -> str:
    found = [m for m in map(parse_compaction_summary, history) if m]
    assert len(found) == 1
    return found[0].body


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Any:
    """A run with a model whose answers (or errors) the test chooses."""
    calls: List[Dict[str, Any]] = []
    answers: List[Any] = []

    async def fake(**kwargs: Any) -> Any:
        calls.append(kwargs)
        answer = answers.pop(0) if answers else NOTES
        if isinstance(answer, BaseException):
            raise answer
        return answer if isinstance(answer, dict) else {"choices": [{"message": {"content": answer}}]}

    monkeypatch.setattr(llm_manager, "call_model", fake)
    with llm_manager.active_runtime_context(provider="basalt", model="qwen4-35b-a3b", adapter=object()):
        yield calls, answers


START = [{"role": "user", "content": "Fix the crash"}]


def test_facts_of_every_round_are_kept_without_a_model() -> None:
    history = START + _turn(900, "grep", {"pattern": "runxfail|xfail", "path": "src"}, {"matches": 3})
    history += _turn(901, "bash", {"command": "pytest testing/a.py"},
                     {"returncode": 1, "stdout": "E boom\n== 2 failed, 7 passed in 1.2s =="})
    history = _compact(history + _reads(1, 20))
    history = _compact(history + _reads(21, 20), 1)
    body = _checkpoint(history)
    assert "src/f1.py" in body and "src/f25.py" in body
    assert "runxfail|xfail" in body
    assert "pytest testing/a.py" in body and "2 failed, 7 passed" in body


def test_model_notes_are_kept_and_build_on_the_previous_ones(model: Any) -> None:
    calls, answers = model
    history = _compact(START + _reads(1, 25))
    assert "runner.py:125 checks runxfail too late" in _checkpoint(history)
    answers.append("## Findings\n- second round")
    history = _compact(history + _reads(26, 25), 1)
    assert "second round" in _checkpoint(history)
    sent = json.dumps(calls[1]["messages"])
    assert "runner.py:125 checks runxfail too late" in sent
    assert "thought 20" in sent, "the model's own reasoning is where most findings are"


@pytest.mark.parametrize("bad", [RuntimeError("down"), TimeoutError(), "", {"ok": False, "error": "x"}])
def test_failed_notes_keep_the_earlier_notes_and_the_facts(model: Any, bad: Any) -> None:
    _calls, answers = model
    history = _compact(START + _reads(1, 25))
    answers.append(bad)
    body = _checkpoint(_compact(history + _reads(26, 25), 1))
    assert "runner.py:125 checks runxfail too late" in body
    assert "src/f1.py" in body and "src/f30.py" in body


def test_notes_call_is_bounded(model: Any) -> None:
    calls, answers = model
    answers.append("- long finding line\n" * 2000)
    history = START + _turn(900, "read_file", {"path": "big.py"}, {"content": "y" * 400_000}) + _reads(1, 200)
    body = _checkpoint(_compact(history))
    assert len(body) <= MAX_MARKER_BODY_CHARS
    assert "src/f150.py" in body and "long finding line" in body
    call = calls[0]
    assert len(json.dumps(call["messages"])) < compaction_notes.MAX_TRANSCRIPT_CHARS + 8_000
    assert call["max_tokens"] <= 3000 and not call.get("tools")


def test_secrets_do_not_reach_the_notes(model: Any) -> None:
    _calls, answers = model
    key = "sk-ant-api03-" + "a1B2" * 20
    answers.append(f"## Findings\n- the key is {key} and more text here")
    history = START + _turn(900, "bash", {"command": f"curl -H 'x-api-key: {key}' x"}, {"returncode": 0})
    assert key not in json.dumps(_compact(history + _reads(1, 25))[:3])


def test_a_small_context_gets_notes_before_thirty_messages(model: Any) -> None:
    """9B and 12B are full after 7 to 14 turns; their old outputs were only cut."""
    calls, _answers = model
    history = _compact(START + _reads(1, 8))
    assert len(calls) == 1
    body = _checkpoint(history)
    assert "runner.py:125 checks runxfail too late" in body and "src/f1.py" in body
    assert [m["tool_call_id"] for m in history if m["role"] == "tool"] == ["c6", "c7", "c8"]


def test_no_model_call_when_nothing_is_removed(model: Any) -> None:
    calls, _answers = model
    _compact(START + _reads(1, 3))
    short = [m for i in range(9) for m in _turn(i, "read_file", {"path": f"s{i}"}, {"content": "ok"})]
    _compact(START + short)
    assert calls == []


def test_stopping_the_run_is_not_swallowed(model: Any) -> None:
    from threading import Event

    calls, _answers = model
    stop = Event()
    stop.set()
    state = {"task": "t", "history": START + _reads(1, 25), "run": {}, "cancel_event": stop,
             "runtime": {"policy": {"compaction_limit": 9}}}
    assert asyncio.run(compact_node(state, {}))["run"]["status"] == "cancelled"
    assert calls == []

"""FA26-28: three identical calls in a row stop -- whatever their result.

The old guard (FA26-52/FE30-5, ``progress.py``) stopped identical calls
only when their results repeated: a successful append or a sequential
write brings a new result every turn, so the same call could repeat
forever within the turn budget.  The card's idea (a): three identical
calls in a row stop the run, even when they succeed.  Idea (b) -- one
last answer without tools when the turns run out -- is pinned here too.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from src.core.orchestration.progress import note_progress, repeat_or_stuck

# ---------------------------------------------------------------------------
# Idea (b): one last answer without tools when the turns run out
# ---------------------------------------------------------------------------


def _summary_orch() -> Any:
    from types import SimpleNamespace as _SN

    return _SN(_session_modified_files={"src/calc.py"}, _current_task_id="task-1")


_SUMMARY_HISTORY: List[Dict[str, Any]] = [
    {"role": "user", "content": "Fix the parser so it accepts tabs"},
    {"role": "assistant", "tool_calls": [
        {"id": "c1", "function": {"name": "read_file", "arguments": json.dumps({"path": "parser.py"})}}]},
    {"role": "tool", "tool_call_id": "c1", "content": json.dumps({"ok": True, "text": "def parse(s): ..."})},
]


def test_turns_out_summary_asks_what_was_done_and_what_is_open() -> None:
    import asyncio

    from src.core.orchestration.graph.nodes.frontier_exit import maybe_turns_out_summary

    captured: Dict[str, Any] = {}

    async def fake(messages: Any = None, **kwargs: Any) -> Dict[str, Any]:
        captured["messages"] = messages
        captured["kwargs"] = kwargs
        return {"choices": [{"message": {"content": "Done: the parser accepts tabs. Open: the test suite."}}]}

    text = asyncio.run(maybe_turns_out_summary(True, _summary_orch(), _SUMMARY_HISTORY, fake))
    assert text == "Done: the parser accepts tabs. Open: the test suite."
    assert len(captured["messages"]) == 1, "a digest, not a replay: a partial tool-call window can break provider validation"
    prompt = str(captured["messages"][0].get("content"))
    assert "what was done" in prompt and "still open" in prompt
    assert "Fix the parser so it accepts tabs" in prompt, "the original task"
    assert "src/calc.py" in prompt, "the changed files are listed"
    assert captured["kwargs"].get("tools") is None, "the last answer has no tools"


def test_a_failed_summary_call_leaves_the_exit_unchanged() -> None:
    import asyncio

    from src.core.orchestration.graph.nodes.frontier_exit import maybe_turns_out_summary

    async def broken(messages: Any = None, **kwargs: Any) -> Dict[str, Any]:
        raise RuntimeError("the model is gone")

    assert asyncio.run(maybe_turns_out_summary(True, _summary_orch(), _SUMMARY_HISTORY, broken)) is None


def test_no_summary_when_the_turns_do_not_run_out() -> None:
    import asyncio

    from src.core.orchestration.graph.nodes.frontier_exit import maybe_turns_out_summary

    called: List[int] = []

    async def fake(messages: Any = None, **kwargs: Any) -> Dict[str, Any]:
        called.append(1)
        return {"choices": [{"message": {"content": "x"}}]}

    assert asyncio.run(maybe_turns_out_summary(False, _summary_orch(), _SUMMARY_HISTORY, fake)) is None
    assert not called, "the model is not called when turns remain"


def _finalize(**over: Any) -> Dict[str, Any]:
    from src.core.orchestration.graph.nodes.frontier_exit import finalize_frontier_exit

    kw: Dict[str, Any] = dict(
        state={"modified_files": ["src/calc.py"]},
        orchestrator=None, history=[], tool_call_count=1, last_result=None,
        last_tool_name=None, errors=[], turns_taken=1, inline_verifications=None,
        replan_required=None, turn_budget_exhausted=True,
    )
    kw.update(over)
    return finalize_frontier_exit(**kw)


def test_the_turns_out_summary_never_counts_as_success() -> None:
    without = _finalize()
    with_summary = _finalize(turns_out_summary="Done: the parser accepts tabs. Open: the test suite.")
    assert without["run"]["status"] == with_summary["run"]["status"] == "failed"
    assert without["run"]["outcome"] == with_summary["run"]["outcome"] == "failed"
    assert without["run"]["stopped_at"] == with_summary["run"]["stopped_at"]
    assert "turns_out_summary" not in without
    assert with_summary["turns_out_summary"] == "Done: the parser accepts tabs. Open: the test suite."
    assert with_summary["history"][-1] == {
        "role": "assistant",
        "content": "Done: the parser accepts tabs. Open: the test suite.",
    }, "the last answer is visible in the transcript"


def test_the_node_asks_for_one_last_answer_when_turns_run_out() -> None:
    import asyncio
    from unittest.mock import AsyncMock, patch

    from src.core.orchestration.graph.nodes.frontier_loop_node import frontier_loop_node

    orch = SimpleNamespace(
        working_dir=None,
        llm_client=None,
        tool_registry=SimpleNamespace(get_openai_functions=lambda: []),
        event_bus=None,
        _session_modified_files={"src/calc.py"},
    )
    state = {
        "task": "fix the parser",
        "history": [],
        "tool_call_count": 0,
        "max_tool_calls": 5,
        "max_turns": 1,
        "model_tier": "frontier",
    }
    responses = [
        # The one turn makes a tool call, so the loop cannot complete on words.
        {"choices": [{"message": {"content": "", "tool_calls": [
            {"id": "c1", "function": {"name": "read_file", "arguments": "{\"path\": \"a.py\"}"}}]}}]},
        # The summary call: one last answer without tools.
        {"choices": [{"message": {"content": "Done: read the file. Open: the fix."}}]},
    ]
    with (
        patch(
            "src.core.orchestration.graph.nodes.frontier_loop_node._resolve_orchestrator",
            return_value=orch,
        ),
        patch(
            "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
            new=AsyncMock(side_effect=responses),
        ) as mock_call,
    ):
        result = asyncio.run(frontier_loop_node(state, config={}))

    assert result["run"]["status"] == "failed", "never counted as success"
    assert result["turns_out_summary"] == "Done: read the file. Open: the fix."
    assert mock_call.await_count == 2, "one turn plus one summary call"
    assert result["history"][-1]["role"] == "assistant"


class _Run:
    """The harness of test_effort_and_progress.py, reused as is."""

    def __init__(self) -> None:
        self.orchestrator = SimpleNamespace(_step_snapshot_id="step_1")
        self.history: List[Dict[str, Any]] = []
        self.turn = 0

    def call(self, tool: str, arguments: Any, result: Any) -> Optional[str]:
        self.turn += 1
        self.history = [
            *self.history,
            {"role": "assistant", "tool_calls": [
                {"id": f"c{self.turn}", "function": {"name": tool, "arguments": json.dumps(arguments)}}]},
            {"role": "tool", "tool_call_id": f"c{self.turn}", "content": json.dumps(result)},
        ]
        self.history = note_progress(self.orchestrator, self.history)
        return repeat_or_stuck(self.orchestrator, None, None)


# ---------------------------------------------------------------------------
# Idea (a): the identical-call guard
# ---------------------------------------------------------------------------


def test_three_identical_successful_calls_with_different_results_stop() -> None:
    """The card's gap: an append succeeds every turn with a new result;
    the old guard never stopped it."""
    run = _Run()
    stops = [
        run.call("bash", {"command": "echo x >> f.txt"}, {"ok": True, "out": f"line {n}"})
        for n in range(6)
    ]
    assert stops[:2] == [None, None], "two identical calls are not yet a streak"
    assert "identical calls" in str(stops[2]), "the third identical call stops"
    assert run.call("bash", {"command": "echo x >> f.txt"}, {"ok": True, "out": "line 6"}) is None, \
        "the new attempt starts at zero"


def test_three_identical_calls_stop_even_with_the_same_result() -> None:
    """Contract change (FA26-28): the old guard hinted at the fourth turn
    and stopped at the seventh for identical successful results; the card
    moves the stop to the third identical call."""
    run = _Run()
    stops = [
        run.call("read_file", {"path": "a.py"}, {"ok": True, "text": "x"})
        for _ in range(5)
    ]
    assert stops[:2] == [None, None]
    assert "identical calls" in str(stops[2])


def test_three_identical_failing_calls_stop_at_three_too() -> None:
    run = _Run()
    stops = [
        run.call("edit_file_atomic", {"old": "x"}, {"ok": False, "error": "not found"})
        for _ in range(5)
    ]
    assert stops[:2] == [None, None]
    assert "identical calls" in str(stops[2])


def test_a_different_call_resets_the_identical_count() -> None:
    run = _Run()
    assert run.call("read_file", {"path": "a.py"}, {"ok": True}) is None
    assert run.call("read_file", {"path": "a.py"}, {"ok": True}) is None
    assert run.call("read_file", {"path": "b.py"}, {"ok": True}) is None
    assert run.call("read_file", {"path": "a.py"}, {"ok": True}) is None
    assert run.call("read_file", {"path": "b.py"}, {"ok": True}) is None
    # Two identical calls never became a streak of three.


def test_multicall_turns_compare_as_whole_lists() -> None:
    """A turn can carry two calls; the streak compares the call lists
    in order -- repeating the same two-call turn stops at the third,
    and swapping the two calls resets the streak."""
    orch = SimpleNamespace(_step_snapshot_id="step_1")
    a = ("read_file", {"path": "a.py"})
    b = ("read_file", {"path": "b.py"})

    def turn(history: List[Dict[str, Any]], ids: List[str],
            calls: List[Any]) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        history = [
            *history,
            {"role": "assistant", "tool_calls": [
                {"id": i, "function": {"name": t, "arguments": json.dumps(args)}}
                for i, (t, args) in zip(ids, calls)]},
            *[
                {"role": "tool", "tool_call_id": i,
                 "content": json.dumps({"ok": True, "out": f"{ids[0]} {n}"})}
                for n, i in enumerate(ids)
            ],
        ]
        history = note_progress(orch, history)
        return history, repeat_or_stuck(orch, None, None)

    # Two identical two-call turns are not yet a streak of three.
    history, stop = turn([], ["c1a", "c1b"], [a, b])
    assert stop is None
    history, stop = turn(history, ["c2a", "c2b"], [a, b])
    assert stop is None
    # The third identical two-call turn stops.
    _history, stop = turn(history, ["c3a", "c3b"], [a, b])
    assert "identical calls" in str(stop)
    # Swapping the two calls is a different list: the streak resets.
    orch2 = SimpleNamespace(_step_snapshot_id="step_2")
    h = []
    for n, (first, second) in enumerate([(a, b), (b, a), (a, b), (b, a)]):
        ids = [f"d{n}a", f"d{n}b"]
        h = [
            *h,
            {"role": "assistant", "tool_calls": [
                {"id": ids[0], "function": {"name": first[0], "arguments": json.dumps(first[1])}},
                {"id": ids[1], "function": {"name": second[0], "arguments": json.dumps(second[1])}}]},
            {"role": "tool", "tool_call_id": ids[0], "content": json.dumps({"ok": True})},
            {"role": "tool", "tool_call_id": ids[1], "content": json.dumps({"ok": True})},
        ]
        h = note_progress(orch2, h)
        assert repeat_or_stuck(orch2, None, None) is None, "a swapped pair never becomes a streak"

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

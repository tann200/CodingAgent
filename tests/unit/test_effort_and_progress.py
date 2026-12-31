"""Turns are a safety net; a run without progress is what gets stopped (FA26-52)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.core import config_loader
from src.core.orchestration.effort import with_effort
from src.core.orchestration.graph.runtime_policy import get_runtime_policy_for_tier, resolve_runtime_policy
from src.core.orchestration.progress import note_progress, repeat_or_stuck


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: values.get(key, default))
    return values


@pytest.mark.parametrize(("effort", "turns"), [
    (None, 500), ("normal", 500), ("Thorough", 2000), ("fast", 120), ("nonsense", 500), (7, 500),
])
def test_the_effort_sets_the_safety_net(settings: Dict[str, Any], effort: Any, turns: int) -> None:
    settings["effort"] = effort
    policy = resolve_runtime_policy(model="qwen4-35b-a3b")
    assert policy.turn_limit == turns
    assert policy.compaction_limit >= turns / 26, "making room must not end the run first"


def test_small_models_get_room_too() -> None:
    assert with_effort(get_runtime_policy_for_tier("compact")).turn_limit == 500
    assert with_effort(get_runtime_policy_for_tier("nano")).turn_limit == 100


def test_a_limit_that_was_set_by_hand_stays() -> None:
    from dataclasses import replace

    by_hand = replace(get_runtime_policy_for_tier("standard"), turn_limit=11)
    assert with_effort(by_hand).turn_limit == 11


def test_a_project_cannot_choose_the_effort() -> None:
    assert "effort" in config_loader.UNTRUSTED_WORKSPACE_KEYS


class _Run:
    def __init__(self) -> None:
        self.orchestrator = SimpleNamespace(_step_snapshot_id="step_1")
        self.history: List[Dict[str, Any]] = []
        self.hints: List[int] = []
        self.turn = 0

    def call(self, tool: str, arguments: Any, result: Any) -> Optional[str]:
        self.turn += 1
        self.history = [
            *self.history,
            {"role": "assistant", "tool_calls": [
                {"id": f"c{self.turn}", "function": {"name": tool, "arguments": json.dumps(arguments)}}]},
            {"role": "tool", "tool_call_id": f"c{self.turn}", "content": json.dumps(result)},
        ]
        before = len(self.history)
        self.history = note_progress(self.orchestrator, self.history)
        if len(self.history) > before:
            self.hints.append(self.turn)
        return repeat_or_stuck(self.orchestrator, None, None)


def test_the_same_call_with_the_same_result_ends_the_run() -> None:
    # FA26-28 contract change: the identical-call guard stops at the
    # third identical call whatever the result, so the old hint-at-4 /
    # stop-at-7 path is preempted for identical calls.  It still serves
    # calls that change but bring nothing new (the tests below).
    run = _Run()
    stops = [run.call("read_file", {"path": "a.py"}, {"ok": True, "text": "x", "duration_ms": n}) for n in range(7)]
    assert stops[:2] == [None] * 2 and "identical calls" in str(stops[2])
    assert run.hints == [], "the stop replaces the hint for identical calls"
    assert run.call("read_file", {"path": "a.py"}, {"ok": True, "text": "x"}) is None, "the new attempt starts at zero"


def test_failing_calls_whose_results_differ_only_in_noise_are_no_progress() -> None:
    """Keeps the FA26-52 noise contract alive after FA26-28 moved the
    identical-call stop: a failed call's key excludes the arguments, so
    results that differ only in times and ids still say nothing new --
    the old idle path must still stop them."""
    run = _Run()
    stops = [run.call("edit_file_atomic", {"old": n},
                      {"ok": False, "error": "old_string not found", "duration_ms": n})
             for n in range(17)]
    assert run.hints == [7], "the idle hint still comes"
    assert stops[:15] == [None] * 15 and "No progress" in str(stops[15])


def test_calls_that_change_but_bring_nothing_new_get_more_room() -> None:
    """FE30-5: only the very same call again and again is stopped early."""
    run = _Run()
    known = [{"path": "a.py"}, {"path": "b.py"}]
    stops = [run.call("read_file", known[n % 2], {"ok": True, "text": known[n % 2]["path"]}) for n in range(17)]
    assert run.hints == [8] and stops[:16] == [None] * 16 and stops[16]


def test_failing_in_the_same_way_with_other_arguments_is_no_progress() -> None:
    run = _Run()
    stops = [run.call("edit_file_atomic", {"old": n}, {"ok": False, "error": "old_string not found"}) for n in range(16)]
    assert stops[-1]


def test_doing_and_undoing_an_edit_is_no_progress() -> None:
    run = _Run()
    stops = [run.call("edit_file_atomic", {"new": n % 2}, {"ok": True}) for n in range(17)]
    assert stops[-1]


def test_long_work_that_moves_is_never_stopped() -> None:
    run = _Run()
    for n in range(400):
        assert run.call("edit_file_atomic", {"new": n}, {"ok": True}) is None
        assert run.call("bash", {"command": "pytest a.py"}, {"ok": True, "out": "1 failed in 0.1s"}) is None
    assert not run.hints


def test_long_reading_only_brings_a_question() -> None:
    run = _Run()
    assert not any(run.call("read_file", {"path": n}, {"ok": True, "text": n}) for n in range(130))
    assert run.hints == [60, 120]


def test_waiting_for_a_long_command_is_allowed() -> None:
    run = _Run()
    assert not any(run.call("check_background_task", {"pid": 5}, {"running": True}) for _ in range(80))
    assert not run.hints


def test_nothing_happens_without_calls() -> None:
    history = [{"role": "user", "content": "hello"}]
    assert note_progress(SimpleNamespace(), history) is history
    assert note_progress(None, history) is history

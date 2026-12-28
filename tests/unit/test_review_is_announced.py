"""TUI-1: the reviewer announces itself on the event bus while it thinks.

The reviewer call takes 10 to 45 seconds and the TUI used to look frozen.
``review_change`` and ``after_review`` publish the existing ``AgentStatus``
event — ``node="reviewer"`` — with a fixed text before the call and the
result in plain words afterwards.  A failure of the bus never stops the run,
and nothing of the task, the code or the answer reaches the event.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest

from src.core.messaging.event_types import AgentStatus
from src.core.orchestration.graph import reviewer, second_opinion
from src.core.orchestration.graph.reviewer import review_change
from src.core.orchestration.graph.second_opinion import after_review, remember_version

CHANGE = {"a_dot_py": ("x = 1\n", "if x:\n    y = 2\n    z = 3\n")}
NO_PROBLEMS = "CHECK: a | b | does it\nNO PROBLEMS"
TWO_PROBLEMS = (
    "PROBLEM: src/shop.py:2\nTASK SAYS: sum the items\nWHEN: total([])\n"
    "EXPECTED: 0\nACTUAL: raises\n\n"
    "PROBLEM: src/other.py:5\nTASK SAYS: sum the items\nWHEN: total(None)\n"
    "EXPECTED: 0\nACTUAL: None\n"
)


class _Bus:
    """A fake event bus that keeps every published event."""

    def __init__(self) -> None:
        self.events: List[Any] = []

    def publish_typed(self, event: Any) -> None:
        self.events.append(event)


class _BrokenBus:
    def publish_typed(self, event: Any) -> None:
        raise RuntimeError("the bus is down")


@pytest.fixture
def run(monkeypatch, tmp_path):
    def make(**files):
        before = []
        for name, (old, new) in files.items():
            name = name.replace("__", "/").replace("_dot_", ".")
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(new, encoding="utf-8")
            before.append(SimpleNamespace(path=name, content=old, exists=old is not None))
        manager = SimpleNamespace(_load_snapshot_data=lambda _: (before, {}))
        return SimpleNamespace(working_dir=str(tmp_path), rollback_manager=manager, _step_snapshot_id="s")

    return make


def _answers(monkeypatch, *answers):
    left = list(answers)

    async def ask(*_args, **_kwargs):
        item = left.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(reviewer, "ask_reviewer", ask)
    return left


def _announced(bus: _Bus) -> list:
    """The (status, node, task) of every published event, in order."""
    return [(event.status, event.node, event.task) for event in bus.events]


# ── review_change ───────────────────────────────────────────────────────────


def test_review_announces_before_and_after(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    _answers(monkeypatch, NO_PROBLEMS)

    review = asyncio.run(review_change(orch, "Do it"))
    assert review is not None and review.problems == ()
    assert _announced(bus) == [
        ("working", "reviewer", "Reviewing the change"),
        ("working", "reviewer", "Review: no problems"),
    ]


def test_review_announces_the_number_of_points(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    _answers(monkeypatch, TWO_PROBLEMS)

    review = asyncio.run(review_change(orch, "sum the items"))
    assert review is not None and len(review.problems) == 2
    assert _announced(bus)[-1] == ("working", "reviewer", "Review: 2 points to check")


def test_a_failed_review_announces_both_texts(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    _answers(monkeypatch, OSError("connection refused"))

    assert asyncio.run(review_change(orch, "Do it")) is None
    assert _announced(bus) == [
        ("working", "reviewer", "Reviewing the change"),
        ("working", "reviewer", "No review this time"),
    ]


def test_an_unusable_answer_announces_no_review(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    _answers(monkeypatch, "Hm.", "Hm.")

    assert asyncio.run(review_change(orch, "Do it")) is None
    assert _announced(bus)[-1] == ("working", "reviewer", "No review this time")


def test_a_broken_bus_never_stops_the_review(run, monkeypatch):
    orch = run(**CHANGE)
    orch.event_bus = _BrokenBus()
    _answers(monkeypatch, NO_PROBLEMS)

    review = asyncio.run(review_change(orch, "Do it"))
    assert review is not None and review.problems == ()


def test_a_run_without_a_bus_works_as_before(run, monkeypatch):
    orch = run(**CHANGE)  # no event_bus at all
    _answers(monkeypatch, NO_PROBLEMS)

    assert asyncio.run(review_change(orch, "Do it")).problems == ()


def test_the_event_holds_no_task_no_code_no_answer(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    _answers(monkeypatch, TWO_PROBLEMS)
    asyncio.run(review_change(orch, "sum the items and never return None"))

    fixed = {"Reviewing the change", "Review: 2 points to check", "Review: no problems", "No review this time"}
    assert {event.task for event in bus.events} <= fixed
    for event in bus.events:
        assert isinstance(event, AgentStatus) and event.node == "reviewer"


def test_no_call_means_no_announcement(run, monkeypatch):
    """Without a change there is no call, so the status line stays quiet."""
    orch = run()  # no files changed
    bus = _Bus()
    orch.event_bus = bus
    left = _answers(monkeypatch, NO_PROBLEMS)

    review = asyncio.run(review_change(orch, "Do it"))
    assert review is not None and review.problems == ()
    assert bus.events == [] and left == [NO_PROBLEMS]


# ── after_review: the second opinion ────────────────────────────────────────


def test_opinion_announces_comparing_and_the_result(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    remember_version(orch)
    (Path(orch.working_dir) / "a.py").write_text("if x:\n    y = 3\n    z = 4\n", encoding="utf-8")
    _answers(monkeypatch, "VERDICT: KEEP\nCHECK: a | b | does it")

    assert asyncio.run(after_review(orch, "Do it", [])) is None
    assert _announced(bus) == [
        ("working", "reviewer", "Comparing both versions"),
        ("working", "reviewer", "Review: no problems"),
    ]


def test_opinion_going_back_announces_a_point(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    remember_version(orch)
    (Path(orch.working_dir) / "a.py").write_text("if x:\n    y = 3\n    z = 4\n", encoding="utf-8")
    _answers(monkeypatch, "VERDICT: GO BACK\nTASK SAYS: never return None\nWHY: it does")

    result = asyncio.run(after_review(orch, "sum the items and never return None", []))
    assert result is not None and "Go back" in result
    assert _announced(bus)[-1] == ("working", "reviewer", "Review: 1 point to check")


def test_a_failed_opinion_announces_both_texts(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    remember_version(orch)
    (Path(orch.working_dir) / "a.py").write_text("if x:\n    y = 3\n    z = 4\n", encoding="utf-8")
    _answers(monkeypatch, OSError("connection refused"))

    assert asyncio.run(after_review(orch, "Do it", [])) is None
    assert _announced(bus) == [
        ("working", "reviewer", "Comparing both versions"),
        ("working", "reviewer", "No review this time"),
    ]


def test_opinion_without_a_difference_stays_quiet(run, monkeypatch):
    orch = run(**CHANGE)
    bus = _Bus()
    orch.event_bus = bus
    remember_version(orch)  # nothing changes after the version was remembered
    left = _answers(monkeypatch, "VERDICT: KEEP")

    assert asyncio.run(after_review(orch, "Do it", [])) is None
    assert bus.events == [] and left == ["VERDICT: KEEP"]

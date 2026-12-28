"""A review must not spoil good work, and must not cost good repairs (FA26-56)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple

import pytest

from src.core import config_loader
from src.core.inference import llm_manager
from src.core.orchestration.graph.quality_steps import accept_or_ask
from src.core.orchestration.graph.reviewer import REVIEW_MARK, describe_change
from src.core.orchestration.graph.second_opinion import parse_verdict, tried_first

TASK = "popen drops the environment. Expected: honor an explicit env (only build the default when none is given)."
OLD = "def popen(env=None):\n    env = build()\n    return run(env)\n"
RIGHT = "def popen(env=None):\n    if env is None:\n        env = build()\n    return run(env)\n"
SPOILED = "def popen(env=None):\n    env = {**build(), **(env or {})}\n    return run(env)\n"
PROBLEM = "PROBLEM: a.py:2\nTASK SAYS: popen drops the environment\nWHEN: env={}\nEXPECTED: path added\nACTUAL: not added"
GO_BACK = 'VERDICT: GO BACK\nTASK SAYS: "only build the default when none is given"\nWHY: it always builds it.'


def _calls(number: int, tool: str, **arguments: Any) -> List[Dict[str, Any]]:
    return [
        {"role": "assistant", "tool_calls": [{"id": f"c{number}", "function": {"name": tool, "arguments": json.dumps(arguments)}}]},
        {"role": "tool", "tool_call_id": f"c{number}", "content": '{"ok": true, "result": {"returncode": 0}}'},
    ]


EDIT = _calls(1, "edit_file_atomic", path="src/a.py")
RUN = _calls(2, "bash", command="python -m pytest tests/test_a.py")
REVIEW = [{"role": "user", "content": f"Not finished yet. {REVIEW_MARK}\n\n1. ..."}]


class _World:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        (root / "src").mkdir()
        self.file = root / "src/a.py"
        self.file.write_text(RIGHT, encoding="utf-8")
        self.answers: List[str] = []
        self.prompts: List[str] = []
        item = SimpleNamespace(path="src/a.py", content=OLD, exists=True)
        self.run = SimpleNamespace(rollback_manager=SimpleNamespace(_load_snapshot_data=lambda step: ([item], {})),
                                   _step_snapshot_id="s1", working_dir=str(root), cancel_event=None)

        async def call(**kwargs: Any) -> Dict[str, Any]:
            self.prompts.append(kwargs["messages"][0]["content"])
            return {"choices": [{"message": {"role": "assistant", "content": self.answers.pop(0)}}]}

        monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: default)
        monkeypatch.setattr(llm_manager, "call_model", call)
        monkeypatch.setattr(llm_manager, "get_active_runtime_context", lambda: {"provider": "p", "model": "m"})

    def finish(self, history: List[Dict[str, Any]], *answers: str) -> Dict[str, Any]:
        self.answers = list(answers)
        return asyncio.run(accept_or_ask({"ok": True, "task_type": "mutating"}, self.run, task=TASK,
                                         history=history, turns_taken=10, turn_limit=500))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _World:
    return _World(tmp_path, monkeypatch)


def test_a_version_that_breaks_the_task_goes_back(world: _World) -> None:
    assert REVIEW_MARK in world.finish([*EDIT, *RUN], PROBLEM)["error"]
    world.file.write_text(SPOILED, encoding="utf-8")
    changed = [*EDIT, *RUN, *REVIEW, *RUN, *EDIT, *RUN]
    verdict = world.finish(changed, GO_BACK)
    assert "contradicts the task" in verdict["error"] and "only build the default when none is given" in verdict["error"]
    assert "+    if env is None:" in verdict["error"] and "File src/a.py:" in verdict["error"]
    world.file.write_text(RIGHT, encoding="utf-8")
    assert world.finish([*changed, *EDIT, *RUN])["ok"], "asked once, no further review"


def test_a_real_repair_stays(world: _World) -> None:
    world.finish([*EDIT, *RUN], PROBLEM)
    world.file.write_text(RIGHT.replace("return run(env)", "return run(dict(env))"), encoding="utf-8")
    assert world.finish([*EDIT, *RUN, *REVIEW, *RUN, *EDIT, *RUN], *["VERDICT: KEEP\nWHY: safer"] * 3)["ok"]
    assert REVIEW_MARK not in world.prompts[-1] and "PROBLEM: a.py" not in world.prompts[-1], "it does not see the review"


def test_a_rejected_review_costs_no_call(world: _World) -> None:
    world.finish([*EDIT, *RUN], PROBLEM)
    count = len(world.prompts)
    assert world.finish([*EDIT, *RUN, *REVIEW, *RUN])["ok"] and len(world.prompts) == count


def test_a_change_without_a_try_has_to_be_shown(world: _World) -> None:
    world.finish([*EDIT, *RUN], PROBLEM)
    world.file.write_text(RIGHT + "# more\n", encoding="utf-8")
    untried = [*EDIT, *RUN, *REVIEW, *EDIT, *RUN]
    assert "without trying the reported situation" in world.finish(untried, *["I am not sure."] * 3)["error"]
    assert world.finish(untried)["ok"], "asked once"


def test_a_change_that_every_opinion_keeps_needs_no_more_proof(world: _World) -> None:
    """js-template, 2026-12-28: 21 calls to undo and redo a right change (FA26-69)."""
    world.finish([*EDIT, *RUN], PROBLEM)
    world.file.write_text(RIGHT + "# more\n", encoding="utf-8")
    assert world.finish([*EDIT, *RUN, *REVIEW, *EDIT, *RUN], *["VERDICT: KEEP"] * 3)["ok"]


@pytest.mark.parametrize("answer", ["", "I am not sure.", "VERDICT: GO BACK\nTASK SAYS: old behavior must stay as it was"])
def test_without_words_of_the_task_nothing_goes_back(answer: str) -> None:
    assert parse_verdict(answer, TASK)[0] is False


def test_who_tried_first() -> None:
    cases: List[Tuple[List[Dict[str, Any]], bool]] = [
        ([*REVIEW, *RUN, *EDIT], True), ([*RUN, *REVIEW, *EDIT, *RUN], False), ([*EDIT, *RUN], True), ([*REVIEW], True)]
    assert [tried_first(history, ["src/a.py"]) for history, _ in cases] == [expected for _, expected in cases]


def test_the_reviewer_sees_the_file_around_the_change(world: _World) -> None:
    world.file.write_text("# far away\n" + "x = 1\n" * 300 + RIGHT, encoding="utf-8")
    assert "# far away" in describe_change(world.run)[0]
    world.file.write_text("# far away\n" + "x = 1  # a long line of code\n" * 9_000 + RIGHT, encoding="utf-8")
    assert len(describe_change(world.run)[0]) <= 100_100


def test_a_short_sentence_of_the_task_counts() -> None:
    task = "Coupons add up. Shipping is never discounted."
    assert parse_verdict("VERDICT: GO BACK\nTASK SAYS: Shipping is never discounted.", task)[0]
    assert not parse_verdict("VERDICT: GO BACK\nTASK SAYS: never discounted", task)[0]
    assert not parse_verdict("VERDICT: GO BACK\nTASK SAYS: shipping is always discounted", task)[0]


def test_the_checks_come_before_the_verdict() -> None:
    answer = "CHECK: only build the default | version 1: does it | version 2: breaks it\n" + GO_BACK
    assert parse_verdict(answer, TASK) == (True, '"only build the default when none is given"')


def test_a_word_that_is_overlooked_once_is_found_later(world: _World) -> None:
    world.finish([*EDIT, *RUN], PROBLEM)
    world.file.write_text(SPOILED, encoding="utf-8")
    verdict = world.finish([*EDIT, *RUN, *REVIEW, *RUN, *EDIT, *RUN], "VERDICT: KEEP", "VERDICT: KEEP", GO_BACK)
    assert "contradicts the task" in verdict["error"]

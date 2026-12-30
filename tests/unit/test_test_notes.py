"""S4: test notes for each change.

The ticket's done-when, as a test: the notes of a run with one test that was
skipped, one scenario without a test and one failed check say exactly that.
With it the traps of the ticket: a test that did not run is not "tested", no
secrets, the words are for a tester who does not know the code, and the
notes of the same task are written over.  The matching of a check to a test
is crude and the crudeness is a test here.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional

from src.core.orchestration.graph.reviewer import Review, parse_review, read_checks
from src.core.orchestration.task_receipt import build_task_receipt
from src.core.security.change_review.areas import Change, areas_of
from src.core.security.change_review.questions import parse_answers, questions_of
from src.core.security.change_review.test_notes import (
    build_test_notes,
    jira_text,
    latest_note,
    read_latest,
    write_test_notes,
)

_FASTAPI = 'from fastapi import FastAPI\n\napp = FastAPI()\n\n\n@app.get("/orders/{order_id}")\ndef get_order(order_id: int):\n    return order(order_id)\n'


def _orch(root: Path, *snapshots: SimpleNamespace, review: Optional[Review] = None, answers: Optional[List] = None) -> SimpleNamespace:
    orch = SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )
    if review is not None:
        orch._quality_steps_reviewed = ("s", 1, review)  # the attribute quality_steps._review sets
    if answers is not None:
        orch._change_review_answers = ("s", answers)
    return orch


def _snap(path: str, before: Optional[str]) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=True)


def _pytest_history(stdout: str, *, returncode: int = 0, command: str = "python -m pytest tests/") -> List:
    """One test run in the history: a bash call and its tool reply."""
    return [
        {
            "role": "assistant",
            "tool_calls": [{"id": "c1", "function": {"name": "bash", "arguments": json.dumps({"command": command})}}],
        },
        {
            "role": "tool",
            "tool_call_id": "c1",
            "content": json.dumps({"ok": True, "result": {"returncode": returncode, "stdout": stdout}}),
        },
    ]


# --- the done-when ---


def test_the_notes_of_a_run_say_exactly_what_happened(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(
        tmp_path,
        _snap("main.py", None),
        review=Review(
            problems=(
                "TASK SAYS: a foreign user is refused\n"
                "WHEN: someone who does not own the order asks for it\n"
                "EXPECTED: the address refuses it\n"
                "ACTUAL: the order is shown",
            ),
            checks=("the orders route refuses a foreign user | it shows the order to anyone | breaks it",),
        ),
    )
    history = _pytest_history("4 passed, 1 skipped in 1.2s\ntests/test_orders.py::test_something SKIPPED\n")
    notes = build_test_notes(orch, task="add an orders route", history=history)
    assert notes is not None
    md = notes.markdown
    # The test that was skipped did not run, so it is not "tested".
    assert "tests/test_orders.py::test_something — it was skipped" in md
    # The scenario without a test is named as such.
    assert "no test of the project covers it" in md
    assert "someone else" in md
    # The failed check says exactly that: broken, and no test names it.
    assert "breaks it" in md
    assert "no test of this run names this point" in md
    # And the test that ran is "tested", with its own result.
    assert "Ran python -m pytest tests/ — passed (4 passed, 1 skipped)" in md


# --- the traps of the ticket ---


def test_a_run_without_changed_source_gets_no_notes(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("a doc\n", encoding="utf-8")
    orch = _orch(tmp_path, _snap("README.md", "old doc\n"))
    assert build_test_notes(orch, task="fix the docs", history=[]) is None
    assert write_test_notes(orch, task="fix the docs", history=[]) is None
    assert not (tmp_path / ".codingAgent" / "test-notes").exists()


def test_a_test_that_ran_is_tested_and_the_files_it_did_not_name_are_not(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    (tmp_path / "other.py").write_text("x = 1\n", encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None), _snap("other.py", None))
    notes = build_test_notes(orch, task="add routes", history=_pytest_history("2 passed in 0.1s\n"))
    assert notes is not None
    assert "Ran python -m pytest tests/ — passed (2 passed)" in notes.markdown
    assert "main.py — no test run of this run named it" in notes.markdown
    assert "other.py — no test run of this run named it" in notes.markdown
    assert "it was skipped" not in notes.markdown
    assert notes.part["tested"] == 1


def test_a_secret_in_the_task_is_removed_from_the_notes(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))
    secret = "sk-" + "a1b2c3d4e5f6g7h8i9j0"
    notes = build_test_notes(orch, task=f"add a route that uses {secret}", history=[])
    assert notes is not None
    assert secret not in notes.markdown
    assert secret not in notes.file
    assert "[REDACTED]" in notes.markdown


def test_at_most_five_steps_are_given_to_try_by_hand(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    problems = tuple(
        f"TASK SAYS: t{n}\nWHEN: situation {n}\nEXPECTED: see {n}\nACTUAL: wrong {n}" for n in range(1, 7)
    )
    orch = _orch(tmp_path, _snap("main.py", None), review=Review(problems=problems))
    notes = build_test_notes(orch, task="add routes", history=[])
    assert notes is not None
    assert notes.markdown.count("You should see:") == 5


def test_the_notes_of_the_same_task_are_written_over(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))
    first = write_test_notes(orch, task="add an orders route", history=[])
    assert first is not None
    (tmp_path / "main.py").write_text(_FASTAPI + "\n# a second change\n", encoding="utf-8")
    second = write_test_notes(orch, task="add an orders route", history=[])
    assert second is not None
    assert first.file == second.file
    assert len(list((tmp_path / ".codingAgent" / "test-notes").glob("*.md"))) == 1
    assert read_latest(tmp_path) == second.markdown


def test_the_last_note_is_the_last_one(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))
    write_test_notes(orch, task="alpha task", history=[])
    write_test_notes(orch, task="beta task", history=[])
    folder = tmp_path / ".codingAgent" / "test-notes"
    older, newer = folder / "alpha-task.md", folder / "beta-task.md"
    os.utime(older, (0, 0))
    assert latest_note(tmp_path) == newer
    os.utime(newer, (0, 0))
    assert latest_note(tmp_path) == older


def test_the_notes_in_the_format_of_jira(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))
    notes = build_test_notes(orch, task="add routes", history=[])
    assert notes is not None
    text = jira_text(notes.markdown)
    assert "h2. What was asked" in text
    assert "h2. Not tested" in text
    assert "* " in text  # its bullets are Jira bullets
    assert "## " not in text  # no markdown header is left


def test_a_run_without_a_review_says_so(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))
    notes = build_test_notes(orch, task="add routes", history=[])
    assert notes is not None
    assert "The reviewer left no checks for this run." in notes.markdown


def test_the_open_questions_and_the_design_question_are_in_the_notes(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    answers = parse_answers("1. OPEN | no check of ownership anywhere", questions_of(areas_of([Change("main.py", None, _FASTAPI)])))
    orch = _orch(tmp_path, _snap("main.py", None), answers=answers)
    notes = build_test_notes(orch, task="add an orders route", history=[])
    assert notes is not None
    md = notes.markdown
    assert "Missing: no check of ownership anywhere" in md
    assert "A06 Insecure Design" in md  # the design question stands for the owner
    assert notes.part["open_questions"] >= 1


# --- the TUI /notes command, the way its user gets it ---


def _fake_app(orch: SimpleNamespace) -> tuple:
    """A minimal host of the slash mixin: the mounted widgets and the notices."""
    from tui.tui_src.ui._slash_session_commands_mixin import _SlashSessionCommandsMixin

    mounted: list = []
    notified: list = []

    class _FakeApp:
        _bridge = SimpleNamespace(_orchestrator=orch)

        async def _mount_chat_widget(self, widget: object) -> None:
            mounted.append(widget)

        def notify(self, message: str, severity: str | None = None) -> None:
            notified.append((message, severity))

    return mounted, notified, _FakeApp(), _SlashSessionCommandsMixin


def test_the_tui_notes_command_shows_the_last_note(tmp_path: Path) -> None:
    import asyncio

    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))
    write_test_notes(orch, task="add an orders route", history=[])
    mounted, notified, app, mixin = _fake_app(orch)
    asyncio.run(mixin.__dict__["_slash_notes"](app))
    assert not notified
    assert len(mounted) == 1
    content = str(getattr(mounted[0], "_Static__content", ""))
    assert "Test notes of the last run" in content
    assert "add an orders route" in content


def test_the_tui_notes_command_says_when_there_are_none(tmp_path: Path) -> None:
    import asyncio

    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))  # no notes were ever written
    mounted, notified, app, mixin = _fake_app(orch)
    asyncio.run(mixin.__dict__["_slash_notes"](app))
    assert not mounted
    assert notified and "No test notes yet" in notified[0][0]


# --- the wiring ---


def test_the_receipt_carries_the_notes_and_without_an_orchestrator_it_does_not(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", None))
    state = {
        "task": "add an orders route",
        "history": _pytest_history("4 passed, 1 skipped in 1.2s\n"),
        "modified_files": ["main.py"],
    }
    receipt = build_task_receipt(result={}, final_state=state, orchestrator=orch)
    part = receipt.get("test_notes")
    assert isinstance(part, dict)
    assert part["file"] == ".codingAgent/test-notes/add-an-orders-route.md"
    assert (tmp_path / ".codingAgent" / "test-notes" / "add-an-orders-route.md").is_file()
    assert part["tested"] == 1
    assert "test_notes" not in build_task_receipt(result={}, final_state=state)


def test_the_reviewer_carries_its_check_lines_for_the_notes() -> None:
    text = "CHECK: only without env | merges PATH | does it\nCHECK: honor env | copies it | does it\nNO PROBLEMS"
    review = parse_review(text)
    assert review is not None
    assert len(review.checks) == 2
    assert "only without env" in review.checks[0]
    assert read_checks(text) is not None
    assert read_checks(text) is not None and read_checks(text).checks  # type: ignore[union-attr]

"""What the first real run without a window showed (2026-12-31): HL-9, HL-10 and HL-11."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration.graph.untried_conditions import files_of_the_run, is_own_note
from src.core.security.change_review.areas import Change, areas_of
from src.core.security.change_review.questions import _alone, parse_answers, prove, questions_of

_SIGN_IN = "def login(user, session_token):\n    return check(user, session_token)\n"


# --- HL-9 -----------------------------------------------------------------------


def test_the_stream_shows_a_call_that_was_refused(tmp_path):
    from src.cli.headless_stream import StreamJsonEmitter
    from src.core.orchestration.orchestrator import Orchestrator

    orch = Orchestrator(working_dir=str(tmp_path), trusted=True, answers_possible=False, defer_provider_probe=True)
    out = io.StringIO()
    emitter = StreamJsonEmitter(out)
    emitter.attach(orch.event_bus)
    try:
        answer = orch.execute_tool({"name": "bash", "arguments": {"command": "git push origin my-private-branch"}})
    finally:
        emitter.detach()
        orch.close()
    assert answer.get("ok") is False
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    refused = [line for line in lines if line.get("reason") == "refused"]
    assert [(line["type"], line["tool"], line["ok"]) for line in refused] == [("tool_end", "bash", False)]
    assert "my-private-branch" not in out.getvalue()


# --- HL-10 ----------------------------------------------------------------------


def test_the_notes_of_the_agent_are_no_change_of_the_project():
    snaps = [SimpleNamespace(path=name, content="", exists=False) for name in
             (".codingAgent/TODO.md", ".codingAgent\\todo.json", ".codingAgent/TODO.md.bak.1798715295710", "TODO.md", ".codingAgent/settings.json", "app.py")]
    orch = SimpleNamespace(_step_snapshot_id="s", rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (snaps, {})))
    assert [name for name, _before in files_of_the_run(orch)] == ["TODO.md", ".codingAgent/settings.json", "app.py"]
    assert is_own_note("C:\\work\\p\\.codingAgent\\TODO.md") and not is_own_note("docs/TODO.md")


def test_the_receipt_does_not_name_the_notes_of_the_agent(tmp_path):
    from src.core.orchestration.task_receipt import build_task_receipt

    receipt = build_task_receipt(
        result={"ok": True}, final_state={"modified_files": [str(tmp_path / "app.py"), str(tmp_path / ".codingAgent" / "TODO.md")]}
    )
    assert [Path(name).name for name in receipt["files"]] == ["app.py"]


# --- HL-11 ----------------------------------------------------------------------


def _ask(tmp_path: Path, name: str, text: str, answer: str):
    (tmp_path / name).write_text(text, encoding="utf-8")
    areas = areas_of([Change(name, None, text)])
    questions = questions_of(areas, {name: text})
    assert questions, "the word is a place"
    return [_alone(prove(item, tmp_path, [name]), areas) for item in parse_answers(answer, questions)]


def test_a_question_that_does_not_fit_can_be_answered(tmp_path):
    """The reviewer wrote "there is no sign-in code" and still had to say that something is open."""
    answers = _ask(tmp_path, "count.py", "def total(rows):\n    return sum(rows.billed_token for rows in rows)\n",
                   "1. NONE | sum(rows.billed_token for rows in rows)")
    assert [answer.safe for answer in answers] == [True], answers


@pytest.mark.parametrize(
    "answer", ["1. NONE | there is no such code", "1. NONE |", "1. NONE | ( )"]
)
def test_without_the_code_of_the_place_it_stays_open(tmp_path, answer):
    answers = _ask(tmp_path, "count.py", "def total(rows):\n    return sum(rows.billed_token for rows in rows)\n", answer)
    assert not answers[0].safe and answers[0].doubt


def test_real_sign_in_code_beside_it_stays_open(tmp_path):
    text = "def total(rows):\n    return sum(rows.billed_token for rows in rows)\n\n\n" + _SIGN_IN
    answers = _ask(tmp_path, "count.py", text, "1. NONE | sum(rows.billed_token for rows in rows)")
    assert not answers[0].safe and "such a place too" in answers[0].doubt


def test_a_new_route_is_a_route_whatever_the_reviewer_says(tmp_path):
    text = 'from flask import Flask\n@app.route("/orders/<int:id>")\ndef get_order(id):\n    return order(id)\n'
    answers = _ask(tmp_path, "app.py", text, '1. NONE | @app.route("/orders/<int:id>")')
    assert not answers[0].safe

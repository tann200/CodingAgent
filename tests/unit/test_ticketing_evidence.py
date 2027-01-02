"""AU-6: evidence-driven closure — red-first pins.

Acceptance (docs/TASKLIST.md, AU-6): a ticket marked done without
evidence → the driver rejects, retries; the evidence file must exist on
disk at closure time; the per-ticket report renders what was done, the
verify verdict, and the evidence path; the summary report renders at
run end.  Unit tests for closure validation.

Enforcement design (recorded in NIGHT-5): the driver's decision
function (``ticket_progress.judge_run``) calls the plugin's ``evidence``
module — a ticket that declares ``evidence`` and is judged done while
the file is missing is rejected: the artifact mark is undone, the
failure is recorded, and the loop retries.  A ticket that declares no
evidence closes as before — the planning-time norm that every ticket
carries evidence is AU-7's intake slice; here the report makes the
status visible instead of silently passing.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core import config_loader
from src.plugins.ticketing.schema import normalize_ticket_step
from src.tools._todo_tickets import render_todo_markdown
from src.tools.todo_tools import manage_todo

PLUGIN_ENTRY = "src.plugins.ticketing"


@pytest.fixture(autouse=True)
def ticketing_plugin_enabled(monkeypatch):
    """These tests live in the ticketing plugin's world (ticket-dict
    steps); enable it file-wide.  The real ``get`` is wrapped so other
    config keys keep their real values."""
    real_get = config_loader.get

    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return [PLUGIN_ENTRY]
        return real_get(key, default, *args, **kwargs)

    monkeypatch.setattr(config_loader, "get", fake_get)


def _args(workdir: str, **overrides: Any) -> SimpleNamespace:
    base = dict(
        workdir=workdir,
        goal_file=None,
        approve=None,
        approve_bash=None,
        retries=2,
        max_blocks=1,
        max_tickets=0,
        timeout=5,
        provider=None,
        model=None,
        dry_run=False,
    )
    return SimpleNamespace(**{**base, **overrides})


# --- closure validation ----------------------------------------------------


def test_closure_error_requires_the_declared_evidence_file(tmp_path):
    from src.plugins.ticketing.evidence import closure_error

    step = {"description": "x", "ticket_id": "T-001", "evidence": "ev/result.log"}
    # Declared but missing on disk: the closure claim has no artifact.
    err = closure_error(str(tmp_path), step)
    assert err is not None
    assert "ev/result.log" in err

    # The evidence file exists: closure is valid.
    (tmp_path / "ev").mkdir()
    (tmp_path / "ev" / "result.log").write_text("all green", encoding="utf-8")
    assert closure_error(str(tmp_path), step) is None

    # No declared evidence: nothing to enforce (AU-7 owns the norm).
    plain = {"description": "x", "ticket_id": "T-002"}
    assert closure_error(str(tmp_path), plain) is None


def test_declared_evidence_must_be_a_file_not_a_directory(tmp_path):
    from src.plugins.ticketing.evidence import closure_error

    (tmp_path / "ev").mkdir()  # a directory is not an evidence artifact
    err = closure_error(str(tmp_path), {"ticket_id": "T-001", "evidence": "ev"})
    assert err is not None
    assert "ev" in err


# --- the per-ticket report --------------------------------------------------


def test_ticket_report_renders_done_verify_and_evidence(tmp_path):
    from src.plugins.ticketing.evidence import render_ticket_report

    step = {
        "description": "Ship the widget",
        "ticket_id": "T-001",
        "acceptance_criteria": ["widget ships"],
        "evidence": "ev/result.log",
    }
    (tmp_path / "ev").mkdir()
    (tmp_path / "ev" / "result.log").write_text("ok", encoding="utf-8")
    path = render_ticket_report(str(tmp_path), step, done=True, failure=None)
    assert path == tmp_path / "docs" / "tickets" / "T-001-report.md"
    text = path.read_text(encoding="utf-8")
    assert "Ship the widget" in text
    assert "ev/result.log" in text
    assert "widget ships" in text

    # A rejected closure says so in the report.
    path = render_ticket_report(str(tmp_path), step, done=False, failure="evidence missing")
    text = path.read_text(encoding="utf-8")
    assert "evidence missing" in text


def test_ticket_report_marks_undeclared_evidence(tmp_path):
    from src.plugins.ticketing.evidence import render_ticket_report

    step = {"description": "x", "ticket_id": "T-009"}
    path = render_ticket_report(str(tmp_path), step, done=True, failure=None)
    text = path.read_text(encoding="utf-8")
    assert "not declared" in text


# --- the schema carries the field ------------------------------------------


def test_schema_preserves_the_evidence_field():
    step, err = normalize_ticket_step(
        {"description": "x", "evidence": "  ev/result.log  "}, 0
    )
    assert err is None
    assert step is not None
    assert step["evidence"] == "ev/result.log"

    step, err = normalize_ticket_step({"description": "x", "evidence": 42}, 1)
    assert step is None
    assert "evidence" in err

    # The TODO.md renderer shows the evidence path.
    md_step = {"description": "x", "evidence": "ev/result.log"}
    lines = render_todo_markdown([md_step])
    assert any("ev/result.log" in line for line in lines)


# --- the driver: reject, retry, complete ------------------------------------


def test_driver_rejects_closure_without_evidence_and_retries(tmp_path):
    from src.cli.ticket_loop import run_ticket_loop

    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")
    state = {"ticket_attempt": 0}
    seen_prompts: list = []

    def fake_spawn(cmd, cwd, timeout):
        prompt = cmd[cmd.index("--task") + 1]
        seen_prompts.append(prompt)
        if prompt.startswith("[TICKET-LOOP PLANNING]"):
            manage_todo(
                "create",
                cwd,
                goal="Ship the widget",
                steps=[
                    {
                        "description": "Step A",
                        "acceptance_criteria": ["A ok"],
                        "verify": ["python -c print(1)"],
                        "evidence": "ev/result.log",
                    }
                ],
            )
            return 0
        # A ticket run: mark the step done, like the agent would.
        steps = json.loads((Path(cwd) / ".codingAgent" / "todo.json").read_text())
        for i, s in enumerate(steps):
            status = s.get("status") or ("done" if s.get("done") else "pending")
            if status not in ("done", "verified", "blocked"):
                manage_todo("check", cwd, step_id=i)
                break
        if state["ticket_attempt"] >= 1:
            # The second ticket run writes the evidence artifact; the
            # first run marks done without it and gets rejected.
            (Path(cwd) / "ev").mkdir(exist_ok=True)
            (Path(cwd) / "ev" / "result.log").write_text("all green", encoding="utf-8")
        state["ticket_attempt"] += 1
        return 0

    rc = run_ticket_loop(_args(str(tmp_path), goal_file=str(goal)), spawn_fn=fake_spawn)
    assert rc == 0, "the retry with evidence must close the ticket"
    # The first closure claim was rejected: the retry's prompt carried the
    # rejection reason.
    ticket_prompts = [p for p in seen_prompts if not p.startswith("[TICKET-LOOP PLANNING]")]
    assert len(ticket_prompts) >= 2
    assert "evidence" in ticket_prompts[1].lower()
    # The per-ticket report and the run-end summary rendered.
    report = tmp_path / "docs" / "tickets" / "T-001-report.md"
    assert report.exists()
    assert "ev/result.log" in report.read_text(encoding="utf-8")
    summary = tmp_path / "docs" / "tickets" / "summary.md"
    assert summary.exists()
    assert "T-001" in summary.read_text(encoding="utf-8")

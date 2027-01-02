"""What the ticket loop remembers about each ticket, and how it judges a run.

The plan belongs to the loop: a run may tick off its own ticket, but it cannot
change the plan, its checks or the state of other tickets.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Optional, Sequence

from src.cli.ticket_checks import CheckFn, all_passed, describe_failures
from src.plugins.ticketing.evidence import closure_error, render_ticket_report
from src.tools._todo_tickets import TODO_ARTIFACT_OK, load_todo_json_strict
from src.tools.todo_tools import _save_todo

Ledger = Dict[str, Any]


def step_status(step: Dict[str, Any]) -> str:
    status = step.get("status")
    if status:
        return str(status)
    return "done" if step.get("done") else "pending"


def section(ledger: Ledger, name: str) -> Dict[str, Any]:
    """A part of the ledger with one entry per ticket."""
    if not isinstance(ledger.get(name), dict):
        ledger[name] = {}
    part: Dict[str, Any] = ledger[name]
    return part


def note_before_work(ledger: Ledger, tid: str, commands: Sequence[str], check: Optional[CheckFn], workdir: str) -> None:
    """Run the checks once before the first attempt: they should fail now.

    A check that already passes says nothing about the work, so then the model must
    also tick the ticket off.  A failing one shows the model where to start.
    """
    before = section(ledger, "before")
    if check is None or not commands or tid in before:
        return
    results = check(commands, workdir)
    before[tid] = all_passed(results)
    if not before[tid]:
        section(ledger, "failures")[tid] = describe_failures(results)


def note_failure(ledger: Ledger, tid: str, text: str) -> None:
    section(ledger, "failures")[tid] = text


def judge_run(
    ledger: Ledger,
    plan: List[Dict[str, Any]],
    step_id: int,
    commands: Sequence[str],
    exit_code: int,
    check: Optional[CheckFn],
    workdir: str,
) -> bool:
    """Decide whether the ticket is done and write that down.  True when done.

    AU-6: a declared evidence artifact must exist on disk at closure — a
    done claim without it is rejected (the mark is undone, the failure is
    recorded, and the loop re-runs the ticket).
    """
    fresh, status, _detail = load_todo_json_strict(workdir)
    if status != TODO_ARTIFACT_OK:
        return False  # The loop reports the broken file; never write over it.
    tid = str(plan[step_id].get("ticket_id") or f"step-{step_id}")
    mine = next((s for s in fresh if isinstance(s, dict) and s.get("ticket_id") == tid), None)
    ticked = mine is not None and step_status(mine) in ("done", "verified")

    failures = section(ledger, "failures")
    failures.pop(tid, None)
    if commands and check is not None:
        results = check(commands, workdir)
        done = all_passed(results) and (ticked or not section(ledger, "before").get(tid, False))
        if not all_passed(results):
            failures[tid] = describe_failures(results)
        elif not done:
            failures[tid] = "The commands passed before the work as well, and the ticket was not ticked off."
        new_status = "verified"
    else:
        done = ticked and (bool(commands) or exit_code == 0)
        new_status = "done"
        if not done:
            failures[tid] = f"The run ended with exit code {exit_code}; ticked off: {'yes' if ticked else 'no'}."

    # AU-6: evidence-driven closure — a ticket judged done while its
    # declared evidence artifact is missing is rejected: done=False keeps
    # the "pending" write (the mark is undone), the failure lands in the
    # retry prompt, and the loop re-runs the ticket.
    if done:
        ev_error = closure_error(workdir, plan[step_id])
        if ev_error is not None:
            done = False
            failures[tid] = ev_error
    section(ledger, "runs").setdefault(tid, []).append({"exit_code": exit_code, "passed": done})

    steps = deepcopy(plan)
    if mine is not None and step_status(mine) == "blocked" and not done:
        steps[step_id].update(status="blocked", blocked_reason=mine.get("blocked_reason", ""))
    else:
        steps[step_id].update(status=new_status if done else "pending", done=done)
    _save_todo(workdir, steps)
    render_ticket_report(workdir, steps[step_id], done=done, failure=failures.get(tid))
    return done


__all__ = ["judge_run", "note_before_work", "note_failure", "section", "step_status"]

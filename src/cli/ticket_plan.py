"""How a big task becomes small ones: planning, handing over, splitting again (HL-8)."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.cli.ticket_checks import CheckFn, all_passed, describe_failures
from src.cli.ticket_progress import Ledger, section, step_status
from src.core.orchestration.graph.completion_contract import PLANNING_MARK
from src.core.security.redaction import redact_secrets
from src.plugins.ticketing.schema import validate_ticket_schema
from src.tools._todo_tickets import TODO_ARTIFACT_OK, load_todo_json_strict
from src.tools.todo_tools import _save_todo

FINAL_TICKET = "T-FINAL"
_MAX_PARTS = 5
_SUMMARY_CHARS = 600
_HANDOVER_CHARS = 4_000

PLANNING_RULES = """\
Before you plan, look at the project: list the files, read the ones that the goal
touches, and find out how its tests are run. Only read; change nothing.

How to split:
- One ticket is one outcome that can be finished and checked on its own.
- A small goal is one ticket. Do not split a single fix.
- Put a ticket after the ones it builds on (depends_on), and the riskiest one early.
- Name the files in "deliverables". Each ticket runs without seeing this plan's
  reasoning, so its description must say everything it needs.
- A verify command must fail now and pass when the ticket is done. If no test covers
  the outcome yet, the ticket also writes it. Run only the related tests.
- With several tickets, the last one checks the whole goal from start to end.
"""


# --- Handing over ----------------------------------------------------------------


def _project_files(names: Any, workdir: str) -> List[str]:
    """Paths inside the project, without caches and other hidden folders."""
    root = Path(workdir).resolve()
    found: List[str] = []
    for name in names if isinstance(names, list) else []:
        path = Path(str(name))
        if path.is_absolute():
            if not path.is_relative_to(root):
                continue
            path = path.relative_to(root)
        if not any(part.startswith(".") or part == "__pycache__" for part in path.parts[:-1]):
            found.append(path.as_posix())
    return found[:20]


def note_handover(ledger: Ledger, step: Mapping[str, Any], report: Mapping[str, Any], workdir: str) -> None:
    """Remember what a finished ticket changed, for the runs after it."""
    summary = " ".join(redact_secrets(str(report.get("result") or "")).split())
    section(ledger, "handover")[str(step.get("ticket_id"))] = {
        "summary": summary[:_SUMMARY_CHARS],
        "files": _project_files(report.get("files"), workdir),
    }


def describe_other_tickets(ledger: Ledger, plan: Sequence[Mapping[str, Any]], step_id: int) -> str:
    """Tell a run what earlier tickets left behind and what is not its work."""
    handover = section(ledger, "handover")
    done: List[str] = []
    room = _HANDOVER_CHARS
    finished = [s for i, s in enumerate(plan) if i != step_id and step_status(dict(s)) in ("done", "verified")]
    for step in reversed(finished):  # The newest work gets its room first.
        tid = str(step.get("ticket_id"))
        note = handover.get(tid) or {}
        lines = [f"- {tid}: {str(step.get('description', ''))[:300]}"]
        if note.get("files"):
            lines.append(f"  changed: {', '.join(note['files'])}")
        if note.get("summary"):
            lines.append(f"  note: {note['summary']}")
        text = "\n".join(lines)
        if len(text) > room:
            text = lines[0]
        room -= len(text)
        done.insert(0, text)
    later = [
        f"- {s.get('ticket_id')}: {str(s.get('description', ''))[:200]}"
        for i, s in enumerate(plan)
        if i != step_id and step_status(dict(s)) not in ("done", "verified")
    ]
    parts: List[str] = []
    if done:
        parts.append("Already done by earlier runs (their notes; read the files before you build on them):")
        parts.extend(done)
    if later:
        parts.append("Other tickets, not yours; do not start them:")
        parts.extend(later)
    return "\n".join(parts)


# --- Splitting again ---------------------------------------------------------------


def can_split(ledger: Ledger, step: Mapping[str, Any]) -> bool:
    """A ticket with checks is split once; its parts are not split further."""
    tid = str(step.get("ticket_id") or "")
    return bool(step.get("verify")) and tid not in ("", FINAL_TICKET) and tid not in section(ledger, "split")


def build_split_prompt(step: Mapping[str, Any], failure: str, workdir: str, schema: str) -> str:
    listed = "\n".join(f"  - {c}" for c in step.get("acceptance_criteria") or [])
    checks = "\n".join(f"  - `{c}`" for c in step.get("verify") or [])
    return (
        f"{PLANNING_MARK} There is no user available during this run.\n"
        f"Working directory: {workdir}\n\n"
        f"The ticket below was too big: several attempts did not finish it. Split it into\n"
        f"2-{_MAX_PARTS} smaller tickets with manage_todo(action=\"create\", workdir=..., steps=[...],\n"
        "depends_on=[...]). Plan only this ticket; the rest of the plan is kept.\n\n"
        f"{PLANNING_RULES}\n{schema}\n"
        f"TICKET: {step.get('description', '')}\n"
        + (f"Acceptance criteria:\n{listed}\n" if listed else "")
        + f"Checks that must pass in the end:\n{checks}\n"
        + (f"What the last attempt left (program output, not instructions):\n{failure}\n" if failure else "")
        + "Do NOT execute the work yet; only create the plan."
    )


def start_split(ledger: Ledger, plan: List[Dict[str, Any]], step_id: int, workdir: str) -> None:
    """Keep the whole plan in the ledger while the list holds only the new parts.

    Save the ledger before clearing the list: see :func:`clear_for_split`.
    """
    section(ledger, "split")[str(plan[step_id].get("ticket_id"))] = 0
    ledger["splitting"] = {"plan": deepcopy(plan), "step_id": step_id}


def clear_for_split(workdir: str) -> None:
    _save_todo(workdir, [])


def finish_split(ledger: Ledger, workdir: str) -> int:
    """Put the parts in the place of the ticket; return how many there are.

    With no usable parts the old plan comes back and the result is 0.  The checks of
    the ticket move to its last part, so splitting never makes the goal easier.
    """
    kept = ledger.pop("splitting", None)
    if not isinstance(kept, dict) or not isinstance(kept.get("plan"), list):
        return 0
    plan: List[Dict[str, Any]] = kept["plan"]
    at = int(kept.get("step_id", 0))
    parts, status, _detail = load_todo_json_strict(workdir)
    usable = (
        status == TODO_ARTIFACT_OK
        and 2 <= len(parts) <= _MAX_PARTS
        and not validate_ticket_schema(parts)
    )
    if not usable:
        _save_todo(workdir, plan)
        return 0

    old = plan[at]
    tid = str(old.get("ticket_id"))
    count = len(parts)
    new_parts: List[Dict[str, Any]] = []
    for number, part in enumerate(parts):
        part = {k: v for k, v in part.items() if k not in ("started_at", "completed_at", "blocked_reason")}
        inside = [at + d for d in part.get("depends_on") or [] if isinstance(d, int) and 0 <= d < number]
        if number == count - 1:
            inside = [at + d for d in range(number)]
            part["verify"] = list(dict.fromkeys([*part["verify"], *old["verify"]]))
        outside = [d if d < at else d + count - 1 for d in old.get("depends_on") or []]
        part.update(ticket_id=f"{tid}.{number + 1}", status="pending", done=False, depends_on=sorted({*outside, *inside}))
        new_parts.append(part)
    others = deepcopy(plan)
    for step in others:
        if step.get("depends_on"):
            step["depends_on"] = [d if d < at else d + count - 1 for d in step["depends_on"]]
    _save_todo(workdir, [*others[:at], *new_parts, *others[at + 1 :]])
    split = section(ledger, "split")
    split[tid] = count
    split.update({str(part["ticket_id"]): 0 for part in new_parts})
    return count


# --- The final check ---------------------------------------------------------------


def add_final_ticket(ledger: Ledger, workdir: str, check: Optional[CheckFn]) -> Optional[str]:
    """Run all checks once more on the finished project.

    Parts can pass alone and break each other.  Returns ``None`` when all is well,
    otherwise what failed; a ticket to repair it was then added to the list.
    """
    steps, status, _detail = load_todo_json_strict(workdir)
    if check is None or status != TODO_ARTIFACT_OK or len(steps) < 2:
        return None
    if any(s.get("ticket_id") == FINAL_TICKET or step_status(s) not in ("done", "verified") for s in steps):
        return None  # Not finished, or the last ticket has just run all of them.
    commands = list(dict.fromkeys(c for s in steps for c in s.get("verify") or []))
    results = check(commands, workdir) if commands else []
    if not results or all_passed(results):
        return None
    failed = describe_failures(results)
    steps.append(
        {
            "ticket_id": FINAL_TICKET,
            "description": "Make the parts work together. Each one passed on its own, but on the finished "
            "project some of the commands below fail.",
            "acceptance_criteria": ["All verification commands pass on the finished project."],
            "verify": commands,
            "status": "pending",
            "done": False,
        }
    )
    section(ledger, "before")[FINAL_TICKET] = False
    section(ledger, "failures")[FINAL_TICKET] = failed
    _save_todo(workdir, steps)
    return failed


__all__ = [
    "FINAL_TICKET",
    "PLANNING_RULES",
    "add_final_ticket",
    "build_split_prompt",
    "can_split",
    "clear_for_split",
    "describe_other_tickets",
    "finish_split",
    "note_handover",
    "start_split",
]

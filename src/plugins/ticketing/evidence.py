"""Evidence-driven closure (AU-6): closure validation and reports.

The plan's P2/P4 principles (docs/analysis/2026-12-23-autonomy-plugin-
architecture.md): a ticket is done only when its declared verify commands
pass AND an evidence artifact exists — "done" is a claim backed by
evidence, not a model assertion.  This module owns that enforcement:

- ``closure_error(workdir, step)`` validates the ticket's declared
  ``evidence`` path at closure time: the file must exist on disk
  (relative paths resolve against the workdir).  A ticket that declares
  no evidence closes as before — the planning-time norm that every
  ticket carries evidence is AU-7's intake slice; here the report makes
  the status visible instead of silently passing.
- ``render_ticket_report`` renders the per-ticket report
  (``docs/tickets/<ticket_id>-report.md``): what was done, the verify
  verdict, the evidence path and its status.
- ``render_summary_report`` renders the run-end summary
  (``docs/tickets/summary.md``).

Self-contained at import time (stdlib only): the driver's decision
function imports this, and no core state is dragged in.  All offline —
no network, no model calls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

#: The plan's per-ticket report location ("docs/tickets/rNN-report.md or
#: equivalent"); the ticket id is the stable identifier, so reports are
#: keyed by it.
REPORTS_SUBDIR = Path("docs") / "tickets"
SUMMARY_FILENAME = "summary.md"


def evidence_path(step: Dict[str, Any]) -> Optional[str]:
    """The ticket's declared evidence artifact path, or ``None``."""
    value = step.get("evidence")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _resolve(workdir: str, declared: str) -> Path:
    path = Path(declared)
    return path if path.is_absolute() else Path(workdir) / path


def closure_error(workdir: str, step: Dict[str, Any]) -> Optional[str]:
    """Validate closure: a declared evidence artifact must exist on disk.

    Returns ``None`` when closure is valid (no evidence declared, or the
    declared file exists); otherwise a human-readable rejection reason
    naming the path.  A directory is not an evidence artifact.
    """
    declared = evidence_path(step)
    if declared is None:
        return None
    if not _resolve(workdir, declared).is_file():
        return (
            f"the ticket claims done but its evidence file is missing: "
            f"{declared} — write the artifact before marking done"
        )
    return None


def _evidence_status(workdir: str, step: Dict[str, Any]) -> str:
    declared = evidence_path(step)
    if declared is None:
        return "not declared"
    if _resolve(workdir, declared).is_file():
        return f"{declared} (exists)"
    return f"{declared} (MISSING at closure time)"


def _step_lines(step: Dict[str, Any]) -> List[str]:
    lines = [f"Description: {step.get('description') or '(none)'}"]
    criteria = step.get("acceptance_criteria") or []
    if criteria:
        lines.append("Acceptance criteria:")
        lines.extend(f"- {c}" for c in criteria)
    verify = step.get("verify") or []
    if verify:
        lines.append("Verify commands:")
        lines.extend(f"- {v}" for v in verify)
    return lines


def render_ticket_report(
    workdir: str,
    step: Dict[str, Any],
    *,
    done: bool,
    failure: Optional[str],
) -> Path:
    """Render the per-ticket report; return its path.

    The closure artifact the plan's "done" definition requires: what was
    done, the verify verdict (the recorded failure, or the pass), and
    the evidence path with its status.  Re-rendered on every judged
    attempt, so the report always reflects the latest verdict.
    """
    tid = str(step.get("ticket_id") or "step")
    reports_dir = Path(workdir) / REPORTS_SUBDIR
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{tid}-report.md"
    verdict = "COMPLETED" if done else "REJECTED — not closed"
    body: List[str] = [
        f"# Ticket report: {tid}",
        "",
        f"Closure: {verdict}",
        "",
        "## What was done",
        "",
        *_step_lines(step),
        "",
        "## Verify verdict",
        "",
        "All declared verify conditions held; the ticket closed."
        if done
        else (failure or "The ticket did not close."),
        "",
        "## Evidence",
        "",
        f"- Status: {_evidence_status(workdir, step)}",
        "",
    ]
    path.write_text("\n".join(body).rstrip() + "\n", encoding="utf-8")
    return path


def render_summary_report(
    workdir: str, steps: List[Dict[str, Any]]
) -> Path:
    """Render the run-end summary report; return its path.

    One line per ticket: id, status, description, and the evidence
    status — the run's closing record (the plan: "a summary report at
    run end").
    """
    reports_dir = Path(workdir) / REPORTS_SUBDIR
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / SUMMARY_FILENAME
    lines = ["# Ticket-loop summary", ""]
    for step in steps:
        if not isinstance(step, dict):
            continue
        tid = str(step.get("ticket_id") or "?")
        desc = str(step.get("description") or "")
        status = step.get("status") or ("done" if step.get("done") else "pending")
        lines.append(
            f"- {tid}: {status} — {desc} — evidence: "
            f"{_evidence_status(workdir, step)}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path

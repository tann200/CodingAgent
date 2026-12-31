"""``codingagent trace [RUN]`` — read a run's journal (FA26-21).

After any run — also a stopped one — this answers "what did it do, why,
and what came of it?" by printing the journal's steps in order.  The
default is the newest run; ``--file PATH`` narrows to every step that
touched a file, ``--failed`` to only what failed or was refused, and
``--json`` emits the raw entries for scripts.
"""

from __future__ import annotations

import sys
from typing import Any, Dict, List

from src.cli._helpers import print_json, resolve_workdir


def _entry_strings(entry: Any) -> List[str]:
    """Every string value inside one journal entry, for path matching."""
    out: List[str] = []
    if isinstance(entry, str):
        out.append(entry)
    elif isinstance(entry, dict):
        for value in entry.values():
            out.extend(_entry_strings(value))
    elif isinstance(entry, (list, tuple)):
        for value in entry:
            out.extend(_entry_strings(value))
    return out


def _touches(entry: Dict[str, Any], path: str) -> bool:
    """True when the entry names *path* — exactly, or inside a command.

    A step "touched" a file when it records that path (a file change, a
    tool argument, a checked path) or when its command text names it.
    Substring matching is deliberate for the human-facing filter;
    ``--json`` remains the exact view.
    """
    target = str(path).replace("\\", "/")
    for value in _entry_strings(entry):
        normalized = value.replace("\\", "/")
        if normalized == target or target in normalized:
            return True
    return False


def _failed(entry: Dict[str, Any]) -> bool:
    """True when the entry records a failure, a refusal, or a cancellation."""
    if entry.get("decision") == "refused":
        return True
    if entry.get("result_ok") is False or entry.get("ok") is False:
        return True
    if str(entry.get("status") or "") in ("failed", "error"):
        return True
    if str(entry.get("outcome") or "") in ("failed", "cancelled", "graph_failed"):
        return True
    return False


def _step_line(entry: Dict[str, Any]) -> str:
    """One human-readable line for one journal event."""
    ts = str(entry.get("ts", ""))[:19].replace("T", " ")
    event = str(entry.get("event", "?"))
    detail = ""
    if event == "start":
        detail = (
            f"task={str(entry.get('task') or '')[:80]} "
            f"model={entry.get('model') or ''}"
        )
    elif event == "model_call":
        detail = (
            f"step={entry.get('step')} turn={entry.get('turn')} "
            f"tokens={entry.get('tokens_read')}/{entry.get('tokens_written')}"
        )
    elif event == "tool_call":
        detail = f"{entry.get('tool')} [{entry.get('decision')}] ok={entry.get('result_ok')}"
        if entry.get("args"):
            detail += f" args={str(entry['args'])[:120]}"
        if entry.get("reason"):
            detail += f" reason={str(entry['reason'])[:120]}"
        if entry.get("error"):
            detail += f" error={str(entry['error'])[:120]}"
    elif event == "file_change":
        detail = (
            f"{entry.get('change')} {entry.get('path')} "
            f"(call={entry.get('tool_call_id')})"
        )
    elif event == "verification":
        detail = f"{entry.get('check')} {entry.get('status')}"
    elif event == "rollback_or_commit":
        detail = (
            f"{entry.get('reason')} files={len(entry.get('files') or [])} "
            f"ok={entry.get('ok')}"
        )
    elif event == "end":
        detail = f"{entry.get('outcome')} {str(entry.get('reason') or '')[:120]}"
    else:
        rest = {k: v for k, v in entry.items() if k not in ("ts", "event")}
        detail = str(rest)[:160]
    return f"{ts}  {event:<18}{detail}"


def run_trace(args: Any) -> int:
    """``codingagent trace [RUN]`` — print a run's journal steps in order."""
    from src.core.orchestration.run_journal import (
        latest_run_id,
        list_runs,
        read_journal,
    )

    workdir = resolve_workdir(getattr(args, "workdir", None))
    run_id = getattr(args, "run", None)
    entries = read_journal(workdir, run_id)
    if not entries:
        known = list_runs(workdir)
        message = (
            f"No journal for run '{run_id}' in {workdir}."
            if run_id
            else f"No runs recorded in {workdir}."
        )
        if known:
            message += f" Known runs: {', '.join(known[-5:])}."
        print(message, file=sys.stderr)
        return 1

    label = str(run_id or latest_run_id(workdir) or "?")
    stopped = entries[-1].get("event") != "end"
    if getattr(args, "file", None):
        entries = [e for e in entries if _touches(e, str(args.file))]
    if getattr(args, "failed", False):
        entries = [e for e in entries if _failed(e)]

    if getattr(args, "json", False):
        print_json(
            {
                "run": label,
                "workdir": workdir,
                "stopped": stopped,
                "entries": entries,
            }
        )
        return 0

    header = f"Run {label} - {len(entries)} step(s)"
    if stopped:
        header += " (stopped: no end event)"
    print(header)
    for entry in entries:
        print(_step_line(entry))
    return 0

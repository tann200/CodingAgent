"""N7 item 2: the end-of-run receipt over the protocol.

The receipt as short text after the answer, in the words of the terminal:
``Changed``, ``Checked``, ``Not run``, ``Not finished``.  The terminal's own
wording (``tui/tui_src/ui/components/task_receipt.py``) is copied verbatim
below — ``src/`` may not import ``tui.*`` (the hygiene invariant allows only
the dispatch boundary ``src/main.py``) — and a parity test in
``tests/unit/test_acp_receipt.py`` pins the two together, so the words
cannot drift.  The same data rides in the ``PromptResponse``'s ``_meta``
under ``codingagent/receipt``: no secrets and no absolute paths outside the
project — a path inside the project becomes relative to it, a path outside
keeps its name only.

``src/core`` does not import this module; only ``agent.py`` does, and only
at the end of a run.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, Mapping

#: A string that is itself an absolute path (a drive letter or a root).
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|[/\\])")

# The terminal's wording, verbatim from
# tui/tui_src/ui/components/task_receipt.py.  The parity test in
# tests/unit/test_acp_receipt.py fails when the two disagree.
_SETTLEMENTS = {
    "commit_requested": "changes kept", "committed": "changes kept", "commit_unconfirmed": "changes kept, not confirmed",
    "kept_unfinished": "changes kept, work not finished", "rolled_back": "changes undone",
    "rollback_failed": "could not undo everything", "no_open_snapshot": "nothing was changed",
}

_OUTCOMES = {
    "success": "✓ Done", "cancelled": "✗ Stopped", "blocked": "✗ Not finished", "recovery-required": "✗ Needs your attention",
    "bug-found": "✓ Bug found",
}

#: Codes of the engine, as words for a user.
_REASONS = {"llm_call_failed": "the model server did not answer", "context_overflow": "the conversation is too long for the model"}


#: A sentence of the engine about its own state. The rows above it say the same in words; the details have it.
_INNER = re.compile(r"Run ended with status=|Failed checks: |Completion contract|Unpaid red->green|[a-z0-9]+(?:_[a-z0-9]+)+$")


def _reason(receipt: Mapping[str, Any]) -> str:
    said = str(receipt.get("reason") or "")
    if said in _REASONS or not _INNER.match(said):
        return _REASONS.get(said, said)
    return "" if receipt.get("checks_failed") or receipt.get("residual_files") else "the work does not meet the task yet (see Details)"


def short_receipt(receipt: Mapping[str, Any], end: str = "") -> str:
    """What a user wants to know at the end: outcome, files, checks, and what needs attention. The rest is in the details."""
    outcome = str(receipt.get("outcome") or "blocked")
    lines = [_OUTCOMES.get(outcome, f"✗ {outcome}") + (f"  ·  {end}" if end else "")]
    kept = {"commit_requested", "committed", "no_open_snapshot"}
    settlement = str(receipt.get("settlement") or "no_open_snapshot")
    bug = receipt.get("bug_report")
    bug_row = (
        f"#{bug.get('number')}  {bug.get('path')}"
        if outcome == "bug-found" and isinstance(bug, Mapping) and bug.get("number") and bug.get("path")
        else None
    )
    rows = (
        ("Changed", receipt.get("files")), ("Checked", receipt.get("checks_passed")), ("Failed", receipt.get("checks_failed")),
        ("Not run", [name for name in receipt.get("tests_not_run") or [] if "test" in str(name).lower()]), ("Left behind", receipt.get("residual_files")),
        ("Bug", [bug_row] if bug_row else None),
        ("Files", [_SETTLEMENTS.get(settlement, settlement)] if settlement not in kept and not receipt.get("changed_nothing") else None),
        ("Reason", [_reason(receipt)] if _reason(receipt) else None),
    )
    lines += [f"  {name:<12}{', '.join(str(item) for item in items)}" for name, items in rows if items]
    return "\n".join(lines)


def receipt_text(receipt: Any) -> str:
    """The short receipt in the words of the terminal; empty when it cannot be read."""
    try:
        text = short_receipt(receipt if isinstance(receipt, dict) else {})
        return text if isinstance(text, str) else ""
    except Exception:
        return ""


def _normalized_root(project: str) -> str:
    root = str(project).replace("\\", "/").rstrip("/")
    return root.lower() if os.name == "nt" else root


def _scrub_string(text: str, root: str) -> str:
    """Secrets out; an absolute path relative (inside) or its name (outside)."""
    from src.core.security.redaction import redact_secrets

    scrubbed = redact_secrets(text)
    candidate = scrubbed.strip()
    if not candidate or not _ABSOLUTE.match(candidate):
        return scrubbed
    normalized = candidate.replace("\\", "/")
    comparable = normalized.lower() if os.name == "nt" else normalized
    if comparable == root or comparable.startswith(root + "/"):
        return normalized[len(root) :].lstrip("/")
    return Path(normalized).name


def _scrub(value: Any, root: str) -> Any:
    if isinstance(value, str):
        return _scrub_string(value, root)
    if isinstance(value, (list, tuple)):
        return [_scrub(item, root) for item in value]
    if isinstance(value, dict):
        return {str(key): _scrub(item, root) for key, item in value.items()}
    return value


def receipt_data(receipt: Any, project: str) -> Dict[str, Any]:
    """The receipt as data for ``_meta``: no secrets, no absolute paths
    outside the project.  Never raises: a broken receipt is an empty one."""
    try:
        return _scrub(receipt if isinstance(receipt, dict) else {}, _normalized_root(project))
    except Exception:
        return {}


__all__ = ["receipt_data", "receipt_text", "short_receipt"]

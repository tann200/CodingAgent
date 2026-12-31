"""Terminal task receipt widget with expandable evidence view (Deliverable 4).

Presentation-only Textual component — zero direct ``src.*`` imports.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from textual.containers import Vertical
from textual.widgets import Collapsible, Static


_SETTLEMENTS = {
    "commit_requested": "changes kept", "committed": "changes kept", "commit_unconfirmed": "changes kept, not confirmed",
    "kept_unfinished": "changes kept, work not finished", "rolled_back": "changes undone",
    "rollback_failed": "could not undo everything", "no_open_snapshot": "nothing was changed",
}


def settlement_words(settlement: object) -> str:
    words = _SETTLEMENTS.get(str(settlement))
    return f"{settlement} ({words})" if words else str(settlement)


def went_quietly(receipt: Mapping[str, Any]) -> bool:
    """A task that went well and changed and checked nothing, such as a question: one line is enough."""
    told = ("files", "checks_passed", "checks_failed", "tests_not_run", "residual_files", "reason")
    if receipt.get("outcome") != "success" or any(receipt.get(name) for name in told):
        return False
    return str(receipt.get("settlement") or "no_open_snapshot") == "no_open_snapshot"


_OUTCOMES = {
    "success": "✓ Done", "cancelled": "✗ Stopped", "blocked": "✗ Not finished", "recovery-required": "✗ Needs your attention",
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
    rows = (
        ("Changed", receipt.get("files")), ("Checked", receipt.get("checks_passed")), ("Failed", receipt.get("checks_failed")),
        ("Not run", [name for name in receipt.get("tests_not_run") or [] if "test" in str(name).lower()]), ("Left behind", receipt.get("residual_files")),
        ("Files", [_SETTLEMENTS.get(settlement, settlement)] if settlement not in kept and not receipt.get("changed_nothing") else None),
        ("Reason", [_reason(receipt)] if _reason(receipt) else None),
    )
    lines += [f"  {name:<12}{', '.join(str(item) for item in items)}" for name, items in rows if items]
    return "\n".join(lines)


def format_receipt_text(receipt: Mapping[str, Any]) -> str:
    """Format the main plain-text terminal receipt block (no reliance on color)."""
    outcome = str(receipt.get("outcome") or "blocked")
    files = list(receipt.get("files") or [])
    passed = list(receipt.get("checks_passed") or [])
    failed = list(receipt.get("checks_failed") or [])
    not_run = list(receipt.get("tests_not_run") or [])
    settlement = str(receipt.get("settlement") or "no_open_snapshot")
    residual = list(receipt.get("residual_files") or [])
    reason = str(receipt.get("reason") or "")

    lines = [
        f"Receipt [{outcome.upper()}]",
        f"  Files:        {', '.join(files) if files else '(none)'}",
        f"  Checks OK:    {', '.join(passed) if passed else 'none'}",
    ]
    if failed:
        lines.append(f"  Checks FAIL:  {', '.join(failed)}")
    lines.append(f"  Not run:      {', '.join(not_run) if not_run else 'none'}")
    lines.append(f"  Settlement:   {'nothing was changed' if receipt.get('changed_nothing') else settlement_words(settlement)}")
    if residual:
        lines.append(f"  Residual:     {', '.join(residual)}")
    if reason:
        lines.append(f"  Reason:       {reason}")
    return "\n".join(lines)


def format_receipt_evidence(receipt: Mapping[str, Any]) -> str:
    """Format expandable check evidence and monotonic phase timings."""
    lines: list[str] = []
    evidence = receipt.get("evidence") or []
    if evidence:
        lines.append("Checks & Evidence:")
        for item in evidence:
            if not isinstance(item, Mapping):
                continue
            chk = str(item.get("check") or "check")
            st = str(item.get("status") or "unknown")
            det = str(item.get("details") or "").strip().splitlines()
            first = det[0][:140] if det else ""
            lines.append(f"  - {chk}: {st}" + (f" ({first})" if first else ""))
    else:
        lines.append("Checks & Evidence: (none recorded)")

    timings = receipt.get("timings")
    if isinstance(timings, Mapping) and timings:
        lines.append("Phase Timings (monotonic):")
        for label, key in (
            ("total_ms", "total_ms"),
            ("model_calls", "model_call_count"),
            ("model_calls_ms", "model_calls_ms"),
            ("last_edit_to_flush_ms", "last_edit_to_flush_ms"),
            ("verification_ms", "verification_ms"),
            ("settlement_ms", "settlement_ms"),
            ("result_flush_ms", "result_flush_ms"),
            ("shutdown_ms", "shutdown_ms"),
        ):
            val = timings.get(key)
            if val is not None:
                lines.append(f"  - {label}: {val}")
    return "\n".join(lines)


class TaskReceiptCard(Vertical):
    """Compact terminal receipt with a keyboard-expandable evidence section."""

    def __init__(self, receipt: Mapping[str, Any], end: str = "", **kwargs: Any) -> None:
        super().__init__(classes="task_receipt_card", **kwargs)
        self.receipt: dict[str, Any] = dict(receipt)
        self._end = end

    def compose(self):
        yield Static(
            short_receipt(self.receipt, self._end),
            classes="task_receipt_summary",
            markup=False,
        )
        with Collapsible(
            title="Details",
            collapsed=True,
            classes="task_receipt_evidence",
        ):
            yield Static(
                f"{format_receipt_text(self.receipt)}\n{format_receipt_evidence(self.receipt)}",
                classes="task_receipt_evidence_body",
                markup=False,
            )

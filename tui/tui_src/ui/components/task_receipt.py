"""Terminal task receipt widget with expandable evidence view (Deliverable 4).

Presentation-only Textual component — zero direct ``src.*`` imports.
"""

from __future__ import annotations

from typing import Any, Mapping

from textual.containers import Vertical
from textual.widgets import Collapsible, Static


_SETTLEMENTS = {
    "commit_requested": "changes kept", "committed": "changes kept", "commit_unconfirmed": "changes kept, not confirmed",
    "kept_unfinished": "changes kept, work not finished", "rolled_back": "changes undone",
    "rollback_failed": "could not undo everything", "no_open_snapshot": "nothing was changed",
}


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
    words = _SETTLEMENTS.get(settlement)
    lines.append(f"  Settlement:   {settlement}" + (f" ({words})" if words else ""))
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

    def __init__(self, receipt: Mapping[str, Any], **kwargs: Any) -> None:
        super().__init__(classes="task_receipt_card", **kwargs)
        self.receipt: dict[str, Any] = dict(receipt)

    def compose(self):
        yield Static(
            format_receipt_text(self.receipt),
            classes="task_receipt_summary",
            markup=False,
        )
        with Collapsible(
            title="Evidence & Timings (Enter to expand)",
            collapsed=True,
            classes="task_receipt_evidence",
        ):
            yield Static(
                format_receipt_evidence(self.receipt),
                classes="task_receipt_evidence_body",
                markup=False,
            )

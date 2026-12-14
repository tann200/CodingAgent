"""DP-10a revalidation: trace, envelope and receipt layers stay consistent.

The Dec-10 L2 finding observed that a bounded tool trace, the run-envelope
status and the terminal receipt describe different layers. Revalidate parity
for identical outcomes in both orders with fresh state. The trace keeps its
tool-level ``result_ok`` meaning; it must not be silently promoted to a
terminal outcome or used to overwrite the receipt.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

SECRET = "sk-1234567890abcdefghijklmnopqrstuv"


def _cases() -> dict[str, tuple[dict, str, str, bool]]:
    """Map case name to (final state, envelope status, receipt outcome, tool ok)."""
    return {
        "success": (
            {
                "run": {"status": "completed", "outcome": "complete"},
                "verification_passed": True,
            },
            "completed",
            "success",
            True,
        ),
        "blocked": (
            {
                "run": {"status": "failed", "outcome": "failed"},
                "errors": [f"failed with {SECRET}"],
            },
            "failed",
            "blocked",
            False,
        ),
        "cancelled": (
            {"run": {"status": "cancelled", "outcome": "cancelled"}},
            "cancelled",
            "cancelled",
            False,
        ),
        "rollback_failed": (
            {
                "run": {"status": "cancelled", "outcome": "cancelled"},
                "verification": {"settlement": "rollback_failed"},
                "settlement_residual_files": ["a.py"],
            },
            "failed",
            "recovery-required",
            False,
        ),
        "unconfirmed_settlement": (
            {
                "run": {"status": "completed", "outcome": "complete"},
                "verification": {"settlement": "commit_unconfirmed"},
            },
            "failed",
            "blocked",
            False,
        ),
    }


@pytest.mark.parametrize("order", ["forward", "reverse"])
def test_envelope_trace_and_receipt_classifications_agree(
    tmp_path: Path, order: str
) -> None:
    from src.core.orchestration.execution_trace import _append_execution_trace_impl
    from src.core.orchestration.inference_loop_responses import _derive_run_status
    from src.core.orchestration.task_receipt import (
        build_task_receipt,
        classify_terminal_outcome,
    )

    cases = _cases()
    names = list(cases) if order == "forward" else list(reversed(cases))
    for name in names:
        state, status, expected_outcome, tool_ok = deepcopy(cases[name])
        run_status, error_text, errors, cancelled = _derive_run_status(state)
        assert run_status == status

        envelope = {
            "ok": run_status == "completed",
            "status": run_status,
            "error": error_text,
            "errors": errors,
            "cancelled": cancelled,
        }
        receipt = build_task_receipt(result=envelope, final_state=state)
        assert classify_terminal_outcome(envelope, final_state=state) == expected_outcome
        assert receipt["outcome"] == expected_outcome

        # The trace records a tool-level result, not a terminal disposition.
        # It remains bounded, redacted and independent of the receipt outcome.
        orch = SimpleNamespace(
            working_dir=str(tmp_path),
            private=False,
            _execution_trace_buffer=[],
        )
        _append_execution_trace_impl(
            orch,
            {
                "tool": "bash",
                "args": {"command": f"echo {SECRET}"},
                "result_ok": bool(envelope["ok"]),
                "error": error_text,
            },
        )
        trace_entry = orch._execution_trace_buffer[-1]
        assert trace_entry["result_ok"] is tool_ok
        assert SECRET not in json.dumps(trace_entry)

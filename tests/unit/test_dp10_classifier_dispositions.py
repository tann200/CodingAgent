"""DP-10c: error-cause taxonomy vs terminal disposition — mapping and decision.

DP-10a pinned envelope/trace/receipt parity for identical run outcomes. DP-10c
maps the remaining classifier family and records the consolidation decision:

- ``classify_exception`` (``src/core/errors.py``) answers "what went wrong?" —
  a diagnostic cause code (namespaced ``tool.*`` / ``llm.*`` / ``plan.*`` /
  ``memory.*`` / ``delegation.*`` / ``system.*``). Its sole production caller
  is ``pipeline/dispatch.py``, which stores it as the tool-result
  ``error_code``; ``pipeline/post_hooks.py`` projects that code verbatim into
  the bounded execution trace.
- ``classify_terminal_outcome`` (``task_receipt.py``) answers "what is the
  run's terminal disposition?" — ``success|blocked|cancelled|recovery-required``
  — computed from run evidence (settlement, verification, cancel flags). The
  receipt built from it is the single disposition source consumed by the CLI /
  headless stream and the TUI.

The two families answer different questions and their value spaces are
disjoint, so they are NOT merged. Instead this file pins their relationship so
a future edit cannot silently conflate cause with disposition:

1. No core ``ErrorCode`` value is a valid ``TerminalOutcome`` (disjointness).
2. For identical outcomes, cause and disposition are computed independently:
   a failure cause inside a run does not block the run, and rollback evidence
   outranks a cancel cause (fail-closed evidence beats cause).
3. The tool trace carries the cause (``error_code``) but never a disposition
   key; disposition flows only through the receipt.
4. Residual drift risk: the tool-layer ``src.tools._result.ErrorCode.CANCELLED``
   is lexically identical to the terminal disposition ``"cancelled"``. It is
   pinned to stay confined to the cause channel.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest

from src.core.errors import AgentError, ErrorCode, classify_exception
from src.core.orchestration.task_receipt import (
    TerminalOutcome,
    classify_terminal_outcome,
)

_TERMINAL_OUTCOMES = frozenset(get_args(TerminalOutcome))


def test_core_cause_codes_and_terminal_outcomes_are_disjoint() -> None:
    """Consolidation evidence: the two value spaces share zero members."""
    assert _TERMINAL_OUTCOMES == frozenset(
        {"success", "blocked", "cancelled", "recovery-required", "bug-found"}
    )
    cause_values = {member.value for member in ErrorCode}
    for value in cause_values:
        assert value not in _TERMINAL_OUTCOMES, (
            f"cause code {value!r} collides with the terminal-outcome space; "
            "update the DP-10 disposition record before merging the families"
        )
    for outcome in _TERMINAL_OUTCOMES:
        assert outcome not in cause_values


def _paired_cases() -> list[tuple[str, BaseException, dict, dict, str, str]]:
    """(name, exception, run result, final state, expected cause, disposition).

    Each case feeds the *same* outcome to both classifier families: the
    exception answers the cause question, the result/state answers the
    disposition question.
    """
    cancelled_exc = AgentError(
        ErrorCode.LLM_CANCELLED, "run cancelled by user", retryable=False
    )
    return [
        (
            "cancelled_run",
            cancelled_exc,
            {"status": "cancelled"},
            {},
            "llm.cancelled",
            "cancelled",
        ),
        (
            # A tool-level failure cause does not by itself block the run:
            # disposition is computed from run evidence, not from the exception.
            "tool_failure_inside_successful_run",
            AgentError(ErrorCode.TOOL_EXECUTION_FAILED, "tool crashed"),
            {"status": "ok", "ok": True, "result": {"path": "notes.txt"}},
            {},
            "tool.execution_failed",
            "success",
        ),
        (
            # Fail-closed precedence: rollback evidence outranks the cancel
            # cause — the same cancelled outcome becomes recovery-required.
            "cancelled_with_rollback_evidence",
            cancelled_exc,
            {"status": "cancelled"},
            {"verification": {"settlement": "rollback_failed"}},
            "llm.cancelled",
            "recovery-required",
        ),
    ]


@pytest.mark.parametrize("order", ["forward", "reverse"])
def test_cause_and_disposition_paired_cases_agree_in_both_orders(
    order: str,
) -> None:
    cases = _paired_cases()
    names = [c[0] for c in cases]
    if order == "reverse":
        names = list(reversed(names))
    for name in names:
        _, exc, result, final_state, expected_cause, expected_disposition = next(
            c for c in cases if c[0] == name
        )
        cause = classify_exception(exc)
        disposition = classify_terminal_outcome(result, final_state=final_state)
        assert cause.value == expected_cause
        assert disposition == expected_disposition
        # Cross-contamination guards: neither taxonomy may absorb the other.
        assert cause.value not in _TERMINAL_OUTCOMES
        assert disposition not in {member.value for member in ErrorCode}


def test_tool_trace_carries_cause_never_disposition(tmp_path: Path) -> None:
    """The real post-hook projection keeps cause in ``error_code`` only."""
    from src.core.orchestration.execution_trace import _append_execution_trace_impl
    from src.core.orchestration.pipeline.post_hooks import _run_post_execution

    orch = SimpleNamespace(
        working_dir=str(tmp_path),
        private=False,
        _normalize_tool_result=lambda r: r,
        _normalize_args=lambda a: dict(a),
        _tool_hook_runner=None,
        _state_lock=None,
        _session_read_files=set(),
        _execution_trace_buffer=[],
        _session_store=None,
        event_bus=None,
    )
    orch._append_execution_trace = lambda entry: _append_execution_trace_impl(
        orch, entry
    )
    res = {
        "ok": False,
        "error": "tool crashed",
        "error_code": "tool.execution_failed",
    }
    out = _run_post_execution(orch, "bash", {"command": "ls"}, object(), "tc-1", res, None)

    assert out["ok"] is True  # the post-hook stage itself succeeded
    entry = orch._execution_trace_buffer[-1]
    assert entry["tool"] == "bash"
    assert entry["result_ok"] is False
    # Cause is projected verbatim; no disposition key ever enters the trace.
    assert entry["error_code"] == "tool.execution_failed"
    assert "outcome" not in entry
    assert "disposition" not in entry
    assert "status" not in entry
    assert json.dumps(entry)  # trace stays JSON-serialisable


def test_tool_layer_cancelled_collision_is_confined_to_cause_channel() -> None:
    """Recorded DP-10c residual: lexical collision between layers.

    ``src.tools._result.ErrorCode.CANCELLED`` is ``"cancelled"`` — the same
    string as the terminal disposition. The core cause namespace keeps
    cancellation namespaced (``llm.cancelled``), and tool-layer codes reach
    consumers only through the ``error_code`` cause channel (trace entry,
    dispatch result), never through ``status``/``result_ok`` or the receipt.
    """
    from src.tools._result import ErrorCode as ToolErrorCode

    assert ToolErrorCode.CANCELLED.value == "cancelled"
    assert ToolErrorCode.CANCELLED.value in _TERMINAL_OUTCOMES
    assert ErrorCode.LLM_CANCELLED.value == "llm.cancelled"
    assert ErrorCode.LLM_CANCELLED.value not in _TERMINAL_OUTCOMES

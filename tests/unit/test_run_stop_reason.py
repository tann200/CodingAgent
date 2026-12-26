"""A run that hits its limit says so (FA26-26).

Baseline 2026-12-26: two runs stopped at the turn limit, reported only
``settlement_deferred`` and printed old tool output as their answer.
"""

from __future__ import annotations

from typing import Any, Dict

import pytest

from src.core.orchestration import inference_loop_responses as responses
from src.core.orchestration.graph.nodes.frontier_exit import finalize_frontier_exit


def _stopped(settlement: str = "rolled_back", **flags: Any) -> Dict[str, Any]:
    patch = finalize_frontier_exit(
        state={"modified_files": ["a.py"]}, orchestrator=None, history=[], tool_call_count=150,
        last_result={"ok": True}, last_tool_name="read_file", errors=[], turns_taken=120,
        inline_verifications=None, replan_required=None, **flags)
    return {**patch, "quality_report": {"settlement": settlement},
            "verification": {"settlement": "deferred"}, "verification_passed": False}


def test_turn_limit_is_named_as_the_reason() -> None:
    state = _stopped(turn_budget_exhausted=True)
    status, error, _errors, cancelled = responses._derive_run_status(state)
    assert (status, cancelled) == ("failed", False)
    assert error is not None and "turn limit" in error and "120" in error
    assert "undone" in error


def test_tool_call_limit_is_named_as_the_reason() -> None:
    error = responses._derive_run_status(_stopped(budget_exhausted=True))[1]
    assert error is not None and "tool call limit" in error and "150" in error


def test_undone_is_only_said_when_it_happened() -> None:
    state = _stopped("no_open_snapshot", turn_budget_exhausted=True)
    assert "undone" not in str(responses._derive_run_status(state)[1])


@pytest.mark.parametrize("settlement", ["rollback_failed", "rollback_unconfirmed"])
def test_a_failed_undo_is_never_hidden(settlement: str) -> None:
    state = _stopped(settlement, turn_budget_exhausted=True)
    assert responses._derive_run_status(state)[:2] == ("failed", f"settlement_{settlement}")


def test_the_final_message_is_the_reason_not_tool_output() -> None:
    state = _stopped(turn_budget_exhausted=True)
    message = responses._final_message(state, "{\"ok\": true, \"result\": {}}")
    assert "turn limit" in message and "result" not in message
    assert responses._final_message({"run": {"status": "completed"}}, "Done.") == "Done."

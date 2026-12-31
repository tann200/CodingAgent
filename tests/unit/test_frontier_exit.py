"""tests/unit/test_frontier_exit.py — FU23-H2 terminal-status resolution.

The frontier loop's budget breaks set only local flags; the modified-files
branch used to be evaluated before the budget branch, so a budget exit with
modified files settled ``verifying -> completed -> exit 0`` and the ticket
loop treated the run as done.  These tests pin the branch-order invariant of
``finalize_frontier_exit``:

* budget exhaustion (tool or turn) settles ``failed`` even when files were
  modified, and even when the failure would otherwise trigger recovery
  re-entry — re-entry with an exhausted cumulative budget is futile;
* the budget message comes first and an honest earlier failure message is
  kept after it, never lost and never hiding the exhaustion (D2 item 5);
* a *declared* completion (``completed_without_tool`` /
  ``_completion_detected``) still outranks the budget flag (defence in
  depth); such a run falls through to the ordinary verifying/completion
  branches, never to a false failure;
* recovery, verification, and plain completion flows are unchanged.
"""

from __future__ import annotations

from typing import Any, Dict

from src.core.orchestration.graph.nodes.frontier_exit import finalize_frontier_exit


def _finalize(**over: Any) -> Dict[str, Any]:
    kw: Dict[str, Any] = dict(
        state={},
        orchestrator=None,
        history=[],
        tool_call_count=3,
        last_result=None,
        last_tool_name=None,
        errors=[],
        turns_taken=1,
        inline_verifications=None,
        replan_required=None,
    )
    kw.update(over)
    return finalize_frontier_exit(**kw)


# ---------------------------------------------------------------------------
# Budget exhaustion settles failed (the FU23-H2 regression)
# ---------------------------------------------------------------------------


class TestBudgetExhaustionSettlesFailed:
    def test_tool_budget_with_modified_files_settles_failed(self):
        result = _finalize(
            state={"modified_files": ["hello.py"]},
            budget_exhausted=True,
        )
        assert result["run"]["status"] == "failed"
        assert result["run"]["outcome"] == "failed"
        assert result["run"]["budget_exhausted"] is True
        assert result["last_result"] == {
            "ok": False,
            "error": "Tool budget exhausted before task completion.",
        }

    def test_turn_budget_with_modified_files_settles_failed(self):
        result = _finalize(
            state={"modified_files": ["hello.py"]},
            turn_budget_exhausted=True,
        )
        assert result["run"]["status"] == "failed"
        assert result["run"]["outcome"] == "failed"
        assert result["last_result"]["error"] == (
            "Turn budget exhausted before task completion."
        )

    def test_budget_exit_does_not_burn_a_recovery_attempt(self):
        """Re-entry with an exhausted cumulative budget settles failed directly."""
        result = _finalize(
            state={
                "run": {"recoveries": 0},
                "runtime": {"policy": {"recovery_limit": 2}},
            },
            last_result={"ok": False, "error": "last tool failed"},
            budget_exhausted=True,
        )
        assert result["run"]["outcome"] == "failed"
        assert result["run"].get("recoveries", 0) == 0
        # D2 item 5: the budget message comes first, the honest earlier
        # failure after it — kept, not lost.
        error = str(result["last_result"]["error"])
        assert error.startswith("Tool budget exhausted before task completion.")
        assert "last tool failed" in error

    def test_honest_failure_message_is_not_overwritten(self):
        result = _finalize(
            last_result={"ok": False, "error": "specific tool failure"},
            turn_budget_exhausted=True,
        )
        assert result["run"]["outcome"] == "failed"
        # D2 item 5: the budget message comes first, the honest failure is
        # kept after it.
        error = str(result["last_result"]["error"])
        assert error.startswith("Turn budget exhausted before task completion.")
        assert error.endswith("specific tool failure")


# ---------------------------------------------------------------------------
# Declared completion outranks the budget flag (defence-in-depth guard)
# ---------------------------------------------------------------------------


class TestDeclaredCompletionOutranksBudget:
    def test_completed_without_tool_wins_over_budget_flag(self):
        result = _finalize(
            last_result={
                "ok": True,
                "completed_without_tool": True,
                "_completion_detected": True,
            },
            turn_budget_exhausted=True,
        )
        assert result["run"]["status"] == "completed"
        assert result["run"]["outcome"] == "complete"

    def test_completion_with_modified_files_verifies_not_failed(self):
        """Guard fired + modified files -> verifying (legitimate flow), not failed."""
        result = _finalize(
            state={"modified_files": ["hello.py"]},
            last_result={
                "ok": True,
                "completed_without_tool": True,
                "_completion_detected": True,
            },
            budget_exhausted=True,
        )
        assert result["run"]["status"] == "verifying"
        assert result["run"]["outcome"] == "verify"


# ---------------------------------------------------------------------------
# Unchanged flows (controls)
# ---------------------------------------------------------------------------


class TestUnchangedFlows:
    def test_recovery_still_works_when_budget_available(self):
        result = _finalize(
            state={"runtime": {"policy": {"recovery_limit": 2}}},
            last_result={"ok": False, "error": "boom"},
        )
        assert result["run"]["outcome"] == "recover"
        assert result["run"]["recoveries"] == 1
        assert "recovery_guidance" in result["history"][-1]["content"]

    def test_modified_files_without_budget_goes_to_verification(self):
        result = _finalize(state={"modified_files": ["hello.py"]})
        assert result["run"]["status"] == "verifying"
        assert result["run"]["outcome"] == "verify"

    def test_clean_exit_completes(self):
        result = _finalize()
        assert result["run"]["status"] == "completed"
        assert result["run"]["outcome"] == "complete"

    def test_cancelled_wins_over_budget_exhaustion(self):
        result = _finalize(
            state={"modified_files": ["hello.py"]},
            cancelled=True,
            budget_exhausted=True,
        )
        assert result["run"]["status"] == "cancelled"
        assert result["run"]["outcome"] == "cancelled"

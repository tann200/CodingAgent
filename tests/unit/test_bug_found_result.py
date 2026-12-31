"""Q4: "Bug found" is a terminal outcome of its own — a result, not a failure.

When a test is right and the product is wrong, a run may end with a bug
report: the receipt says "Bug found", the CLI does not call the run failed,
and the bug file is listed in the receipt.  The marker is recorded by the
settlement after the claim check (a test that existed before the run or
follows from the task fails with the unchanged product); this test pins the
contract below it.  The marker excuses the red test that proves the bug and
nothing else: explicit errors, an unconfirmed settlement, stale tests and
missing checks still block.
"""

from __future__ import annotations

from typing import Any, Dict

import pytest

from src.core.orchestration.task_receipt import (
    action_hint_for_phase,
    build_task_receipt,
    classify_terminal_outcome,
)

MARKER: Dict[str, Any] = {"number": 3, "path": ".codingAgent/bugs/3.md"}


def _envelope(ok: bool = True, status: str = "completed", error: str = "") -> Dict[str, Any]:
    return {"ok": ok, "status": status, "error": error, "errors": [], "cancelled": False}


def _state(bug: Any = None, **extra: Any) -> Dict[str, Any]:
    state: Dict[str, Any] = {"run": {"status": "completed", "outcome": "complete"}, "verification_passed": True}
    if bug is not None:
        state["bug_report"] = bug
    state.update(extra)
    return state


def test_the_red_proof_test_no_longer_blocks_a_reported_run():
    # Without the marker the same state is blocked ...
    assert classify_terminal_outcome(_envelope(), final_state=_state(verification_passed=False)) == "blocked"
    # ... with a verified bug report the run ends as a result.
    state = _state(MARKER, verification_passed=False)
    assert classify_terminal_outcome(_envelope(), final_state=state) == "bug-found"


def test_a_broken_marker_is_no_report():
    for broken in ({"number": 3}, {"path": ".codingAgent/bugs/3.md"}, "a string", 7):
        state = _state(broken, verification_passed=False)
        assert classify_terminal_outcome(_envelope(), final_state=state) == "blocked"
    # A marker in the result, not in the state, counts too.
    result = _envelope()
    result["bug_report"] = MARKER
    state = _state(verification_passed=False)
    assert classify_terminal_outcome(result, final_state=state) == "bug-found"


def test_the_report_excuses_the_red_test_and_nothing_else():
    # An explicit error still blocks.
    state = _state(MARKER, verification_passed=False)
    assert classify_terminal_outcome(_envelope(ok=False, status="failed", error="boom"), final_state=state) == "blocked"
    # Cancellation still wins.
    state = _state(MARKER)
    state["run"] = {"status": "cancelled", "outcome": "cancelled"}
    assert classify_terminal_outcome(_envelope(), final_state=state) == "cancelled"
    # An unconfirmed settlement still blocks.
    state = _state(MARKER, verification={"settlement": "commit_unconfirmed"})
    assert classify_terminal_outcome(_envelope(), final_state=state) == "blocked"
    # Stale tests still block.
    state = _state(MARKER, edit_revision=2, verified_revision=1)
    assert classify_terminal_outcome(_envelope(), final_state=state) == "blocked"
    # Missing checks on modified files still block.
    state = _state(MARKER, modified_files=["a.py"])
    assert (
        classify_terminal_outcome(_envelope(), quality_report={"verification": "not_run"}, final_state=state)
        == "blocked"
    )
    # Rollback failure still demands recovery.
    state = _state(MARKER, verification={"settlement": "rollback_failed"}, settlement_residual_files=["a.py"])
    assert classify_terminal_outcome(_envelope(), final_state=state) == "recovery-required"


def test_a_clean_run_with_a_report_is_still_a_report():
    state = _state(MARKER)
    assert classify_terminal_outcome(_envelope(), final_state=state) == "bug-found"


def test_the_receipt_names_the_bug_file():
    receipt = build_task_receipt(result=_envelope(), final_state=_state(MARKER, verification_passed=False))
    assert receipt["outcome"] == "bug-found"
    assert receipt["bug_report"] == {"number": 3, "path": ".codingAgent/bugs/3.md"}
    assert "Outcome: bug-found" in receipt["summary_line"]
    # The reason row does not say "not finished" for a result.
    assert receipt["reason"] == ""


def test_the_terminal_words_say_bug_found():
    from src.acp_server.receipt import receipt_text

    text = receipt_text({"outcome": "bug-found", "bug_report": {"number": 3, "path": ".codingAgent/bugs/3.md"}})
    assert text
    assert "✓ Bug found" in text
    assert "#3" in text and ".codingAgent/bugs/3.md" in text
    assert "Not finished" not in text and "failed" not in text


def test_a_headless_run_with_a_report_is_not_failed():
    from src.cli.headless_stream import classify_headless_status, exit_code_for_status

    result = _envelope()
    result["receipt"] = {"outcome": "bug-found"}
    assert classify_headless_status(result) == "complete"
    assert exit_code_for_status("complete") == 0
    # Without a receipt, the classifier itself decides.
    result = _envelope()
    result["bug_report"] = MARKER
    assert classify_headless_status(result) == "complete"


def test_the_action_hint_names_the_bug():
    hint = action_hint_for_phase("finalize", "bug-found")
    assert hint and "bug" in hint.lower()


@pytest.mark.parametrize("outcome", ["success", "blocked", "cancelled", "recovery-required", "bug-found"])
def test_every_outcome_has_words(outcome: str) -> None:
    from src.acp_server.receipt import short_receipt

    text = short_receipt({"outcome": outcome, "bug_report": MARKER})
    assert text and not text.startswith("✗ bug-found")

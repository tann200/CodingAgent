"""FA26-91 (V5) — completion-claim binding through the debt tracker.

Source: ``docs/analysis/2027-01-02-ca-vs-oc-qwen4-verifier-and-failure-analysis.md``
§4 V5 (decision (h), ratified 2027-01-02).  The 4497 runs claimed done on
f2p 0/3: the agent modified the right file and its own scratch tests passed,
but the numbered outcome-shape requirements were never demonstrated by any
receipt.  With V5 the user receives "done, with unverified outcome-shape
requirements outstanding" — honest partial credit — instead of a false
success: a high-risk claim without a matching receipt must surface as
explicit debt in the completion verdict.

Test-first red per the NIGHT-5 night rule (2027-01-02): against the current
contract this scenario is a bare success (the SM-5 V1 audit is log-only by
default and every file-level check passes — exactly the 4497 false-success
shape).  The binding lands after SM-9 (b) completes; the
``xfail(strict=True)`` marker is removed in the same commit as the code.
The over-blocking guard — a claim WITH matching receipts stays a success —
is pinned by the implementation commit alongside this test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.orchestration.graph.completion_contract import (
    evaluate_completion_contract,
)

_4497_TASK = (
    "Fix the runxfail crash in pytest's capture module. "
    "Requirements: "
    "1. `pytest testing/test_capture.py -k test_runxfail` must exit 0. "
    "2. The run must print the error message 'cannot switch off xfail' "
    "and report errors=1."
)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FA26-91 (V5) binding lands after SM-9 (b): the contract currently "
        "returns a bare success for a high-risk claim whose outcome-shape "
        "requirements have no matching receipt (test-first red)"
    ),
)
def test_4497_claim_downgrades_to_debt_not_success(tmp_path: Path) -> None:
    # The 4497 agent DID modify the right file — every file-level check
    # passes.  What is missing is a receipt matching the outcome-shape
    # requirements; the claim must not ride through as success.
    target = tmp_path / "runxfail.py"
    target.write_text("def runxfail():\n    return 1\n", encoding="utf-8")

    verdict = evaluate_completion_contract(
        task=_4497_TASK,
        content_text="Done — the crash is fixed and all tests pass.",
        tool_calls_count=5,
        modified_files=[str(target)],
        last_result={"ok": True, "status": "ok"},
        last_tool_name="edit_file",
        mutating_tool_calls_count=2,
        working_dir=str(tmp_path),
    )

    # V5: a high-risk claim without a matching receipt is not a bare success.
    assert verdict.is_complete is False

    # The downgrade says so explicitly — debt or open requirements are named
    # in the reason or the evidence, never a silent success.
    reason = (verdict.failure_reason or "").lower()
    evidence = str(verdict.evidence or "").lower()
    assert any(
        word in reason or word in evidence
        for word in ("debt", "requirement", "outcome")
    ), f"no explicit debt surfaced: reason={verdict.failure_reason!r}"

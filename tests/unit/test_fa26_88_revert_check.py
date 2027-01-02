"""FA26-88 (V2) — revert/mutation check on agent-authored tests.

Source: ``docs/analysis/2027-01-02-ca-vs-oc-qwen4-verifier-and-failure-analysis.md``
§4 V2 (decision (h), ratified 2027-01-02).  A receipt that passes with AND
without the agent's patch proves nothing — the tautological mirror-test
variant of the 4497 F1 family.  The revert check applies the patch, runs the
agent's tests (expect pass), reverts, re-runs (expect fail), and rejects a
receipt that passes both ways.

Test-first red per the NIGHT-5 night rule (2027-01-02): the named test is
red for the right reason — ``src/core/orchestration/graph/revert_check.py``
does not exist yet — and the implementation lands after SM-9 (b) completes
(src/ freeze until then).  The ``xfail(strict=True)`` marker is removed in
the same commit as the code: an unexpected XPASS fails the run.
"""

from __future__ import annotations

import pytest


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FA26-88 (V2) code lands after SM-9 (b): "
        "src/core/orchestration/graph/revert_check.py does not exist yet "
        "(test-first red per the NIGHT-5 night rule)"
    ),
)
def test_mirror_test_receipt_fails_the_revert_check() -> None:
    from src.core.orchestration.graph.revert_check import evaluate_revert_receipt

    # A mirror test passes with AND without the agent's patch: the receipt
    # proves nothing and must be rejected as tautological.
    both_ways = evaluate_revert_receipt(
        patch_applied_passed=True,
        patch_reverted_passed=True,
    )
    assert both_ways["ok"] is False
    assert "tautolog" in str(both_ways.get("reason", "")).lower()

    # The genuine case: passes with the patch, fails without it — accepted.
    genuine = evaluate_revert_receipt(
        patch_applied_passed=True,
        patch_reverted_passed=False,
    )
    assert genuine["ok"] is True

    # A patch that fails its own tests with the patch applied is a plain
    # mutation failure, not a tautology.
    broken = evaluate_revert_receipt(
        patch_applied_passed=False,
        patch_reverted_passed=True,
    )
    assert broken["ok"] is False
    assert "tautolog" not in str(broken.get("reason", "")).lower()

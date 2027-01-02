"""FA26-89 (V3) — shape-matched evidence for outcome-shape requirements.

Source: ``docs/analysis/2027-01-02-ca-vs-oc-qwen4-verifier-and-failure-analysis.md``
§4 V3 (decision (h), ratified 2027-01-02).  The verifier parses the
expected outcome shape from the requirement text (exception type/message,
output shape, error count) and re-runs the scenario checking the shape —
not merely test pass/fail.  The 4497 graded expectation (the error message
plus ``errors=1``) was invisible to a pass/fail check: the agent's fix made
a test pass while the graded shape was never produced.  V2 and V3 are
complementary: V2 rejects receipts that prove nothing, V3 receipts that
prove the wrong thing.

Test-first red per the NIGHT-5 night rule (2027-01-02): the named test is
red for the right reason — ``src/core/orchestration/graph/shape_evidence.py``
does not exist yet — and the implementation lands after SM-9 (b) completes.
The ``xfail(strict=True)`` marker is removed in the same commit as the code.
"""

from __future__ import annotations

import pytest


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FA26-89 (V3) code lands after SM-9 (b): "
        "src/core/orchestration/graph/shape_evidence.py does not exist yet "
        "(test-first red per the NIGHT-5 night rule)"
    ),
)
def test_4497_shape_is_checked_not_the_mirror_test() -> None:
    from src.core.orchestration.graph.shape_evidence import (
        check_shape_evidence,
        parse_outcome_shape,
    )

    # The 4497 requirement carries an outcome shape: a quoted error message
    # plus an error count.
    requirement = (
        "The failing run must print the error message "
        "'cannot switch off xfail' and the summary must report errors=1."
    )
    shape = parse_outcome_shape(requirement)
    assert shape is not None

    # The graded shape: the quoted message and errors=1 — accepted.
    matched = check_shape_evidence(
        shape,
        {"error_message": "cannot switch off xfail", "errors": 1},
    )
    assert matched["ok"] is True

    # The mirror-test receipt: the agent's test passed but the graded shape
    # was never produced — rejected, and the missing parts are named.
    missed = check_shape_evidence(
        shape,
        {"error_message": "assertion failed", "errors": 0},
    )
    assert missed["ok"] is False

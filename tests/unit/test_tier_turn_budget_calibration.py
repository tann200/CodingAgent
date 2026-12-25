"""Pins for the tier turn-budget calibration (2026-12-26 qwen4 faceoff).

Root cause of the faceoff zeros: 3/3 standard-tier cells exhausted the old
36-turn limit mid-task on real-repo bugfixes; the runs then settled failed
and the fail-closed settlement guard rolled back correct in-flight work (see
docs/analysis/2026-12-22-small-model-testing-plan.md §8).  The standard tier
now gets 48 turns: strict tier ordering is preserved and the cap fits a
900 s unattended wall at local decode speeds (~9 s/turn).
"""

from __future__ import annotations

from src.core.orchestration.graph.runtime_policy import (
    COMPACT_RUNTIME_POLICY,
    FRONTIER_RUNTIME_POLICY,
    NANO_RUNTIME_POLICY,
    STANDARD_RUNTIME_POLICY,
    resolve_policy_tier,
)


def test_standard_tier_turn_limit_is_48() -> None:
    assert STANDARD_RUNTIME_POLICY.turn_limit == 48


def test_tier_turn_limits_strictly_ordered() -> None:
    limits = (
        NANO_RUNTIME_POLICY.turn_limit,
        COMPACT_RUNTIME_POLICY.turn_limit,
        STANDARD_RUNTIME_POLICY.turn_limit,
        FRONTIER_RUNTIME_POLICY.turn_limit,
    )
    assert limits == (16, 24, 48, 60)


def test_policy_dict_serializes_standard_turn_limit() -> None:
    assert STANDARD_RUNTIME_POLICY.to_policy_dict()["turn_limit"] == 48


def test_qwen4_35b_a3b_resolves_standard_tier() -> None:
    # The faceoff model must map to the standard tier (evidence: the
    # 2026-12-26 suite ran with the standard-tier turn budget).
    assert resolve_policy_tier("qwen4-35b-a3b") == "standard"

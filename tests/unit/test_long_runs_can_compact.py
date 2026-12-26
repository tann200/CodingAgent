"""A run can make room as often as its turns need (FA26-31).

Rerun 2026-12-27, pytest-440: the history was compacted at turns 41 and 67.  The
third time, at turn 105 of 120, ended the run and undid its edits.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from src.core.orchestration import inference_loop_responses as responses
from src.core.orchestration.graph.nodes.compact_node import compact_node
from src.core.orchestration.graph.runtime_policy import get_runtime_policy_for_tier


def _compact(taken: int, limit: int) -> Dict[str, Any]:
    state = {"run": {"compactions": taken, "status": "running"},
             "runtime": {"policy": {"compaction_limit": limit}},
             "history": [{"role": "user", "content": "task"}], "errors": ["context_overflow"]}
    return asyncio.run(compact_node(state, {}))


def test_35b_can_compact_often_enough_for_its_turns() -> None:
    policy = get_runtime_policy_for_tier("standard")
    # Seen: once every 26 turns at the most.
    assert policy.compaction_limit >= policy.turn_limit / 26
    assert _compact(2, policy.compaction_limit)["run"]["outcome"] == "continue"


def test_small_models_are_unchanged() -> None:
    assert get_runtime_policy_for_tier("nano").compaction_limit == 1
    assert get_runtime_policy_for_tier("compact").compaction_limit == 2


def test_there_is_still_an_end_and_it_is_named() -> None:
    patch = _compact(5, 5)
    assert "context_overflow_exhausted" in patch["errors"]
    state = {**patch, "quality_report": {"settlement": "rolled_back"}}
    status, error, _errors, _cancelled = responses._derive_run_status(state)
    assert status == "failed"
    assert error is not None and "context" in error and "5" in error and "undone" in error

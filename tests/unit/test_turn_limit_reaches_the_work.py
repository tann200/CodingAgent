"""A run gets the turns its policy promises (FA26-25)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.core.orchestration.inference_loop_state import tool_call_limit


@pytest.mark.parametrize("workflow_turns,policy_turns,expected", [
    (36, 120, 240),  # 35B: was 72, which ended a 120 turn run near turn 55
    (24, 24, 48),    # 9B and 12B: unchanged
    (20, 16, 40),    # nano: unchanged
])
def test_tool_calls_last_as_long_as_the_turns(
    workflow_turns: int, policy_turns: int, expected: int
) -> None:
    workflow = SimpleNamespace(max_turns=workflow_turns, tool_limit=14, max_tool_calls=None)
    assert tool_call_limit(workflow, policy_turns) == expected


def test_an_explicit_tool_call_limit_still_wins() -> None:
    workflow = SimpleNamespace(max_turns=36, tool_limit=14, max_tool_calls=9)
    assert tool_call_limit(workflow, 120) == 9
    assert tool_call_limit(None, 0) == 100

"""FA26-3 regression: every model call carries a per-tier output cap.

Audit 2026-12-26: one faceoff call generated 200,919 tokens in ~452 s at
444 t/s -- half of the 15471 cell's wall budget -- because no per-call
output cap existed anywhere (server log ``basalt_facoff3.log``).  The card
fix: set ``_call_kwargs["max_tokens"]`` from the policy tier in
``call_llm_for_turn_impl`` (16,384 for ``standard``; no more for smaller
tiers).  The adapter already forwards the value and clamps it to the
context window.  Traps: an operator-configured cap must not be
overridden, and ``finish_reason == "length"`` must reach the existing
truncated-turn handling even when only reasoning was produced -- a capped
call that hits the limit must nudge, never silently count as a completed
run.
"""

from __future__ import annotations

from typing import Any, Dict, get_args
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# The cap module (unit level)
# ---------------------------------------------------------------------------


def test_every_tier_sends_a_cap() -> None:
    from src.core.inference.model_output_caps import (
        TIER_OUTPUT_CAPS,
        apply_tier_call_policy,
    )
    from src.core.orchestration.graph.runtime_policy import PolicyTier

    # Every policy tier the type system knows must have a cap entry.
    for tier in get_args(PolicyTier):
        assert tier in TIER_OUTPUT_CAPS, f"tier {tier!r} has no output cap"
        kwargs: Dict[str, Any] = {}
        apply_tier_call_policy(kwargs, tier)
        assert kwargs.get("max_tokens") == TIER_OUTPUT_CAPS[tier]

    # The card's number, and the "no more for smaller tiers" constraint.
    assert TIER_OUTPUT_CAPS["standard"] == 16_384
    assert TIER_OUTPUT_CAPS["nano"] <= 16_384
    assert TIER_OUTPUT_CAPS["compact"] <= 16_384
    assert TIER_OUTPUT_CAPS["frontier"] <= 32_768


def test_configured_cap_wins() -> None:
    """Trap: never override an operator-configured cap."""
    from src.core.inference.model_output_caps import apply_tier_call_policy

    kwargs: Dict[str, Any] = {"max_tokens": 999}
    apply_tier_call_policy(kwargs, "standard")
    assert kwargs["max_tokens"] == 999


def test_missing_or_unknown_tier_defaults_to_standard_cap() -> None:
    from src.core.inference.model_output_caps import (
        TIER_OUTPUT_CAPS,
        apply_tier_call_policy,
    )

    for tier in (None, "", "weird-tier"):
        kwargs: Dict[str, Any] = {}
        apply_tier_call_policy(kwargs, tier)
        assert kwargs["max_tokens"] == TIER_OUTPUT_CAPS["standard"]


def test_tier_marker_semantics_unchanged() -> None:
    """The dual-purpose helper keeps the old ``if _pol_tier:`` semantics."""
    from src.core.inference.model_output_caps import apply_tier_call_policy

    kwargs: Dict[str, Any] = {}
    apply_tier_call_policy(kwargs, "standard")
    assert kwargs["policy_tier"] == "standard"

    kwargs2: Dict[str, Any] = {}
    apply_tier_call_policy(kwargs2, None)
    assert "policy_tier" not in kwargs2
    assert "max_tokens" in kwargs2  # every call is capped, tier or not


# ---------------------------------------------------------------------------
# Integration: call_llm_for_turn_impl actually sends the cap
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_call_llm_for_turn_sends_tier_cap() -> None:
    from src.core.orchestration.graph.nodes.frontier_turn_helpers import (
        call_llm_for_turn_impl,
    )

    captured: Dict[str, Any] = {}

    async def fake_call_model(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return {
            "ok": True,
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        }

    orchestrator = MagicMock()
    orchestrator.cancel_event = None
    orchestrator._lifecycle_clock = None

    await call_llm_for_turn_impl(
        [{"role": "user", "content": "hi"}],
        "basalt",
        "qwen4-35b-a3b",
        orchestrator,
        1,
        call_model_fn=fake_call_model,
        runtime_policy={"policy_tier": "standard"},
        tools_schema=[{"type": "function"}],
    )

    assert captured.get("max_tokens") == 16_384
    assert captured.get("policy_tier") == "standard"


@pytest.mark.asyncio
async def test_call_llm_for_turn_keeps_preconfigured_cap() -> None:
    """A cap already present in the call kwargs is never overridden."""
    from src.core.orchestration.graph.nodes.frontier_turn_helpers import (
        call_llm_for_turn_impl,
    )

    captured: Dict[str, Any] = {}

    async def fake_call_model(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return {"ok": True, "choices": [{"message": {"content": "ok"}}]}

    orchestrator = MagicMock()
    orchestrator.cancel_event = None
    orchestrator._lifecycle_clock = None

    # Simulate an upstream-configured cap by wrapping the seam the helper
    # calls: whatever lands in _call_kwargs before the cap is applied wins.
    from src.core.inference import model_output_caps as caps

    original = caps.apply_tier_call_policy

    def seeded(kwargs: Dict[str, Any], tier: Any) -> None:
        kwargs.setdefault("max_tokens", 1234)  # operator configured it
        original(kwargs, tier)

    with patch(
        "src.core.orchestration.graph.nodes.frontier_turn_helpers.apply_tier_call_policy",
        side_effect=seeded,
    ):
        await call_llm_for_turn_impl(
            [{"role": "user", "content": "hi"}],
            "basalt",
            "qwen4-35b-a3b",
            orchestrator,
            1,
            call_model_fn=fake_call_model,
            runtime_policy={"policy_tier": "standard"},
            tools_schema=[{"type": "function"}],
        )

    assert captured.get("max_tokens") == 1234


# ---------------------------------------------------------------------------
# Trap: length responses nudge, they never silently complete
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_length_reasoning_only_leads_to_nudge_not_completion() -> None:
    """A ``finish_reason == "length"`` response with only reasoning content
    must reach the existing truncated-turn handling (incomplete nudges),
    not be counted as a completed run."""
    from src.core.orchestration.graph.nodes import frontier_loop_node as fln

    state: Dict[str, Any] = {
        "task": "Fix the bug in app.py",
        "history": [],
        "tool_call_count": 0,
        "max_tool_calls": 5,
        "model_tier": "standard",
        "errors": [],
        "next_action": None,
        "files_read": {},
        "tool_last_used": {},
        "working_dir": "/tmp",
        "max_turns": 8,
    }
    call_count = 0

    async def mock_call(messages: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "reasoning_content": "thinking hard about the fix...",
                        },
                        "finish_reason": "length",
                    }
                ]
            },
            "",
            [],
        )

    orchestrator = MagicMock()
    orchestrator.cancel_event = None
    orchestrator._lifecycle_clock = None
    orchestrator.active_role = "operational"

    async def mock_prepare(**kwargs: Any) -> Any:
        return [{"role": "user", "content": "Fix the bug in app.py"}]

    with (
        patch.object(fln, "_call_llm_for_turn", side_effect=mock_call),
        patch.object(fln, "_resolve_orchestrator", return_value=orchestrator),
        patch.object(fln, "build_repo_context_block", return_value=""),
        patch.object(
            fln,
            "resolve_effective_tool_schemas",
            return_value=[
                {"type": "function", "function": {"name": "read_file"}},
            ],
        ),
        patch.object(
            fln,
            "resolve_provider_and_governor",
            return_value=("basalt", "qwen4-35b-a3b", True, None),
        ),
        patch.object(fln, "_prepare_turn_messages", side_effect=mock_prepare),
    ):
        result = await fln.frontier_loop_node(state, orchestrator)

    # Initial turn + the incomplete nudges (up to _MAX_INCOMPLETE_NUDGES):
    # the run must NOT complete on the first length-reasoning-only response.
    assert call_count >= 2, (
        "a length/reasoning-only response must trigger the incomplete-turn "
        "handling instead of completing"
    )
    errors = result.get("errors") or []
    assert errors, f"the run must not settle clean: {result!r}"

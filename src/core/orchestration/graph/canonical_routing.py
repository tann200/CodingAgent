"""Canonical routing for the unified 6-node 2026 AgentRunner state machine.

Topology:
- START -> initialize -> agent_loop
- agent_loop -> [agent_loop | approval | verify | compact | finalize]
- approval -> [agent_loop | finalize]
- verify -> [agent_loop | finalize]
- compact -> [agent_loop | finalize]
- finalize -> END
"""

from __future__ import annotations

import logging
from typing import Any, Literal, Mapping

logger = logging.getLogger(__name__)


def route_after_agent_loop(
    state: Mapping[str, Any],
) -> Literal["agent_loop", "approval", "verify", "compact", "finalize"]:
    """Route exit of agent_loop based on run outcome and action state."""
    run = state.get("run") or {}
    outcome = run.get("outcome")

    if outcome == "cancelled" or run.get("status") == "cancelled":
        return "finalize"

    if outcome == "approval_required" or state.get("awaiting_plan_approval"):
        return "approval"

    if outcome == "compact" or "context_overflow" in (state.get("errors") or []):
        return "compact"

    if outcome in ("complete", "failed"):
        return "finalize"

    if outcome == "recover" or state.get("replan_required"):
        if state.get("use_replan") is False:
            return "finalize"
        recoveries = int(run.get("recoveries") or state.get("debug_attempts") or 0)
        policy = (state.get("runtime") or {}).get("policy") or {}
        raw_limit = policy.get("recovery_limit") if isinstance(policy, Mapping) else None
        recovery_limit = int(raw_limit) if raw_limit is not None else 2
        if recovery_limit > 0 and recoveries <= recovery_limit:
            return "agent_loop"
        return "finalize"

    if outcome == "verify":
        if state.get("use_verification") is False:
            return "finalize"
        return "verify"

    if outcome == "continue":
        tool_calls = int(state.get("tool_call_count") or run.get("tool_calls") or 0)
        max_tools = int(state.get("max_tool_calls") or 0)
        if max_tools > 0 and tool_calls >= max_tools:
            if (state.get("modified_files") or state.get("last_action")) and state.get("use_verification") is not False:
                return "verify"
            return "finalize"
        return "agent_loop"

    # Fallback heuristics for transitional states
    if state.get("modified_files") or state.get("last_action"):
        if state.get("use_verification") is False:
            return "finalize"
        return "verify"

    return "finalize"


def route_after_approval(
    state: Mapping[str, Any],
) -> Literal["agent_loop", "finalize"]:
    """Route after approval node."""
    run = state.get("run") or {}
    outcome = run.get("outcome")
    status = run.get("status")

    # Explicit denial, failure, cancellation, or unresolved approval always stops
    # even if stale approval booleans from an earlier gate remain in state.
    if outcome in ("cancelled", "rejected", "failed", "approval_required") or status in (
        "cancelled",
        "failed",
    ):
        return "finalize"

    if outcome == "continue":
        return "agent_loop"

    if outcome is None and (
        bool(state.get("plan_mode_approved")) or bool(state.get("preview_confirmed"))
    ):
        return "agent_loop"
    return "finalize"


def route_after_verify(
    state: Mapping[str, Any],
) -> Literal["agent_loop", "finalize"]:
    """Route after verification node (in-loop recovery via agent_loop on failure)."""
    run = state.get("run") or {}
    outcome = run.get("outcome")

    if outcome == "continue":
        return "agent_loop"
    if outcome in ("failed", "cancelled") or run.get("status") == "cancelled":
        return "finalize"

    if outcome == "recover" or state.get("verification_passed") is False:
        if state.get("use_replan") is False:
            return "finalize"
        recoveries = int(run.get("recoveries") or state.get("debug_attempts") or 0)
        policy = (state.get("runtime") or {}).get("policy") or {}
        raw_limit = policy.get("recovery_limit") if isinstance(policy, Mapping) else None
        recovery_limit = int(raw_limit) if raw_limit is not None else 2
        # Producers increment ``recoveries`` before publishing an ``outcome``.
        # A count equal to the limit is the last permitted recovery turn; any
        # greater count must finalize. Keep this identical to the agent-loop
        # gate so one route cannot grant an extra recovery.
        if recovery_limit > 0 and recoveries <= recovery_limit:
            return "agent_loop"
        return "finalize"

    return "finalize"


def route_after_compact(
    state: Mapping[str, Any],
) -> Literal["agent_loop", "finalize"]:
    """Route after compaction node."""
    run = state.get("run") or {}
    outcome = run.get("outcome")
    errors = state.get("errors") or []

    if outcome == "continue" and "context_overflow_exhausted" not in errors:
        return "agent_loop"
    return "finalize"

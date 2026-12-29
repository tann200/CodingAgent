"""Explicit tool-surface budgets for the native AgentRunner state machine.

The runtime policy owns turn/recovery/verification budgets. This module owns only
the model-facing schema budget: how many tools may be declared in one turn and
the upper bound for the deterministic ``context-report`` token estimate.

These limits are guardrails, not provider tokenizers or service-level targets.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Sequence


@dataclass(frozen=True)
class ToolBudget:
    """Bounded model-facing tool surface for one runtime policy tier."""

    policy_tier: str
    max_visible_tools: int
    max_schema_tokens: int


_TOOL_BUDGETS: Dict[str, ToolBudget] = {
    "nano": ToolBudget("nano", 10, 1_300),
    "compact": ToolBudget("compact", 10, 1_300),
    "standard": ToolBudget("standard", 14, 1_900),
    "frontier": ToolBudget("frontier", 18, 2_500),
}

# Tools that may be displaced when a live-state or explicitly unlocked tool
# needs one of the limited schema slots. Core read/edit/execution tools stay
# visible unless the curated toolset itself omits them.
_DISPLACABLE_BASE_TOOLS: frozenset[str] = frozenset(
    {"delete_file", "find_symbol", "manage_todo", "read_web_page", "web_search"}
)

# MCP tools consume the same overall budget, but an external server must not be
# able to displace the whole built-in surface in one turn.
_MAX_VISIBLE_MCP_TOOLS: Dict[str, int] = {
    "nano": 2,
    "compact": 3,
    "standard": 6,
    "frontier": 10,
}


def is_model_visible_mcp(entry: Any) -> bool:
    """Return whether an MCP registry entry is explicitly model-visible.

    MCP servers may register many tools. Only entries marked ``direct``,
    ``deferred``, or ``codemode`` — or explicitly allowlisted by a preset/group
    unlock — may enter a model-facing schema set. Everything else stays
    registered but hidden.

    PK-13: a server whose tools a matching pack groups is pack-managed: its
    entries never enter the plain MCP set (a loaded group's tools are exposed
    by the runtime policy's group path instead), so tools that no group names
    stay hidden.
    """
    if not isinstance(entry, Mapping):
        return False
    server = str(entry.get("mcp_server") or "")
    if server:
        from src.tools.tool_group_tools import is_pack_managed_server

        if is_pack_managed_server(server):
            return False
    if str(entry.get("schema_visibility") or "").strip().lower() == "alias_only":
        return False
    exposure = str(
        entry.get("exposure") or entry.get("model_exposure") or ""
    ).strip().lower()
    if exposure not in {"direct", "deferred", "codemode"}:
        return False
    # M-H6: Respect explicit policy allowlist exclusion even when exposure is direct/deferred.
    if entry.get("allowlisted") is False:
        return False
    return True


def prioritize_tool_names(
    base_names: List[str], extra_names: List[str], *, remote_names: List[str] | None = None,
) -> List[str]:
    """Order tool names so bounded selection keeps core tools before extras.

    Explicitly unlocked tools are placed first because they were requested by
    live state or the model. Protected baseline tools follow, then MCP tools.
    Displaceable baseline tools come last.
    """
    seen: set[str] = set()
    ordered_extras: List[str] = []
    for name in extra_names:
        if name not in seen:
            seen.add(name)
            ordered_extras.append(name)

    ordered_base: List[str] = []
    ordered_displaceable: List[str] = []
    for name in base_names:
        if name in seen:
            continue
        seen.add(name)
        if name in _DISPLACABLE_BASE_TOOLS:
            ordered_displaceable.append(name)
        else:
            ordered_base.append(name)

    return list(dict.fromkeys([
        *ordered_extras, *ordered_base, *(remote_names or []), *ordered_displaceable,
    ]))


def get_tool_budget(policy_tier: str | Mapping[str, Any] | None) -> ToolBudget:
    """Return the tool budget for *policy_tier*, defaulting to ``standard``."""
    if isinstance(policy_tier, Mapping):
        policy_tier = str(policy_tier.get("policy_tier") or "standard")
    key = str(policy_tier or "standard").strip().lower()
    return _TOOL_BUDGETS.get(key, _TOOL_BUDGETS["standard"])


def mcp_tool_limit(policy_tier: str | Mapping[str, Any] | None) -> int:
    """Return the maximum model-visible MCP tools for *policy_tier*."""
    if isinstance(policy_tier, Mapping):
        policy_tier = str(policy_tier.get("policy_tier") or "standard")
    key = str(policy_tier or "standard").strip().lower()
    return _MAX_VISIBLE_MCP_TOOLS.get(key, _MAX_VISIBLE_MCP_TOOLS["standard"])


def budget_violations(
    policy_tier: str | Mapping[str, Any] | None,
    *,
    visible_tools: int,
    schema_tokens: int,
) -> List[str]:
    """Return human-readable budget violations; an empty list means compliant."""
    budget = get_tool_budget(policy_tier)
    violations: List[str] = []
    if visible_tools > budget.max_visible_tools:
        violations.append(
            f"visible tools {visible_tools} exceeds {budget.max_visible_tools} "
            f"for {budget.policy_tier}"
        )
    if schema_tokens > budget.max_schema_tokens:
        violations.append(
            f"tool-schema tokens {schema_tokens} exceeds {budget.max_schema_tokens} "
            f"for {budget.policy_tier}"
        )
    return violations


def effective_tool_limit(
    policy_tier: str | Mapping[str, Any] | None,
    configured_limit: int,
) -> int:
    """Clamp a configured tool limit to the explicit model-facing budget."""
    budget = get_tool_budget(policy_tier)
    return max(1, min(max(1, int(configured_limit)), budget.max_visible_tools))


def estimate_tokens(text: str) -> int:
    """Deterministic four-characters-per-token estimate used by diagnostics."""
    return (len(text) + 3) // 4


def bounded_surface(
    policy_tier: str | Mapping[str, Any],
    base_names: Sequence[str],
) -> List[str]:
    """The tool names the bounded selection keeps for *policy_tier*.

    The runtime's own priority: unlocked and core tools first, displacable
    baseline tools last; the first ``max_visible_tools`` are what a model
    sees when the toolset is larger than the cap.  Diagnostics use this to
    report the surface a model actually gets, not the raw toolset (D8).
    """
    if isinstance(policy_tier, Mapping):
        policy_tier = str(policy_tier.get("policy_tier") or "standard")
    key = str(policy_tier or "standard").strip().lower()
    budget = _TOOL_BUDGETS.get(key, _TOOL_BUDGETS["standard"])
    cap = effective_tool_limit(key, budget.max_visible_tools)
    priority = prioritize_tool_names(list(base_names), [], remote_names=[])
    return priority[:cap]


def select_bounded_schemas(
    schemas: List[Dict[str, Any]],
    priority: List[str],
    policy_tier: str,
    configured_limit: int,
) -> List[Dict[str, Any]]:
    """Select whole schemas by priority, keeping the original wire order."""
    by_name = {s["function"]["name"]: s for s in schemas}
    char_limit = get_tool_budget(policy_tier).max_schema_tokens * 4
    tool_limit = effective_tool_limit(policy_tier, configured_limit)
    selected: set[str] = set()
    chars = 2  # JSON list brackets
    for name in priority:
        if name not in by_name or name in selected:
            continue
        if len(selected) >= tool_limit:
            break
        try:
            size = len(json.dumps(by_name[name], ensure_ascii=False, allow_nan=False))
        except (TypeError, ValueError, RecursionError):
            continue  # Malformed schema is not model-visible.
        size += 2 if selected else 0  # JSON list separator
        if chars + size <= char_limit:
            chars += size
            selected.add(name)
    return [s for s in schemas if s["function"]["name"] in selected]

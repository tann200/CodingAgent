"""Model-facing MCP tool names, collision handling, and legacy aliases.

The registry keeps ``mcp__<server>__<tool>`` as the canonical callable name.
The historical ``<server>/<tool>`` key remains an executable alias so existing
prompts, sessions, and tests keep working. Alias entries are hidden from
default schema output to avoid double-counting one tool.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping, Optional

from src.core.orchestration.graph.tool_budget import is_model_visible_mcp

_NON_ALNUM = re.compile(r"[^a-zA-Z0-9]+")


def normalize_name_part(value: str) -> str:
    """Normalize one MCP name component to stable lowercase snake case."""
    normalized = _NON_ALNUM.sub("_", str(value or "")).strip("_").lower()
    return normalized or "unnamed"


def model_facing_tool_name(server: str, tool: str) -> str:
    """Return the preferred model-facing MCP tool name."""
    return f"mcp__{normalize_name_part(server)}__{normalize_name_part(tool)}"


def legacy_tool_name(server: str, tool: str) -> str:
    """Return the historical internal registry key."""
    return f"{server}/{tool}"


def _collision_suffix(server: str, tool: str) -> str:
    digest = hashlib.sha256(f"{server}/{tool}".encode("utf-8")).hexdigest()
    return digest[:8]


def _policy_exposure(policy: Optional[Mapping[str, Any]]) -> str:
    if not policy:
        return "hidden"
    value = str(policy.get("exposure") or "hidden").strip().lower()
    return value or "hidden"


def _is_allowlisted(policy: Optional[Mapping[str, Any]], tool: str) -> bool:
    if not policy:
        return False
    declared = policy.get("tools") or []
    if isinstance(declared, str):
        declared = [declared]
    if not isinstance(declared, (list, tuple, set)):
        return False
    return tool in {str(item) for item in declared}


def register_mcp_tool(
    registry: Any,
    *,
    server: str,
    tool: str,
    fn: Any,
    description: str,
    input_schema: Any,
    policy: Optional[Mapping[str, Any]] = None,
) -> str:
    """Register a discovered MCP tool and return its canonical registry name."""
    canonical = model_facing_tool_name(server, tool)
    legacy = legacy_tool_name(server, tool)

    existing = registry.get(canonical) if hasattr(registry, "get") else None
    if isinstance(existing, Mapping):
        same_tool = (
            existing.get("origin") == "mcp"
            and str(existing.get("mcp_legacy") or "") == legacy
        )
        if not same_tool:
            canonical = f"{canonical}_{_collision_suffix(server, tool)}"

    registry.register(
        name=canonical,
        fn=fn,
        description=description,
        schema=input_schema,
        origin="mcp",
    )
    entry = registry.get(canonical) if hasattr(registry, "get") else None
    if isinstance(entry, dict):
        entry["exposure"] = _policy_exposure(policy)
        entry["allowlisted"] = _is_allowlisted(policy, tool)
        entry["mcp_server"] = server
        entry["mcp_tool"] = tool
        entry["mcp_legacy"] = legacy
        if policy and "readOnly" in policy:
            entry["readOnly"] = bool(policy["readOnly"])
        if policy and policy.get("toolsets"):
            entry["toolsets"] = list(policy["toolsets"])

    if hasattr(registry, "alias"):
        registry.alias(legacy, canonical)
    else:  # lightweight mock registries used in unit tests
        try:
            registry.register(legacy, fn, description=description, origin="mcp")
        except TypeError:
            registry.register(legacy, fn, description=description)
    return canonical


def is_visible_mcp_entry(entry: Any) -> bool:
    """Compatibility helper for callers that only have a registry entry."""
    return is_model_visible_mcp(entry)

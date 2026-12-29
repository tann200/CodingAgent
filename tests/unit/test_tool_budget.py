"""Effective tool-surface budget and MCP exposure tests."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List

from src.core.orchestration.graph import runtime_policy as rp
from src.core.orchestration.graph.tool_budget import (
    budget_violations,
    effective_tool_limit,
    estimate_tokens,
    get_tool_budget,
    prioritize_tool_names,
)
from src.tools._registry import build_registry


_EMPTY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}


def _noop(**_kwargs: Any) -> Dict[str, Any]:
    return {"ok": True}


def _clean_registry(tmp_path: Any) -> Any:
    """Build a registry with no MCP entries inherited from other test state."""
    reg = build_registry(working_dir=str(tmp_path))
    for name, entry in list(reg.tools.items()):
        if entry.get("origin") == "mcp":
            reg.tools.pop(name, None)
    return reg


def _register_mcp(reg: Any, name: str) -> None:
    reg.register(
        name,
        _noop,
        description=f"MCP tool {name}",
        origin="mcp",
        schema=_EMPTY_SCHEMA,
    )


def _orchestrator(reg: Any, workdir: Any) -> SimpleNamespace:
    return SimpleNamespace(
        tool_registry=reg,
        working_dir=str(workdir),
        explore_mode=False,
        execute_tool=lambda _args: {"ok": True},
    )


def _schema_names(schemas: List[Dict[str, Any]]) -> set[str]:
    return {str(schema["function"]["name"]) for schema in schemas}


def test_tool_budget_helpers() -> None:
    assert get_tool_budget("nano").max_visible_tools == 10
    assert get_tool_budget("compact").max_visible_tools == 10
    assert get_tool_budget("standard").max_visible_tools == 14
    assert get_tool_budget("frontier").max_visible_tools == 18

    assert effective_tool_limit("frontier", 25) == 18
    assert effective_tool_limit("compact", 4) == 4

    violations = budget_violations(
        "compact", visible_tools=11, schema_tokens=1_400
    )
    assert len(violations) == 2
    assert "visible tools 11" in violations[0]
    assert "tool-schema tokens 1400" in violations[1]
    assert budget_violations("frontier", visible_tools=18, schema_tokens=2_000) == []


def test_prioritize_tool_names_keeps_core_tools_before_displaceable() -> None:
    ordered = prioritize_tool_names(
        ["read_file", "delete_file", "web_search", "bash"],
        ["srv/tool"],
    )
    assert ordered == ["srv/tool", "read_file", "bash", "delete_file", "web_search"]


def test_mcp_tools_hidden_until_explicitly_exposed(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(rp, "_is_lsp_available", lambda _wd=None: False)
    reg = _clean_registry(tmp_path)
    _register_mcp(reg, "srv/hidden")
    _register_mcp(reg, "srv/visible")
    reg.tools["srv/visible"]["exposure"] = "direct"

    names = _schema_names(
        rp.resolve_effective_tool_schemas(
            _orchestrator(reg, tmp_path), rp.FRONTIER_RUNTIME_POLICY
        )
    )

    assert "srv/hidden" not in names
    assert "srv/visible" in names
    assert len(names) <= rp.FRONTIER_RUNTIME_POLICY.tool_limit


def test_exposed_mcp_tools_count_toward_effective_limit(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(rp, "_is_lsp_available", lambda _wd=None: False)
    reg = _clean_registry(tmp_path)
    for idx in range(4):
        _register_mcp(reg, f"srv/tool-{idx}")
        reg.tools[f"srv/tool-{idx}"]["exposure"] = "deferred"

    names = _schema_names(
        rp.resolve_effective_tool_schemas(
            _orchestrator(reg, tmp_path), rp.COMPACT_RUNTIME_POLICY
        )
    )

    assert len(names) <= rp.COMPACT_RUNTIME_POLICY.tool_limit
    visible_mcp = [name for name in names if name.startswith("srv/tool-")]
    assert 0 < len(visible_mcp) <= rp.mcp_tool_limit(rp.COMPACT_RUNTIME_POLICY)
    assert "srv/hidden" not in names


def test_live_registry_skips_oversized_and_unknown_mcp_schemas(tmp_path):
    from src.core.mcp.tool_names import register_mcp_tool
    from src.core.orchestration.orchestrator import Orchestrator

    orch = Orchestrator(working_dir=str(tmp_path))
    try:
        reg = orch.tool_registry
        for name, exposure, schema in (
            ("big", "direct", {"type": "object", "properties": {"field": {"enum": ["x" * 24_000]}}}),
            ("small", "direct", _EMPTY_SCHEMA),
            ("unknown", "unrecognized-mode", _EMPTY_SCHEMA),
        ):
            register_mcp_tool(
                reg, server="fixture", tool=name, fn=_noop, description="Fixture schema",
                input_schema=schema, policy={"exposure": exposure, "tools": [name]},
            )
        policy = rp.COMPACT_RUNTIME_POLICY
        schemas = rp.resolve_effective_tool_schemas(orch, policy)
        names = _schema_names(schemas)
        assert {"read_file", "mcp__fixture__small"} <= names
        assert {"mcp__fixture__big", "mcp__fixture__unknown"}.isdisjoint(names)
        assert estimate_tokens(json.dumps(schemas, ensure_ascii=False)) <= get_tool_budget("compact").max_schema_tokens
    finally:
        orch.close()


def test_live_registry_does_not_fall_back_to_unfiltered_schemas(tmp_path, monkeypatch):
    reg = _clean_registry(tmp_path)

    def fail(_toolset):
        raise RuntimeError("no toolset")

    monkeypatch.setattr("src.config.toolsets.loader.get_tools_for_toolset", fail)
    assert rp.resolve_effective_tool_schemas(_orchestrator(reg, tmp_path), rp.FRONTIER_RUNTIME_POLICY) == []


def test_only_one_tool_group_is_exposed_per_turn(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(rp, "_is_lsp_available", lambda _wd=None: False)
    monkeypatch.setattr(
        "src.tools.tool_group_tools.get_tools_for_group",
        lambda group, _orchestrator=None: {
            "group-a": ["group_a_tool"],
            "group-b": ["group_b_tool"],
        }.get(group, []),
    )

    reg = build_registry(working_dir=str(tmp_path))
    reg.register(
        "group_a_tool",
        _noop,
        description="Group A tool",
        schema=_EMPTY_SCHEMA,
    )
    reg.register(
        "group_b_tool",
        _noop,
        description="Group B tool",
        schema=_EMPTY_SCHEMA,
    )
    orch = _orchestrator(reg, tmp_path)
    orch._loaded_tool_groups = ["group-b", "group-a"]

    names = _schema_names(
        rp.resolve_effective_tool_schemas(orch, rp.FRONTIER_RUNTIME_POLICY)
    )

    assert "group_a_tool" in names
    assert "group_b_tool" not in names
    assert len(names) <= rp.FRONTIER_RUNTIME_POLICY.tool_limit

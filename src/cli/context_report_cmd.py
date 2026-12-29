"""Offline prompt & tool-schema token budget report (`codingagent context-report`).

TASK-28: Prints estimated token breakdown for static system prompt, project
instruction files (``AGENTS.md`` / ``CLAUDE.md``), bundled/workspace skills,
and OpenAI tool JSON schemas per tier without contacting any LLM provider.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from src.core.orchestration.graph.tool_budget import budget_violations, estimate_tokens, get_tool_budget


_VALID_TIERS: Tuple[str, ...] = (
    "nano",
    "compact-flat",
    "standard-flat",
    "frontier-flat",
)
_TIER_TO_MODEL_TIER: Dict[str, str] = {
    "nano": "nano",
    "compact-flat": "small",
    "standard-flat": "medium",
    "frontier-flat": "frontier",
}
_TIER_TO_TOOLSET: Dict[str, str] = {
    "nano": "compact-flat",
    "compact-flat": "compact-flat",
    "standard-flat": "standard-flat",
    "frontier-flat": "frontier-flat",
}
_TIER_TO_POLICY: Dict[str, str] = {
    "nano": "nano",
    "compact-flat": "compact",
    "standard-flat": "standard",
    "frontier-flat": "frontier",
}


def _offline_mcp_tool(**_kwargs: Any) -> Dict[str, Any]:
    """Never-invoked callable used only to build offline MCP tool schemas."""
    return {"ok": True}


def _collect_mcp_report(
    wd: Path,
    registry: Any,
    *,
    include_mcp: bool,
    tier_schemas: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Register declared MCP tools offline and report redacted metadata.

    This does not start an MCP server or contact a provider. It reads only the
    resolved config, registers declared tool names with the same ``origin=mcp``
    marker used by live clients, and lets the normal runtime-policy filter decide
    which ones are model-visible. Secret values are never copied into the report;
    only environment-variable *names* are retained.
    """
    from src.core.config_loader import get_mcp_servers

    servers = get_mcp_servers(working_dir=wd)
    registered: List[str] = []
    declared: List[str] = []
    toolsets_by_server: Dict[str, List[str]] = {}
    env_var_names: set[str] = set()
    enabled_servers = 0

    minimal_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    for server in servers:
        if not isinstance(server, dict):
            continue
        name = str(server.get("name") or "").strip()
        if not name or server.get("enabled") is False:
            continue
        enabled_servers += 1

        raw_toolsets = server.get("toolsets")
        if isinstance(raw_toolsets, (list, tuple, set)):
            toolsets_by_server[name] = sorted(
                {str(value) for value in raw_toolsets if str(value).strip()}
            )
        elif isinstance(raw_toolsets, str) and raw_toolsets.strip():
            toolsets_by_server[name] = [
                value.strip() for value in raw_toolsets.split(",") if value.strip()
            ]

        raw_token_var = server.get("bearerTokenEnvVar") or server.get("tokenEnvVar")
        if isinstance(raw_token_var, str) and raw_token_var.strip():
            env_var_names.add(raw_token_var.strip())
        raw_env = server.get("env")
        if isinstance(raw_env, dict):
            env_var_names.update(str(key) for key in raw_env if str(key).strip())

        raw_tools = server.get("tools")
        if not isinstance(raw_tools, (list, tuple, set)):
            continue
        exposure = str(server.get("exposure") or "hidden").strip().lower() or "hidden"
        for raw_tool in raw_tools:
            tool_name = str(raw_tool).strip()
            if not tool_name:
                continue
            internal_name = f"{name}/{tool_name}"
            declared.append(tool_name)
            if internal_name not in registered:
                registry.register(
                    internal_name,
                    _offline_mcp_tool,
                    description=f"MCP tool {tool_name} from {name}",
                    origin="mcp",
                    schema=minimal_schema,
                )
                registered.append(internal_name)
            entry = registry.get(internal_name) or {}
            # An explicit `tools` entry is a CodingAgent-side allowlist. Unknown
            # tools discovered from a live server remain hidden unless a preset
            # or group unlock marks them visible.
            entry["exposure"] = exposure
            entry["allowlisted"] = True
            entry["mcp_server"] = name

    schema_names = {
        str((schema.get("function") or {}).get("name") or "")
        for schema in tier_schemas
        if isinstance(schema, dict)
    }
    visible = sorted(name for name in registered if name in schema_names)
    return {
        "included": bool(include_mcp),
        "configured_servers": len(servers),
        "enabled_servers": enabled_servers,
        "declared_tools": sorted(set(declared)),
        "registered_tools": sorted(registered),
        "visible_tools": visible,
        "hidden_tools": sorted(set(registered) - set(visible)),
        "toolsets_by_server": toolsets_by_server,
        "env_var_names": sorted(env_var_names),
    }


def build_context_report(
    *,
    workdir: Optional[str] = None,
    tier: str = "compact-flat",
    include_mcp: bool = False,
) -> Dict[str, Any]:
    """Compute an offline token breakdown for *tier* in *workdir*."""
    from src.core.context.context_builder import ContextBuilder
    from src.core.context.instruction_files import (
        discover_instruction_files,
        get_instruction_budget_for_tier,
        render_instruction_files,
    )
    from src.core.orchestration.registry_builder import example_registry

    if tier not in _VALID_TIERS:
        raise ValueError(f"Unknown tier {tier!r}; expected one of {', '.join(_VALID_TIERS)}")

    wd = Path(workdir).resolve() if workdir else Path.cwd().resolve()
    model_tier = _TIER_TO_MODEL_TIER[tier]

    # 1. Base static system prompt (identity + operational role)
    builder = ContextBuilder(working_dir=str(wd))
    base_identity = getattr(builder, "soul", "") or ""
    roles_map: Dict[str, str] = getattr(builder, "roles", None) or {}
    role_prompt = roles_map.get("operational") or roles_map.get("coder") or ""
    base_prompt_text = "\n\n".join(p for p in (base_identity, role_prompt) if p.strip())
    base_chars = len(base_prompt_text)
    base_tokens = estimate_tokens(base_prompt_text)

    # 2. Project instruction files (AGENTS.md / CLAUDE.md hierarchy), tier-scaled (OPT-03)
    inst_budget_chars, inst_include_arch = get_instruction_budget_for_tier(model_tier)
    inst_files = discover_instruction_files(
        wd, include_architecture=inst_include_arch, model_tier=model_tier
    )
    inst_rendered = (
        render_instruction_files(
            inst_files, max_total_chars=inst_budget_chars, model_tier=model_tier
        )
        if inst_files
        else ""
    )
    inst_chars = len(inst_rendered)
    inst_tokens = estimate_tokens(inst_rendered)

    # 3. Skills inventory (full bodies vs compact metadata index)
    skills_map: Dict[str, str] = dict(getattr(builder, "skills", None) or {})
    skills_full_chars = sum(len(v or "") for v in skills_map.values())
    skills_full_tokens = estimate_tokens("".join(skills_map.values()))
    compact_bundled = tier in ("nano", "compact-flat")
    skills_catalog_text = (
        builder.get_skill_catalog_text(compact_bundled=compact_bundled)
        if hasattr(builder, "get_skill_catalog_text")
        else "\n".join(
            f"- {name}: {(body.strip().splitlines()[0] if body and body.strip() else name)[:100]}"
            for name, body in sorted(skills_map.items())
        )
    )
    skills_catalog_tokens = estimate_tokens(skills_catalog_text)

    # 4. Tool JSON schemas for selected flat tier, plus explicitly registered MCP tools.
    registry = example_registry()
    policy_tier = _TIER_TO_POLICY[tier]

    if include_mcp:
        from src.core.orchestration.graph.runtime_policy import (
            get_runtime_policy_for_tier,
            resolve_effective_tool_schemas,
        )

        mcp_report = _collect_mcp_report(
            wd, registry, include_mcp=True, tier_schemas=[]
        )
        orchestrator = SimpleNamespace(
            tool_registry=registry,
            working_dir=str(wd),
            explore_mode=False,
            execute_tool=lambda _args: {"ok": True},
        )
        tier_schemas = resolve_effective_tool_schemas(
            orchestrator, get_runtime_policy_for_tier(policy_tier)  # type: ignore[arg-type]
        )
        schema_names = {
            str((schema.get("function") or {}).get("name") or "")
            for schema in tier_schemas
            if isinstance(schema, dict)
        }
        mcp_report["visible_tools"] = sorted(
            name for name in mcp_report["registered_tools"] if name in schema_names
        )
        mcp_report["hidden_tools"] = sorted(
            set(mcp_report["registered_tools"]) - set(mcp_report["visible_tools"])
        )
    else:
        from src.config.toolsets.loader import get_tools_for_toolset
        from src.core.orchestration.graph.runtime_policy import _is_conditionally_active_tool

        # The default surface: conditionally active tools are counted with a
        # gate that has no project context, so a tool that only appears with
        # a live state (a CI report, for ``test_report``) stays out.
        tool_names = {
            name
            for name in (get_tools_for_toolset(_TIER_TO_TOOLSET[tier]) or [])
            if _is_conditionally_active_tool(name, None)
        }
        all_schemas = registry.get_openai_functions(
            include_aliases=False,
            compact=(policy_tier in ("nano", "compact")),
        )
        tier_schemas = []
        for schema in all_schemas:
            fn_block = schema.get("function") if isinstance(schema, dict) else None
            name = str((fn_block or {}).get("name") or "")
            if name in tool_names:
                tier_schemas.append(schema)
        # D8 (MCP-4): the report shows the surface the bounded selection
        # keeps.  A toolset larger than the tier cap reports the tools a
        # model actually sees: the runtime's own priority, so a displacable
        # tool is the one left out — not an arbitrary one.
        from src.core.orchestration.graph.tool_budget import bounded_surface

        keep = set(
            bounded_surface(
                policy_tier,
                [
                    name
                    for name in (get_tools_for_toolset(_TIER_TO_TOOLSET[tier]) or [])
                    if name in tool_names
                ],
            )
        )
        if len(tier_schemas) > len(keep):
            tier_schemas = [
                schema
                for schema in tier_schemas
                if str((schema.get("function") or {}).get("name") or "") in keep
            ]
        mcp_report = _collect_mcp_report(
            wd, registry, include_mcp=False, tier_schemas=[]
        )

    per_tool: List[Dict[str, Any]] = []
    for schema in tier_schemas:
        fn_block = schema.get("function") if isinstance(schema, dict) else None
        name = str((fn_block or {}).get("name") or "")
        serialized = json.dumps(schema, ensure_ascii=False)
        per_tool.append(
            {
                "name": name,
                "chars": len(serialized),
                "tokens": estimate_tokens(serialized),
            }
        )
    per_tool.sort(key=lambda item: (-int(item["tokens"]), str(item["name"])))
    tools_serialized = json.dumps(tier_schemas, ensure_ascii=False)
    tools_chars = len(tools_serialized)
    tools_tokens = estimate_tokens(tools_serialized)

    budget = get_tool_budget(policy_tier)
    budget_warnings = budget_violations(
        policy_tier,
        visible_tools=len(tier_schemas),
        schema_tokens=tools_tokens,
    )

    total_upfront_tokens = base_tokens + inst_tokens + skills_catalog_tokens + tools_tokens
    total_upfront_chars = base_chars + inst_chars + len(skills_catalog_text) + tools_chars

    return {
        "workdir": str(wd),
        "tier": tier,
        "model_tier": _TIER_TO_MODEL_TIER[tier],
        "sections": {
            "base_prompt": {"chars": base_chars, "tokens": base_tokens},
            "instruction_files": {
                "count": len(inst_files),
                "paths": [str(f.path) for f in inst_files],
                "chars": inst_chars,
                "tokens": inst_tokens,
                "budget_chars": inst_budget_chars,
                "include_architecture": inst_include_arch,
            },
            "skills_catalog": {
                "count": len(skills_map),
                "catalog_chars": len(skills_catalog_text),
                "catalog_tokens": skills_catalog_tokens,
                "full_bodies_chars": skills_full_chars,
                "full_bodies_tokens": skills_full_tokens,
            },
            "tool_schemas": {
                "count": len(tier_schemas),
                "chars": tools_chars,
                "tokens": tools_tokens,
                "budget_max_tools": budget.max_visible_tools,
                "budget_max_tokens": budget.max_schema_tokens,
                "budget_violations": budget_warnings,
                "top_tools": per_tool[:5],
            },
            "mcp": mcp_report,
        },
        "totals": {
            "upfront_chars": total_upfront_chars,
            "upfront_tokens": total_upfront_tokens,
            "pct_of_16k": round((total_upfront_tokens / 16_384) * 100.0, 2),
            "pct_of_32k": round((total_upfront_tokens / 32_768) * 100.0, 2),
        },
    }


def _print_context_report(report: Dict[str, Any]) -> None:
    sec = report["sections"]
    tot = report["totals"]
    print(f"\nCodingAgent Context Report — tier: {report['tier']} ({report['workdir']})")
    print("-" * 72)
    print(
        f"  Base prompt (identity+role) : {sec['base_prompt']['tokens']:6,d} tok "
        f"({sec['base_prompt']['chars']:,d} chars)"
    )
    print(
        f"  Instruction files ({sec['instruction_files']['count']:2d})      : "
        f"{sec['instruction_files']['tokens']:6,d} tok "
        f"({sec['instruction_files']['chars']:,d} chars)"
    )
    print(
        f"  Skills catalog ({sec['skills_catalog']['count']:2d} skills) : "
        f"{sec['skills_catalog']['catalog_tokens']:6,d} tok "
        f"(full bodies on disk: {sec['skills_catalog']['full_bodies_tokens']:,d} tok)"
    )
    print(
        f"  Tool schemas ({sec['tool_schemas']['count']:2d} tools)     : "
        f"{sec['tool_schemas']['tokens']:6,d} tok "
        f"({sec['tool_schemas']['chars']:,d} chars)"
    )
    print(
        f"  Tool schema budget                     : "
        f"{sec['tool_schemas']['budget_max_tools']:2d} tools / "
        f"{sec['tool_schemas']['budget_max_tokens']:,d} tok"
    )
    mcp = sec.get("mcp") or {}
    if mcp.get("included"):
        print(
            f"  MCP tools ({mcp.get('enabled_servers', 0):2d} servers)      : "
            f"{len(mcp.get('visible_tools', [])):2d} visible / "
            f"{len(mcp.get('registered_tools', [])):2d} registered"
        )
    for warning in sec["tool_schemas"]["budget_violations"]:
        print(f"    BUDGET BREACH: {warning}")
    print("-" * 72)
    print(
        f"  Total upfront static budget : {tot['upfront_tokens']:6,d} tok "
        f"({tot['pct_of_16k']:.1f}% of 16K | {tot['pct_of_32k']:.1f}% of 32K)"
    )
    top_tools = sec["tool_schemas"]["top_tools"]
    if top_tools:
        print("\n  Heaviest tool schemas:")
        for item in top_tools:
            print(f"    - {item['name']:<24s} {item['tokens']:5,d} tok ({item['chars']:,d} chars)")
    print()


def run_context_report(args: Any) -> int:
    """CLI entry point for ``codingagent context-report``."""
    tier = getattr(args, "tier", None) or "compact-flat"
    workdir = getattr(args, "workdir", None)
    as_json = bool(getattr(args, "json", False))
    include_mcp = bool(getattr(args, "include_mcp", False))
    try:
        report = build_context_report(
            workdir=workdir, tier=tier, include_mcp=include_mcp
        )
    except ValueError as exc:
        print(f"Error: {exc}")
        return 2
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _print_context_report(report)
    return 0

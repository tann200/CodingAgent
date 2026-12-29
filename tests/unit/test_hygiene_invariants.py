"""Permanent architectural & hygiene invariants (Phase D4).

Enforces structural boundaries so regressions cannot quietly creep back in:
1. Zero ``tui.*`` imports anywhere inside ``src/`` except the dispatch boundary
   ``src/main.py``.
2. 100% of built-in registered tools have explicit Pydantic contracts in
   ``src/core/orchestration/tool_contracts.py``, and the registered built-in
   tool count stays slim (<= 26; the cap moved 25 -> 26 with the gated
   ``test_report`` tool of day ticket D2 / CI-3).
3. ``src/cli/init_cmd.py:_KNOWN_KEYS`` stays synchronized with active config
   keys (``mcp``, ``web``, ``roles``, ``preview_confirmation``,
   ``graph_checkpointing``, ``verify``).
4. Every tool declared in the canonical flat YAML toolsets is registered in
   ``build_registry()``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import yaml


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_no_reverse_tui_imports_inside_src():
    """Core orchestration, CLI subcommands, and tools must never import ``tui.*``."""
    violations: list[str] = []
    src_root = _REPO_ROOT / "src"
    allowed_entrypoint = (src_root / "main.py").resolve()

    for py_file in sorted(src_root.rglob("*.py")):
        if py_file.resolve() == allowed_entrypoint:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "tui" or alias.name.startswith("tui."):
                        violations.append(f"{py_file.relative_to(_REPO_ROOT)}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod == "tui" or mod.startswith("tui."):
                    violations.append(f"{py_file.relative_to(_REPO_ROOT)}:{node.lineno} from {mod}")

    assert violations == [], "Reverse tui.* imports found in src/:\n" + "\n".join(violations)


def test_builtin_tool_registry_slim_and_100pct_contract_covered():
    """Built-in registered tools must stay <= 26 and 100% covered by tool_contracts."""
    from src.core.orchestration.tool_contracts import _TOOL_CONTRACTS
    from src.tools._registry import build_registry

    reg = build_registry()
    registered = set(reg.list())

    assert len(registered) <= 26, (
        f"Built-in tool registry bloated to {len(registered)} tools (cap 26): {sorted(registered)}"
    )
    missing_contracts = sorted(registered - set(_TOOL_CONTRACTS.keys()))
    assert missing_contracts == [], (
        f"Registered built-in tools missing explicit Pydantic contracts: {missing_contracts}"
    )


def test_init_cmd_known_keys_stay_synced():
    """Config validation _KNOWN_KEYS must cover all live top-level settings sections."""
    from src.cli.init_cmd import _KNOWN_KEYS

    required = {
        "mcp",
        "web",
        "roles",
        "preview_confirmation",
        "graph_checkpointing",
        "verify",
    }
    missing = sorted(required - set(_KNOWN_KEYS))
    assert missing == [], f"src/cli/init_cmd.py:_KNOWN_KEYS missing keys: {missing}"


def test_every_flat_yaml_toolset_tool_is_registered():
    """Every tool listed in canonical flat YAML toolsets must exist in build_registry()."""
    from src.tools._registry import build_registry

    reg = build_registry()
    registered = set(reg.list())
    toolsets_dir = _REPO_ROOT / "src" / "config" / "toolsets"

    missing_by_file: dict[str, list[str]] = {}
    for name in ("compact-flat.yaml", "standard-flat.yaml", "frontier-flat.yaml"):
        path = toolsets_dir / name
        assert path.exists(), f"Missing canonical toolset file: {path}"
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        tools = doc.get("tools") or []
        missing = [t for t in tools if t not in registered]
        if missing:
            missing_by_file[name] = missing

    assert missing_by_file == {}, f"Unregistered tools referenced in flat toolsets: {missing_by_file}"

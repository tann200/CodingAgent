"""Guards against TUI presentation code reaching around the AgentBridge."""

from __future__ import annotations

import ast
from pathlib import Path

_BACKEND_PREFIXES = ("src.core", "src.tools", "src.inference", "src.cli")
_BACKEND_PATH_MARKERS = ("src/core/", "src/tools/", "src/inference/", "src/cli/")

# Only bridge implementation modules may talk to backend packages directly.
# Presentation modules use AgentBridge/BridgeUiServicesMixin adapters instead.
_BRIDGE_IMPLEMENTATION_FILES = {
    "tui_src/ui/core_bridge.py",
    "tui_src/ui/_bridge_agent.py",
    "tui_src/ui/_bridge_approvals.py",
    "tui_src/ui/_bridge_context.py",
    "tui_src/ui/_bridge_find_server.py",
    "tui_src/ui/_bridge_mcp.py",
    "tui_src/ui/_bridge_provider.py",
    "tui_src/ui/_bridge_provider_actions.py",
    "tui_src/ui/_bridge_provider_services.py",
    "tui_src/ui/_bridge_session.py",
    "tui_src/ui/_bridge_subscriptions.py",
    "tui_src/ui/_bridge_tools.py",
    "tui_src/ui/_bridge_ui_services.py",
    # Helper imported by _bridge_provider.py (backend access happens here,
    # collected into a plain payload for the bridge to publish).
    "tui_src/ui/_provider_payload.py",
}

_LOADER_NAMES = {
    "import_module",
    "spec_from_file_location",
    "module_from_spec",
    "_load_backend_module",
}


def _backend_imports(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            if name.startswith(_BACKEND_PREFIXES):
                found.add(name)
    return found


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _dynamic_backend_loads(tree: ast.AST) -> set[str]:
    """Find dynamic import calls whose literal arguments name a backend module."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        if name not in _LOADER_NAMES and not (
            name.startswith("_load_") and name.endswith("_module")
        ):
            continue
        literals = [a.value for a in node.args if isinstance(a, ast.Constant)]
        for value in literals:
            if not isinstance(value, str):
                continue
            if value.startswith(_BACKEND_PREFIXES) or any(
                marker in value for marker in _BACKEND_PATH_MARKERS
            ):
                found.add(value)
    return found


def _tui_files() -> list[Path]:
    tui_root = Path(__file__).parents[2] / "tui"
    return [
        path
        for path in tui_root.rglob("*.py")
        if ".local" not in path.parts
    ]


def test_no_direct_backend_imports_in_tui_presentation_code() -> None:
    observed: set[str] = set()
    for path in _tui_files():
        tui_root = Path(__file__).parents[2] / "tui"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        if _backend_imports(tree):
            observed.add(path.relative_to(tui_root).as_posix())

    assert observed <= _BRIDGE_IMPLEMENTATION_FILES, sorted(
        observed - _BRIDGE_IMPLEMENTATION_FILES
    )


def test_no_dynamic_backend_imports_in_tui_presentation_code() -> None:
    observed: set[str] = set()
    tui_root = Path(__file__).parents[2] / "tui"
    for path in _tui_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        if _dynamic_backend_loads(tree):
            observed.add(path.relative_to(tui_root).as_posix())

    assert observed <= _BRIDGE_IMPLEMENTATION_FILES, sorted(
        observed - _BRIDGE_IMPLEMENTATION_FILES
    )

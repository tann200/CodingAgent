"""AU-4: driver migration + CLI gate — red-first pins.

Acceptance (docs/TASKLIST.md, AU-4): move ``ticket_loop.py`` to the
plugin ``driver.py``; the ``ticket-loop`` subcommand gates on the plugin
being loaded (without it: guidance + exit 1; with it: runs as before);
the public ``read_todo(workdir)`` replaces the private import; no
private cross-boundary imports.

The private-import rule is AU-1's: "a plugin imports the public
``src.tools`` surface, never another subsystem's underscore modules"
(``src/plugins/__init__.py`` — AU-4 pins it for the driver migration),
so ``test_driver_has_no_private_cross_boundary_imports`` AST-walks the
moved driver: no ``src.*`` import path with an underscore segment, and
no underscore name pulled from a public module.

The ``_repo_root`` test catches the move's classic trap: the driver
computes the repo root from ``__file__``, and the plugin package sits
one directory deeper than ``src/cli/``.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core import config_loader
from src.tools.todo_tools import manage_todo

REPO_ROOT = Path(__file__).resolve().parents[2]
DRIVER_PATH = REPO_ROOT / "src" / "plugins" / "ticketing" / "driver.py"
PLUGIN_ENTRY = "src.plugins.ticketing"


def _args(workdir: str, **overrides: Any) -> SimpleNamespace:
    base = dict(
        workdir=workdir,
        goal_file=None,
        approve=None,
        approve_bash=None,
        retries=2,
        max_blocks=1,
        max_tickets=0,
        timeout=5,
        provider=None,
        model=None,
        dry_run=False,
    )
    return SimpleNamespace(**{**base, **overrides})


@pytest.fixture()
def plugin_configured(monkeypatch):
    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return [PLUGIN_ENTRY]
        return default

    monkeypatch.setattr(config_loader, "get", fake_get)


@pytest.fixture()
def no_plugin_config(monkeypatch):
    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return []
        return default

    monkeypatch.setattr(config_loader, "get", fake_get)


# --- the public read surface ------------------------------------------------


def test_the_public_read_surface_is_exported():
    from src.tools import (
        TODO_ARTIFACT_CORRUPT,
        TODO_ARTIFACT_MISSING,
        TODO_ARTIFACT_OK,
        TODO_ARTIFACT_UNREADABLE,
        load_todo_json_strict,
        manage_todo,
        read_todo,
    )

    assert TODO_ARTIFACT_OK == "ok"
    assert TODO_ARTIFACT_MISSING == "missing"
    assert TODO_ARTIFACT_UNREADABLE == "unreadable"
    assert TODO_ARTIFACT_CORRUPT == "corrupt"
    assert callable(read_todo)
    assert callable(manage_todo)
    assert callable(load_todo_json_strict)


def test_read_todo_is_best_effort_and_public(tmp_path):
    from src.tools import read_todo

    # Missing artifact: best-effort [] (the public face of _load_todo_json).
    assert read_todo(str(tmp_path)) == []

    # Plain strings work in both modes, so no plugin fixture is needed.
    res = manage_todo("create", str(tmp_path), steps=["First step"])
    assert res["status"] == "ok"
    steps = read_todo(str(tmp_path))
    assert [s["description"] for s in steps] == ["First step"]


def test_the_plugin_enabled_predicate_tracks_the_config(monkeypatch):
    from src.tools._todo_tickets import ticketing_plugin_enabled

    def fake_get(key, default=None):
        if key == "plugin_tools":
            return []
        return default

    monkeypatch.setattr(config_loader, "get", fake_get)
    assert ticketing_plugin_enabled() is False

    monkeypatch.setattr(
        config_loader, "get", lambda key, default=None: [PLUGIN_ENTRY]
        if key == "plugin_tools"
        else default
    )
    assert ticketing_plugin_enabled() is True


# --- the moved driver -------------------------------------------------------


def test_driver_has_no_private_cross_boundary_imports():
    assert DRIVER_PATH.exists(), "the driver must live in the plugin (AU-4)"
    tree = ast.parse(DRIVER_PATH.read_text(encoding="utf-8"))
    offenders: list = []
    for node in ast.walk(tree):
        modules: list = []
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        for module in modules:
            if module.startswith("src."):
                if any(seg.startswith("_") for seg in module.split(".")):
                    offenders.append(f"line {node.lineno}: {module}")
    # Underscore names pulled from public src modules are private too
    # (e.g. ``from src.tools.todo_tools import _save_todo``).
    if isinstance(tree, ast.Module):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith("src."):
                    for alias in node.names:
                        if alias.name.startswith("_"):
                            offenders.append(
                                f"line {node.lineno}: {node.module}.{alias.name}"
                            )
    assert offenders == [], f"private cross-boundary imports: {offenders}"


def test_driver_repo_root_is_the_repo_root():
    # The move's classic trap: __file__-based parents indexing.  The plugin
    # package sits one directory deeper than src/cli/, so a stale
    # parents[2] would point at src/ instead of the repo root.
    from src.plugins.ticketing.driver import _repo_root

    root = _repo_root()
    assert (Path(root) / "src" / "main.py").exists(), root
    assert Path(root) == REPO_ROOT


# --- the CLI gate -----------------------------------------------------------


def test_ticket_loop_without_plugin_guides_and_exits_1(
    tmp_path, capsys, no_plugin_config
):
    from src.cli.ticket_loop import run_ticket_loop

    rc = run_ticket_loop(_args(str(tmp_path)))
    assert rc == 1
    captured = capsys.readouterr()
    assert "plugin_tools" in captured.err
    assert "src.plugins.ticketing" in captured.err


def test_ticket_loop_with_plugin_runs_the_driver(
    tmp_path, capsys, plugin_configured
):
    # The driver's dry-run path prints "[dry-run]" and spawns nothing;
    # reaching it proves the gate delegated to the driver.  The ledger
    # needs a ticket dict, so create it with the plugin configured.
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "a", "verify": ["python -c print(1)"]}],
    )
    from src.cli.ticket_loop import run_ticket_loop

    rc = run_ticket_loop(_args(str(tmp_path), dry_run=True))
    assert rc == 0
    out = capsys.readouterr().out
    assert "[dry-run]" in out
    assert "plugin_tools" not in out

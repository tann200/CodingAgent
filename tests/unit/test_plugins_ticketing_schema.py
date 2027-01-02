"""AU-2: the ticket schema/repair migration — the plugin owns, the old path shims.

Acceptance (docs/TASKLIST.md, AU-2): all existing tests pass via the shim;
the plugin schema is self-contained; the shim carries a deprecation warning.
``tests/unit/test_todo_tickets.py`` and ``tests/unit/test_ticket_loop_driver.py``
are the "existing tests pass via shim" half of the contract — they keep
importing from ``src.tools._todo_tickets`` and must stay green unchanged.
These tests pin the plugin-side half: the migrated modules exist, are
self-contained at import time, and the old path resolves to them with a
deprecation warning instead of carrying a second copy of the logic.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "src" / "plugins" / "ticketing" / "schema.py"
REPAIR_PATH = REPO_ROOT / "src" / "plugins" / "ticketing" / "repair.py"

# The migration map: old name on ``src.tools._todo_tickets`` -> the plugin
# module and public name that now owns it.
MOVED = {
    "VALID_RESEARCH_MODES": ("schema", "VALID_RESEARCH_MODES"),
    "assign_ticket_ids": ("schema", "assign_ticket_ids"),
    "normalize_ticket_step": ("schema", "normalize_ticket_step"),
    "validate_ticket_schema": ("schema", "validate_ticket_schema"),
    "_parse_lenient_ticket_json": ("repair", "parse_lenient_ticket_json"),
    "_repair_corrupted_ticket": ("repair", "repair_corrupted_ticket"),
}


def _plugin_module(which: str):
    import src.plugins.ticketing.repair as repair
    import src.plugins.ticketing.schema as schema

    return schema if which == "schema" else repair


def test_plugin_schema_and_repair_modules_exist():
    assert SCHEMA_PATH.is_file(), "AU-2: the ticket schema must live in the plugin (schema.py)"
    assert REPAIR_PATH.is_file(), "AU-2: the lenient parse/repair must live in the plugin (repair.py)"


def test_plugin_surface_exports_the_migrated_names():
    for old, (which, new) in MOVED.items():
        mod = _plugin_module(which)
        assert hasattr(mod, new), f"src.plugins.ticketing.{which} must export {new} (was {old})"
    schema = _plugin_module("schema")
    assert schema.VALID_RESEARCH_MODES == ("repo", "web", "offline")
    assert schema.TICKET_LIST_FIELDS == (
        "acceptance_criteria", "verify", "deliverables", "assumptions"
    )


def test_plugin_modules_are_self_contained_at_import_time():
    # The AU-1 boundary rule: plugins never import underscore core modules —
    # anywhere in the file.  On top of that, import-time self-containment:
    # every module-level import must be stdlib or plugin-internal, so
    # importing the schema drags no core state in.  Function-level lazy
    # imports of public core modules (validate's canonicalize path) stay
    # allowed, exactly as before the move.
    for path in (SCHEMA_PATH, REPAIR_PATH):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top_level = {
            id(node)
            for node in tree.body
            if isinstance(node, (ast.Import, ast.ImportFrom))
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert not name.startswith("src.tools._"), (
                    f"{path.name}: plugins never import underscore core modules "
                    f"(found {name!r})"
                )
                if id(node) in top_level:
                    assert name == "" or not name.startswith("src.") or name.startswith(
                        "src.plugins"
                    ), (
                        f"{path.name}: module-level import {name!r} breaks import-time "
                        "self-containment (stdlib or src.plugins.* only)"
                    )


def test_the_old_path_reexports_the_plugin_functions():
    # A shim, not a copy: the old path must resolve to the plugin's objects.
    import src.tools._todo_tickets as legacy

    for old, (which, new) in MOVED.items():
        mod = _plugin_module(which)
        assert getattr(legacy, old) is getattr(mod, new), (
            f"src.tools._todo_tickets.{old} must re-export "
            f"src.plugins.ticketing.{which}.{new} (identity, not a copy)"
        )


def test_the_old_path_warns_deprecation_on_every_moved_name():
    import src.tools._todo_tickets as legacy

    for old in MOVED:
        with pytest.warns(DeprecationWarning, match=old):
            getattr(legacy, old)
    # The ``from ... import`` form the production consumers use warns too.
    with pytest.warns(DeprecationWarning):
        exec("from src.tools._todo_tickets import normalize_ticket_step")  # noqa: S102


def test_plugin_normalize_repair_and_validate_preserve_the_contract():
    schema = _plugin_module("schema")
    repair = _plugin_module("repair")

    # Plain-string step: stripped, done=False.  Empty string is an error.
    step, err = schema.normalize_ticket_step("  do the thing  ", 0)
    assert err is None
    assert step == {"description": "do the thing", "done": False}
    step, err = schema.normalize_ticket_step("   ", 1)
    assert step is None and "steps[1] is empty" in (err or "")

    # Ticket dict: list fields cleaned (empties dropped), mode lowercased.
    step, err = schema.normalize_ticket_step(
        {
            "description": "x",
            "acceptance_criteria": ["a", "   "],
            "verify": ["python -m pytest"],
            "research_mode": "REPO",
        },
        2,
    )
    assert err is None
    assert step["acceptance_criteria"] == ["a"]
    assert step["verify"] == ["python -m pytest"]
    assert step["research_mode"] == "repo"

    # Double-encoded ticket: parsed, not stored as a serialized description.
    encoded = json.dumps({"description": "y", "acceptance_criteria": ["b"]})
    step, err = schema.normalize_ticket_step(encoded, 3)
    assert err is None
    assert step["description"] == "y"
    assert step["acceptance_criteria"] == ["b"]

    # Lenient repair: raw CR/LF mid-key and mid-token (degenerate small-model
    # tool calls); well-formed JSON is never touched by the repair itself.
    parsed = repair.parse_lenient_ticket_json(
        '{"description": "fib\r.py", "acceptance\r_criteria": ["a\r\nb"]}'
    )
    assert parsed == {"description": "fib.py", "acceptance_criteria": ["ab"]}
    assert repair.parse_lenient_ticket_json("not json at all") is None
    assert repair.parse_lenient_ticket_json("[]") is None
    assert repair.repair_corrupted_ticket({"a\x00b": [" x \r\n"]}) == {"ab": ["x"]}

    # Id assignment: stable T-### ids, existing ids preserved.
    steps = [{"description": "a"}, {"description": "b", "ticket_id": "T-009"}]
    schema.assign_ticket_ids(steps)
    assert steps[0]["ticket_id"] == "T-001"
    assert steps[1]["ticket_id"] == "T-009"

    # Unattended validation is fail-closed: plain steps, missing sections,
    # and non-exact verify commands are all violations.
    errors = schema.validate_ticket_schema([{"description": "x"}])
    assert len(errors) == 2
    assert any("acceptance_criteria" in e for e in errors)
    assert any("verify" in e for e in errors)
    errors = schema.validate_ticket_schema(["plain"])
    assert len(errors) == 1 and "ticket dict" in errors[0]
    errors = schema.validate_ticket_schema(
        [{"description": "x", "acceptance_criteria": ["c"], "verify": ["python -m pytest -q && echo done"]}]
    )
    assert len(errors) == 1 and "exact shell command" in errors[0]
    errors = schema.validate_ticket_schema(
        [
            {
                "description": "x",
                "ticket_id": "T-001",
                "acceptance_criteria": ["c"],
                "verify": ["python -m pytest -q"],
            }
        ]
    )
    assert errors == []

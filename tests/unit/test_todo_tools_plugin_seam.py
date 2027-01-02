"""AU-3: the optional plugin seam in ``manage_todo``'s ticket vocabulary.

Acceptance (docs/TASKLIST.md, AU-3): ``todo_tools.py`` tries the plugin
schema import; without the plugin, plain strings work and ticket dicts
error; with the plugin, the full schema; no circular imports; unit tests
both modes.

"Without the plugin" is the config-level ``plugin_tools`` concept: the
ticketing plugin ships in-tree, so the import alone never fails.  The
registry loads plugins through the same ``plugin_tools`` key
(``build_registry``), and the seam checks it the way the AU-1 skeleton
test's ``plugin_configured`` fixture feeds it — one config decides both.

The seam names live on ``src.tools._todo_tickets`` (the ticket-schema
helper module) because ``todo_tools.py`` sits at its 815-LOC ratchet cap
(``tests/unit/test_module_sizes.py``): the seam logic belongs with the
schema helpers, and ``todo_tools`` swaps import names line-for-line.
"""

from __future__ import annotations

import json

import pytest

from src.core import config_loader
from src.tools._todo_tickets import (
    assign_todo_ids,
    normalize_todo_step,
    ticket_schema_module,
)
from src.tools.todo_tools import manage_todo

PLUGIN_ENTRY = "src.plugins.ticketing"


@pytest.fixture()
def plugin_configured(monkeypatch):
    """Feed ``plugin_tools`` through the config path the seam reads."""

    def fake_get(key, default=None):
        if key == "plugin_tools":
            return [PLUGIN_ENTRY]
        return default

    monkeypatch.setattr(config_loader, "get", fake_get)


@pytest.fixture()
def no_plugin_config(monkeypatch):
    """Plain-string-only mode: no ``plugin_tools`` entry."""

    def fake_get(key, default=None):
        if key == "plugin_tools":
            return []
        return default

    monkeypatch.setattr(config_loader, "get", fake_get)


# --- the seam itself -----------------------------------------------------


def test_seam_returns_the_plugin_schema_when_configured(plugin_configured):
    from src.plugins.ticketing import schema

    assert ticket_schema_module() is schema


def test_seam_returns_none_without_plugin_config(no_plugin_config):
    assert ticket_schema_module() is None


def test_seam_accepts_a_module_entry_in_plugin_tools(monkeypatch):
    # The registry accepts module objects in ``plugin_tools`` too
    # (``hasattr(_plugin, "__name__")`` in build_registry); the seam
    # resolves those by module name.
    import importlib

    module = importlib.import_module(PLUGIN_ENTRY)

    def fake_get(key, default=None):
        if key == "plugin_tools":
            return [module]
        return default

    monkeypatch.setattr(config_loader, "get", fake_get)
    from src.plugins.ticketing import schema

    assert ticket_schema_module() is schema


def test_seam_fails_closed_when_the_config_read_raises(monkeypatch):
    # Fail closed: an unreadable config means plain-string-only mode,
    # never an exception inside manage_todo.
    def raising_get(key, default=None):
        raise RuntimeError("config unavailable")

    monkeypatch.setattr(config_loader, "get", raising_get)
    assert ticket_schema_module() is None


# --- normalization in both modes ------------------------------------------


def test_plain_mode_normalizes_strings_and_errors_on_dicts(no_plugin_config):
    step, err = normalize_todo_step("Do the thing", 0)
    assert err is None
    assert step == {"description": "Do the thing", "done": False}

    step, err = normalize_todo_step({"description": "x", "verify": ["ls"]}, 1)
    assert step is None
    assert "ticket dict" in err
    assert "plugin_tools" in err

    step, err = normalize_todo_step("   ", 2)
    assert step is None
    assert "steps[2]" in err

    step, err = normalize_todo_step(42, 3)
    assert step is None
    assert "steps[3]" in err


def test_plugin_mode_keeps_the_full_schema(plugin_configured):
    step, err = normalize_todo_step(
        {"description": "Add refresh flow", "acceptance_criteria": ["refresh at T-60s"]},
        0,
    )
    assert err is None
    assert step is not None
    assert step["acceptance_criteria"] == ["refresh at T-60s"]

    # The plugin's lenient double-encoded parse stays a plugin-mode
    # behaviour; plain mode keeps a JSON-looking string verbatim.
    step, err = normalize_todo_step(
        json.dumps({"description": "Encoded ticket"}), 1
    )
    assert err is None
    assert step == {"description": "Encoded ticket", "done": False}


def test_plain_mode_keeps_json_looking_strings_verbatim(no_plugin_config):
    step, err = normalize_todo_step('{"description": "not a ticket here"}', 0)
    assert err is None
    assert step == {"description": '{"description": "not a ticket here"}', "done": False}


def test_assign_todo_ids_mirrors_the_plugin_in_both_modes(plugin_configured):
    steps: list = [{"description": "a", "done": False}, {"description": "b", "done": False}]
    assign_todo_ids(steps)
    assert [s["ticket_id"] for s in steps] == ["T-001", "T-002"]
    # Stable: re-assigning preserves existing ids.
    assign_todo_ids(steps)
    assert [s["ticket_id"] for s in steps] == ["T-001", "T-002"]

    steps.clear()
    steps.append({"description": "solo", "ticket_id": "T-042"})
    assign_todo_ids(steps)
    assert steps[0]["ticket_id"] == "T-042"


def test_assign_todo_ids_works_in_plain_mode_too(no_plugin_config):
    steps: list = [{"description": "a", "done": False}]
    assign_todo_ids(steps)
    assert steps[0]["ticket_id"] == "T-001"


# --- manage_todo end to end ------------------------------------------------


def test_manage_todo_create_without_plugin_accepts_plain_strings(
    no_plugin_config, tmp_path
):
    res = manage_todo("create", str(tmp_path), steps=["First step", "Second step"])
    assert res["status"] == "ok"
    assert res["step_count"] == 2
    saved = res["steps"]
    assert saved[0] == {
        "description": "First step",
        "done": False,
        "ticket_id": "T-001",
        "depends_on": [],
    }
    assert saved[1]["ticket_id"] == "T-002"


def test_manage_todo_create_without_plugin_rejects_ticket_dicts(
    no_plugin_config, tmp_path
):
    res = manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "Ticket work", "verify": ["python -m pytest -q"]}],
    )
    assert res["status"] == "error"
    assert "ticket dict" in res["error"]
    assert "plugin_tools" in res["error"]


def test_manage_todo_create_with_plugin_keeps_the_full_schema(
    plugin_configured, tmp_path
):
    res = manage_todo(
        "create",
        str(tmp_path),
        steps=[
            {
                "description": "Step A",
                "acceptance_criteria": ["A done"],
                "verify": ["python -m pytest -q"],
            }
        ],
    )
    assert res["status"] == "ok"
    saved = res["steps"][0]
    assert saved["ticket_id"] == "T-001"
    assert saved["acceptance_criteria"] == ["A done"]
    assert saved["verify"] == ["python -m pytest -q"]

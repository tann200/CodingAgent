"""AU-1: the ticketing plugin skeleton — config load, plugin origin, permissions, manifest.

Acceptance (docs/TASKLIST.md, AU-1): the ``plugin_tools`` config loads the
plugin; tools appear with ``origin="plugin"``; without config, the ticketing
surface is rejected with a clear error; unit test.  The ``manage_todo`` seam
gate (ticket dicts vs plain strings) is AU-3's slice — these tests pin the
plugin-side contract the chain builds on.
"""

from __future__ import annotations

import json

import pytest

from src.core import config_loader
from src.tools import build_registry
from src.tools._tool import PermissionKind

PLUGIN_ENTRY = "src.plugins.ticketing"


@pytest.fixture()
def plugin_configured(monkeypatch):
    """Feed ``plugin_tools`` through the config path build_registry reads."""

    def fake_get(key, default=None):
        if key == "plugin_tools":
            return [PLUGIN_ENTRY]
        return default

    monkeypatch.setattr(config_loader, "get", fake_get)


def _ledger(tmp_path, steps) -> str:
    """A workspace whose todo ledger holds *steps*; returns the workdir."""
    ctx = tmp_path / ".codingAgent"
    ctx.mkdir(parents=True, exist_ok=True)
    (ctx / "todo.json").write_text(json.dumps(steps), encoding="utf-8")
    return str(tmp_path)


def test_plugin_tools_config_loads_the_ticketing_plugin(plugin_configured):
    reg = build_registry()
    entry = reg.get("ticket_status")
    assert entry is not None, "the plugin_tools config must load the ticketing plugin"
    assert entry.get("origin") == "plugin"


def test_ticketing_tools_register_permissions_at_load(plugin_configured):
    reg = build_registry()
    # Permission registration at load: the tool declares READ_FILE at
    # definition time; the registry records it at discovery.
    assert reg.get_permission_kind("ticket_status") is PermissionKind.READ_FILE


def test_without_config_the_ticketing_surface_is_rejected_clearly():
    reg = build_registry()  # no plugin_tools config
    assert reg.get("ticket_status") is None
    with pytest.raises(KeyError, match="ticket_status"):
        reg.call("ticket_status")


def test_config_manifest_matches_the_loader_contract(plugin_configured):
    from src.plugins.ticketing import PLUGIN_MANIFEST

    assert PLUGIN_MANIFEST["name"] == "ticketing"
    assert PLUGIN_MANIFEST["config_key"] == "plugin_tools"
    assert PLUGIN_MANIFEST["entry"] == PLUGIN_ENTRY
    assert PLUGIN_MANIFEST["version"] >= 1
    reg = build_registry()
    permissions = PLUGIN_MANIFEST["permissions"]
    assert permissions, "the manifest must declare the plugin's tool permissions"
    for name, kind in permissions.items():
        entry = reg.get(name)
        assert entry is not None
        assert reg.get_permission_kind(name).value == kind
        assert entry.get("origin") == "plugin"


def test_ticket_status_reads_the_ledger_read_only(plugin_configured, tmp_path):
    wd = _ledger(
        tmp_path,
        [
            {"id": "T1", "description": "first ticket", "done": False},
            {"id": "T2", "description": "second ticket", "done": True},
        ],
    )
    # ``workdir`` is an internal parameter: the pipeline injects and
    # confines it from the orchestrator's working directory, so the
    # caller does not pass it (validation rejects it as undeclared).
    reg = build_registry(working_dir=wd)
    result = reg.call("ticket_status")
    assert result["status"] == "ok"
    assert result["total"] == 2
    assert result["open"] == 1
    assert result["done"] == 1
    # Read-only contract: the ledger is unchanged on disk.
    ledger = json.loads(
        (tmp_path / ".codingAgent" / "todo.json").read_text(encoding="utf-8")
    )
    assert ledger[0]["done"] is False
    assert ledger[1]["done"] is True

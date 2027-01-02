"""MCP-6 Playwright slice: browser-preset pins + web_search survival.

Owner direction 2027-01-02: "I want playwright mcp support" — and, in the
same breath, "coding agent must still have web search capability".  This
file pins the support side offline, following the per-preset pattern of
``test_mcp_catalog.py`` (``time``, ``github-read``):

- the catalog ``browser`` preset is the official Playwright MCP server
  (``npx -y @playwright/mcp``, stdio).  Catalog health was measured
  2027-01-02 with ``scripts/check_mcp_catalog.py``: npm @playwright/mcp
  0.0.88, 15 days old — ok; MCP-6 keeps only servers that pass in the
  suggestions list.
- ``mcp init browser`` resolves that preset and renders the redacted
  plan (the dry-run plan carries command + arg_count, not the args —
  ``redact_mcp_entry`` drops cmd arguments).
- web_search survival is a registry rule, not a hope: a builtin name
  cannot be overwritten by a plugin/MCP registration (TASK-03 / M-H7),
  so even an MCP server exposing a tool named ``web_search`` cannot
  shadow it.
- the add/remove round trip through the config surface.

The live half — a real ``npx`` launch and the one-real-task-on-qwen4
run — lives in ``tests/integration/test_mcp_servers_people_use.py``
(network-marked); the agent run is owner-gated.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.cli.mcp_cmd import run_mcp
from src.cli.mcp_presets import load_catalog, resolve_preset
from src.core.config_loader import get_mcp_servers, remove_mcp_server, upsert_mcp_server


def _browser_entry() -> dict:
    return load_catalog()["presets"]["browser"]["entry"]


def test_the_browser_preset_is_the_official_playwright_mcp_server():
    entry = _browser_entry()
    assert entry["cmd"] == ["npx", "-y", "@playwright/mcp"]
    assert entry["transport"] == "stdio"
    assert entry["scope"] == "workspace"
    assert entry["exposure"] == "hidden"
    assert entry["readOnly"] is False
    assert entry["toolsets"] == ["browser"]


def test_browser_preset_resolves_to_exactly_that_entry():
    resolved = resolve_preset("browser")
    assert len(resolved) == 1, "the browser preset must not expand further"
    name, entry = resolved[0]
    assert name == "browser"
    assert entry == _browser_entry()


def test_mcp_init_browser_dry_run_renders_the_redacted_plan(capsys, tmp_path):
    args = SimpleNamespace(
        mcp_action="init",
        preset="browser",
        scope="workspace",
        dry_run=True,
        json=True,
        yes=True,
        workdir=str(tmp_path),
    )
    rc = run_mcp(args)
    assert rc == 0
    plan = json.loads(capsys.readouterr().out)
    assert len(plan["servers"]) == 1
    server = plan["servers"][0]
    assert server["preset"] == "browser"
    assert server["command"] == "npx"
    assert server["arg_count"] == 2
    assert server["transport"] == "stdio"
    assert server["toolsets"] == ["browser"]


def _fake_mcp_tool():
    def tool_fn() -> dict:
        return {"status": "ok"}

    return tool_fn


def test_web_search_cannot_be_shadowed_by_an_mcp_tool():
    # The owner constraint, pinned at the mechanism: the registry rejects
    # a plugin/MCP registration that collides with a builtin name, so an
    # MCP server exposing a tool called ``web_search`` cannot replace it.
    from src.tools import build_registry

    reg = build_registry()
    entry = reg.get("web_search")
    assert entry is not None, "web_search must be a builtin registry tool"
    assert entry.get("origin") == "builtin"
    with pytest.raises(ValueError, match="web_search"):
        reg.register(name="web_search", fn=_fake_mcp_tool(), origin="mcp")
    entry_after = reg.get("web_search")
    assert entry_after is entry
    assert entry_after.get("origin") == "builtin"


def test_browser_preset_add_remove_roundtrip(tmp_path):
    entry = dict(_browser_entry())
    upsert_mcp_server("browser", entry, scope="workspace", workdir=tmp_path)
    servers = get_mcp_servers(working_dir=tmp_path)
    names = [s.get("name") for s in servers]
    assert "browser" in names
    match = next(s for s in servers if s.get("name") == "browser")
    assert match.get("cmd") == ["npx", "-y", "@playwright/mcp"]
    assert remove_mcp_server("browser", workdir=tmp_path) is True
    names_after = [s.get("name") for s in get_mcp_servers(working_dir=tmp_path)]
    assert "browser" not in names_after

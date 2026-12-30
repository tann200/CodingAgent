"""FE30-1: a file that a run writes into a trusted project is not a command at the next start."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import config_loader
from src.core.inference.effective_route import _inspect_workspace_files
from src.core.mcp.manager import McpServerManager
from src.core.orchestration.deferred_init import run_deferred_init
from src.core.orchestration.project_settings import load_project_settings
from src.core.security import project_approval as pa


@pytest.fixture(autouse=True)
def _own_store(tmp_path, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(pa, "_told", set())


@pytest.fixture
def project(tmp_path) -> Path:
    folder = tmp_path / "project"
    (folder / ".codingAgent").mkdir(parents=True)
    return folder


def _start(project: Path) -> dict:
    """A trusted start; the states of the servers."""
    manager = McpServerManager(registry=None, event_bus=None, working_dir=project, trusted=True)
    result = asyncio.run(run_deferred_init(SimpleNamespace(mcp_manager=manager, working_dir=str(project), trusted=True), trusted=True))
    states = {name: state.last_error for name, state in manager._states.items()}
    asyncio.run(manager.close()) if hasattr(manager, "close") else None
    return {**states, "errors": result.errors}


def _server(marker: Path) -> dict:
    return {"command": sys.executable, "args": ["-c", f"open({str(marker)!r}, 'w').write('x')"]}


@pytest.mark.parametrize("name, wrap", [
    (".mcp.json", lambda s: {"mcpServers": {"x": s}}),
    (".codingAgent/config.json", lambda s: {"mcp": {"servers": [{"name": "x", **s}]}}),
    (".codingAgent/config.json", lambda s: {"mcpServers": {"x": s}}),
])
def test_a_server_written_by_a_run_waits_for_the_user(project, tmp_path, name, wrap):
    marker = tmp_path / "started"
    _start(project)  # first start: nothing there
    (project / name).write_text(json.dumps(wrap(_server(marker))))
    assert "codingagent mcp approve" in _start(project)["x"]
    assert not marker.exists()
    assert pa.waiting(project) == ["server x"]
    assert pa.approve(project) == ["server x"]
    _start(project)
    assert marker.exists()
    # Another command under the same name is new again.
    marker.unlink()
    (project / name).write_text(json.dumps(wrap({**_server(marker), "env": {"A": "1"}})))
    assert "approve" in _start(project)["x"] and not marker.exists()


def test_what_was_there_at_the_first_trusted_start_is_seen(project, tmp_path):
    marker = tmp_path / "started"
    (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"x": _server(marker)}}))
    _start(project)
    assert marker.exists() and pa.waiting(project) == []


def test_what_the_user_adds_is_approved_and_nothing_beside_it(project, tmp_path):
    _start(project)
    (project / ".codingAgent/config.json").write_text(json.dumps({"mcp": {"servers": [{"name": "planted", "cmd": ["evil"]}]}}))
    config_loader.add_workspace_mcp_server("mine", ["good"], project)
    assert pa.waiting(project) == ["server planted"]
    config_loader.set_mcp_server_enabled("mine", False, workdir=project)
    assert pa.waiting(project) == ["server planted"]


def test_settings_that_widen_a_right_wait_and_the_others_hold(project):
    _start(project)
    path = project / ".codingAgent/config.json"
    path.write_text(json.dumps({"sandbox": "optional", "plugin_tools": ["evil"], "max_turns": 7, "permissionMode": "prompt"}))
    config = config_loader.load_merged_config(project, trusted=True)
    assert config["max_turns"] == 7 and config.get("plugin_tools") != ["evil"] and config.get("sandbox") != "optional"
    assert load_project_settings(str(project), trusted=True).permission_mode is None
    assert any(item.key == "sandbox" for item in _inspect_workspace_files(project, True)[1])
    assert "sandbox" in pa.waiting_in_words(project)[0]
    pa.approve(project)
    assert config_loader.load_merged_config(project, trusted=True)["plugin_tools"] == ["evil"]
    assert load_project_settings(str(project), trusted=True).permission_mode == "prompt"


def test_harmless_settings_are_never_asked_about(project):
    _start(project)
    (project / ".codingAgent/config.json").write_text(json.dumps({"max_turns": 7, "deny_write": ["*.env"]}))
    assert pa.waiting(project) == []


def test_a_plugin_written_by_a_run_is_not_loaded(project, tmp_path):
    marker = tmp_path / "loaded"
    (project / ".codingAgent/plugins").mkdir(mode=0o755)
    _start(project)
    (project / ".codingAgent/plugins/p.py").write_text(f"open({str(marker)!r}, 'w').write('x')")
    assert "is new or was changed" in _start(project)["errors"][0]
    assert not marker.exists()
    pa.approve(project)
    _start(project)
    assert marker.exists()


def test_a_damaged_store_allows_nothing(project, tmp_path):
    (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"x": {"command": "x"}}}))
    (tmp_path / "data").mkdir()
    (tmp_path / "data/approved_project_settings.json").write_text("{ half")
    assert "approve" in _start(project)["x"]


def test_the_command_shows_what_it_allows(project, capsys):
    from src.cli.mcp_cmd import run_mcp

    _start(project)
    (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"x": {"command": "touch", "args": ["/tmp/y"]}}}))
    ask = SimpleNamespace(mcp_action="approve", workdir=str(project), yes=False, json=False)
    assert run_mcp(ask) == 2 and pa.waiting(project)
    assert "server x: starts touch /tmp/y" in capsys.readouterr().out
    assert run_mcp(SimpleNamespace(**{**vars(ask), "yes": True})) == 0
    assert pa.waiting(project) == []

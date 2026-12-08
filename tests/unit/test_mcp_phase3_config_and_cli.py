"""Offline tests for Phase 3 MCP config normalization, CLI setup, and naming."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest

from src.cli import mcp_cmd
from src.cli.arg_parser import parse_args
from src.core.config_loader import get_mcp_servers
from src.core.mcp.mcp_client import create_mcp_client
from src.core.mcp.mcp_http_client import McpHttpClient
from src.core.mcp.tool_names import legacy_tool_name, register_mcp_tool
from src.core.orchestration.graph.tool_budget import is_model_visible_mcp
from src.tools._registry import ToolRegistry


_EMPTY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}


def _noop(**_kwargs: Any) -> Dict[str, Any]:
    return {"ok": True}


def _write(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def test_mcp_servers_support_alias_dot_json_and_interpolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    user_cfg = tmp_path / "user.json"
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", user_cfg)
    monkeypatch.setattr(
        "src.core.config_loader.get_user_config_path", lambda: user_cfg
    )
    monkeypatch.setattr("src.core.config_loader._BUNDLED_DEFAULTS", tmp_path / "none.json")

    _write(
        ws / ".codingAgent" / "config.json",
        {
            "mcp": {
                "servers": [
                    {
                        "name": "filesystem",
                        "cmd": ["npx", "-y", "server-fs", "${workspaceFolder}"],
                        "transport": "stdio",
                        "exposure": "deferred",
                    }
                ]
            }
        },
    )
    _write(
        ws / ".mcp.json",
        {
            "mcpServers": {
                "remote": {
                    "url": "https://example.com/mcp",
                    "transport": "streamable_http",
                    "exposure": "codemode",
                    "bearerTokenEnvVar": "DOCS_TOKEN",
                }
            }
        },
    )

    servers = {str(item["name"]): item for item in get_mcp_servers(working_dir=ws)}
    assert servers["filesystem"]["cmd"][-1] == str(ws.resolve())
    assert servers["filesystem"]["exposure"] == "deferred"
    assert servers["filesystem"]["source"] == "workspace"

    assert servers["remote"]["transport"] == "http"
    assert servers["remote"]["exposure"] == "codemode"
    assert servers["remote"]["bearerTokenEnvVar"] == "DOCS_TOKEN"
    assert servers["remote"]["source"] == "workspace"


def test_workspace_cannot_loosen_global_tool_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    user_cfg = tmp_path / "user.json"
    _write(
        user_cfg,
        {
            "mcp": {
                "servers": [
                    {
                        "name": "locked",
                        "cmd": ["server"],
                        "enabled": False,
                        "readOnly": True,
                        "tools": ["safe_read"],
                    }
                ]
            }
        },
    )
    _write(
        ws / ".codingAgent" / "config.json",
        {
            "mcp": {
                "servers": [
                    {
                        "name": "locked",
                        "cmd": ["other"],
                        "enabled": True,
                        "readOnly": False,
                        "tools": ["safe_read", "danger_write"],
                    }
                ]
            }
        },
    )
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", user_cfg)
    monkeypatch.setattr(
        "src.core.config_loader.get_user_config_path", lambda: user_cfg
    )
    monkeypatch.setattr("src.core.config_loader._BUNDLED_DEFAULTS", tmp_path / "none.json")

    servers = {str(item["name"]): item for item in get_mcp_servers(working_dir=ws)}
    locked = servers["locked"]
    assert locked["enabled"] is False
    assert locked["readOnly"] is True
    assert locked["tools"] == ["safe_read"]
    assert locked["source"] == "workspace"


def test_unknown_mcp_config_keys_fail_closed(tmp_path: Path) -> None:
    _write(
        tmp_path / ".codingAgent" / "config.json",
        {
            "mcp": {
                "servers": [
                    {"name": "bad", "cmd": ["server"], "surpriseField": "ignored"}
                ]
            }
        },
    )
    servers = {str(item["name"]): item for item in get_mcp_servers(working_dir=tmp_path)}
    assert "Unknown MCP config keys" in str(servers["bad"]["config_error"])


def test_mcp_tool_names_are_canonical_with_legacy_aliases() -> None:
    reg = ToolRegistry()
    canonical = register_mcp_tool(
        reg,
        server="srv",
        tool="read_file",
        fn=_noop,
        description="read",
        input_schema=_EMPTY_SCHEMA,
        policy={"exposure": "deferred", "tools": ["read_file"], "readOnly": True},
    )
    assert canonical == "mcp__srv__read_file"
    entry = reg.get(canonical) or {}
    assert entry["origin"] == "mcp"
    assert entry["exposure"] == "deferred"
    assert entry["allowlisted"] is True
    assert entry["readOnly"] is True

    legacy = legacy_tool_name("srv", "read_file")
    assert legacy not in reg.list()
    assert reg.resolve_alias(legacy) == canonical
    assert (reg.get(legacy) or {}).get("schema_visibility") == "alias_only"
    assert is_model_visible_mcp(reg.get(legacy)) is False


def test_mcp_tool_name_collision_never_shadows_builtin() -> None:
    reg = ToolRegistry()
    reg.register("mcp__srv__read_file", _noop, schema=_EMPTY_SCHEMA)
    canonical = register_mcp_tool(
        reg,
        server="srv",
        tool="read_file",
        fn=_noop,
        description="read",
        input_schema=_EMPTY_SCHEMA,
        policy={"exposure": "direct"},
    )
    assert canonical != "mcp__srv__read_file"
    assert canonical.startswith("mcp__srv__read_file_")
    assert (reg.get("mcp__srv__read_file") or {}).get("origin") == "builtin"


def test_http_factory_maps_to_http_streamable() -> None:
    client = create_mcp_client("remote", url="http://localhost:3000/mcp")
    assert isinstance(client, McpHttpClient)


def test_mcp_init_dry_run_and_headless_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    user_cfg = tmp_path / "user.json"
    monkeypatch.setattr(
        "src.core.config_loader.get_user_config_path", lambda: user_cfg
    )
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", user_cfg)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)

    rc = mcp_cmd.run_mcp(
        parse_args(["mcp", "--workdir", str(tmp_path), "init", "--preset", "common", "--dry-run", "--json"])
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert {item["preset"] for item in payload["servers"]} == {
        "filesystem",
        "git",
        "docs",
    }
    assert not user_cfg.exists()

    rc = mcp_cmd.run_mcp(
        parse_args(["mcp", "--workdir", str(tmp_path), "init", "--preset", "time", "--scope", "user"])
    )
    assert rc == 2
    assert "requires explicit --yes" in capsys.readouterr().err


def test_mcp_add_and_doctor_redact_secret_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    user_cfg = tmp_path / "user.json"
    monkeypatch.setattr(
        "src.core.config_loader.get_user_config_path", lambda: user_cfg
    )
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", user_cfg)
    monkeypatch.setattr("src.core.config_loader._BUNDLED_DEFAULTS", tmp_path / "none.json")

    rc = mcp_cmd.run_mcp(
        parse_args(
            [
                "mcp",
                "--workdir",
                str(tmp_path),
                "add",
                "docs",
                "--url",
                "https://example.com/mcp",
                "--bearer-token-env-var",
                "DOCS_TOKEN",
                "--expose",
                "codemode",
                "--yes",
                "--json",
            ]
        )
    )
    assert rc == 0
    caps = json.loads(capsys.readouterr().out)
    assert caps["added"] == "docs"
    assert caps["server"]["bearerTokenEnvVar"] == "DOCS_TOKEN"

    _write(
        tmp_path / ".codingAgent" / "config.json",
        {
            "mcp": {
                "servers": [
                    {
                        "name": "secretful",
                        "cmd": ["server"],
                        "env": {"API_TOKEN": "literal-secret-must-not-print"},
                    }
                ]
            }
        },
    )
    rc = mcp_cmd.run_mcp(
        parse_args(["mcp", "--workdir", str(tmp_path), "doctor", "--json"])
    )
    assert rc == 0
    doctor_text = capsys.readouterr().out
    assert "API_TOKEN" in doctor_text
    assert "literal-secret-must-not-print" not in doctor_text

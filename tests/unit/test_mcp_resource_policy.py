"""Offline regression tests for the MCP resource read policy (H-5)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration.mcp_stdio_server import JsonRpcRequest, MCPStdioServer
from src.core.orchestration.mcp_workspace_resources import list_resources, read_resource


@pytest.fixture
def workspace(tmp_path):
    base = tmp_path / "workspace"
    base.mkdir()
    (base / "public.txt").write_text(
        "hello\napi_key = sk-abcdefghijklmnopqrstuvwxyz\n", encoding="utf-8"
    )
    (base / ".env").write_text("OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz\n", encoding="utf-8")
    (base / "token.json").write_text('{"token": "sk-abcdefghijklmnopqrstuvwxyz"}', encoding="utf-8")
    return base


def test_list_excludes_secret_paths(workspace):
    names = {item["name"] for item in list_resources(workspace)}
    assert "public.txt" in names
    assert ".env" not in names
    assert "token.json" not in names


def test_read_redacts_secret_content(workspace):
    text = read_resource(workspace, Path("public.txt"))
    assert "hello" in text
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in text
    assert "[REDACTED]" in text


@pytest.mark.parametrize("relative", [".env", "token.json", "../outside.txt"])
def test_read_refuses_secret_and_traversal(workspace, relative):
    with pytest.raises(ValueError):
        read_resource(workspace, Path(relative))


def test_read_refuses_symlink(workspace, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("public", encoding="utf-8")
    link = workspace / "link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError):
        read_resource(workspace, Path("link.txt"))


def test_stdio_server_exposes_policy_at_the_protocol_boundary(workspace):
    server = MCPStdioServer(SimpleNamespace(working_dir=str(workspace)))

    listed = json.loads(
        server._handle_resources_list(JsonRpcRequest(id=1, method="resources/list"))
    )
    names = {item["name"] for item in listed["result"]["resources"]}
    assert "public.txt" in names
    assert ".env" not in names

    allowed = json.loads(
        server._handle_resources_read(
            JsonRpcRequest(
                id=2, method="resources/read", params={"uri": "file://public.txt"}
            )
        )
    )
    assert "hello" in allowed["result"]["contents"][0]["text"]

    denied = json.loads(
        server._handle_resources_read(
            JsonRpcRequest(id=3, method="resources/read", params={"uri": "file://.env"})
        )
    )
    assert denied["error"]["code"] == -32602

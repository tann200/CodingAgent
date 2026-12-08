"""Regression tests for Phase A Step 1: MCP DNS-rebinding IP pinning (M-H1),
McpServerManager policy preservation, MCP transport parity, and fail-closed
nested instruction redaction.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest

from src.core.context.instruction_files import discover_nested_instruction_files
from src.core.mcp._pinned_transport import (
    _PinnedAsyncNetworkBackend,
    build_pinned_aiohttp_connector,
    build_pinned_httpx_transport,
    flatten_mcp_content,
)
from src.core.mcp.manager import McpServerManager
from src.core.mcp.mcp_client import create_mcp_client
from src.core.mcp.mcp_sse_client import McpSseClient
from src.core.mcp.mcp_ws_client import McpWsClient
from src.tools.web_tools import resolve_and_validate_mcp_url


# ---------------------------------------------------------------------------
# A1: Remote MCP DNS-rebinding IP pinning (M-H1)
# ---------------------------------------------------------------------------


def test_resolve_and_validate_mcp_url_returns_validated_public_ips():
    fake_info = [(2, 1, 6, "", ("93.184.216.34", 0))]
    with patch("src.tools.web_tools.socket.getaddrinfo", return_value=fake_info):
        host, ips = resolve_and_validate_mcp_url("https://mcp.example.com/rpc")
    assert host == "mcp.example.com"
    assert ips == ["93.184.216.34"]


def test_resolve_and_validate_mcp_url_blocks_internal_resolution():
    fake_info = [(2, 1, 6, "", ("169.254.169.254", 0))]
    with patch("src.tools.web_tools.socket.getaddrinfo", return_value=fake_info):
        with pytest.raises(PermissionError):
            resolve_and_validate_mcp_url("https://rebind.example.com/rpc")


@pytest.mark.asyncio
async def test_pinned_httpx_backend_connects_to_pinned_ip_not_rebound_dns():
    inner = MagicMock()
    calls: List[tuple[str, int]] = []

    async def _fake_connect_tcp(host: str, port: int, **kwargs: Any):
        calls.append((host, port))
        return "fake-stream"

    inner.connect_tcp = _fake_connect_tcp
    backend = _PinnedAsyncNetworkBackend(inner, "mcp.example.com", ["93.184.216.34"])

    # Even if DNS were later poisoned to 127.0.0.1, connect_tcp dials the pinned IP directly.
    stream = await backend.connect_tcp("mcp.example.com", 443)
    assert stream == "fake-stream"
    assert calls == [("93.184.216.34", 443)]

    with pytest.raises(PermissionError):
        await backend.connect_tcp("evil-redirect.example.com", 443)

    with pytest.raises(PermissionError):
        await backend.connect_unix_socket("/var/run/docker.sock")


@pytest.mark.asyncio
async def test_pinned_aiohttp_connector_pins_resolution_and_blocks_foreign_host():
    aiohttp = pytest.importorskip("aiohttp")
    connector = build_pinned_aiohttp_connector(aiohttp, "mcp.example.com", ["93.184.216.34"])
    assert connector is not None
    try:
        resolved = await connector._resolver.resolve("mcp.example.com", 443)
        assert len(resolved) == 1
        assert resolved[0]["host"] == "93.184.216.34"
        assert resolved[0]["port"] == 443

        with pytest.raises(PermissionError):
            await connector._resolver.resolve("169.254.169.254", 80)
    finally:
        await connector.close()


def test_build_pinned_httpx_transport_installs_backend():
    transport = build_pinned_httpx_transport("mcp.example.com", ["93.184.216.34"])
    assert isinstance(transport._pool._network_backend, _PinnedAsyncNetworkBackend)


# ---------------------------------------------------------------------------
# A3: McpServerManager preserves tool policy on refresh_tools & re_register_tools
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_manager_preserves_policy_on_refresh_and_reregister():
    seen_policies: List[Any] = []

    class _FakeClient:
        def __init__(self, name: str, url: str, headers: Any = None):
            self.name = name
            self.url = url
            self.headers = headers

        async def connect(self) -> None:
            return None

        async def disconnect(self) -> None:
            return None

        async def register_tools(self, registry: Any, policy: Any = None) -> int:
            seen_policies.append(policy)
            return 2

    reg1 = MagicMock()
    reg2 = MagicMock()
    bus = MagicMock()
    mgr = McpServerManager(registry=reg1, event_bus=bus)

    server_cfg = {
        "name": "docs",
        "transport": "http",
        "url": "http://localhost:3000/mcp",
        "exposure": "allowlisted",
        "tools": ["search_docs"],
        "toolsets": ["frontier-flat"],
        "readOnly": True,
    }
    with patch("src.core.mcp.manager.McpHttpClient", _FakeClient):
        await mgr.start_from_servers([server_cfg])
        await mgr.refresh_tools("docs")
        await mgr.re_register_tools(reg2)

    expected = {
        "exposure": "allowlisted",
        "tools": ["search_docs"],
        "toolsets": ["frontier-flat"],
        "readOnly": True,
    }
    assert seen_policies == [expected, expected, expected]


# ---------------------------------------------------------------------------
# A4: Nested instruction discovery fail-closed redaction & secret path guard
# ---------------------------------------------------------------------------


def test_nested_instruction_discovery_fails_closed_on_redaction_error(tmp_path: Path):
    sub = tmp_path / "pkg"
    sub.mkdir()
    inst = sub / "AGENTS.md"
    inst.write_text("Follow internal rules.", encoding="utf-8")
    touched = sub / "module.py"
    touched.write_text("x = 1\n", encoding="utf-8")

    with patch(
        "src.core.security.redaction.redact_secrets",
        side_effect=RuntimeError("redactor crashed"),
    ):
        files, rendered = discover_nested_instruction_files(touched, tmp_path)

    assert files == []
    assert rendered == ""


def test_nested_instruction_discovery_skips_secret_paths(tmp_path: Path):
    sub = tmp_path / "pkg"
    sub.mkdir()
    inst = sub / "AGENTS.md"
    inst.write_text("Rule text", encoding="utf-8")
    touched = sub / "mod.py"
    touched.write_text("x = 1\n", encoding="utf-8")

    with patch("src.core.security.redaction.is_secret_path", return_value=True):
        files, rendered = discover_nested_instruction_files(touched, tmp_path)

    assert files == []
    assert rendered == ""


# ---------------------------------------------------------------------------
# A11: MCP transport parity (SSE disconnect, WS notification/size, flattening, factory)
# ---------------------------------------------------------------------------


def test_flatten_mcp_content():
    assert flatten_mcp_content([{"type": "text", "text": "hello"}, {"data": "world"}]) == "hello\nworld"
    assert flatten_mcp_content("plain") == "plain"


@pytest.mark.asyncio
async def test_sse_client_fails_pending_futures_on_disconnect_and_flattens_content():
    client = McpSseClient("srv", "http://localhost:3000")
    loop = asyncio.get_running_loop()
    fut = loop.create_future()
    client._pending[1] = fut

    class _BrokenResp:
        status = 200
        def raise_for_status(self):
            return None
        @property
        def content(self):
            class _C:
                async def readline(self):
                    return b""
            return _C()
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return None

    class _FakeSession:
        def get(self, url, allow_redirects=False):
            return _BrokenResp()

    client._session = _FakeSession()
    await client._sse_read_loop()
    assert fut.done()
    with pytest.raises(RuntimeError, match="SSE stream closed"):
        fut.result()

    # Content flattening on call_tool
    async def _fake_send(method: str, params: Dict[str, Any] | None = None, timeout: float = 30.0):
        return {"content": [{"type": "text", "text": "line1"}, {"type": "text", "text": "line2"}]}

    client._send = _fake_send  # type: ignore[method-assign]
    res = await client.call_tool("demo", {})
    assert res.ok is True
    assert res.content == "line1\nline2"


@pytest.mark.asyncio
async def test_ws_client_dispatches_async_notifications_without_deadlock_and_flattens():
    client = McpWsClient("ws-srv", "ws://localhost:3000/ws")
    handler_started = asyncio.Event()
    release_handler = asyncio.Event()

    async def _slow_handler(method: str, params: Dict[str, Any]) -> None:
        handler_started.set()
        await release_handler.wait()

    client.add_notification_handler(_slow_handler)

    # _dispatch_message must return immediately without awaiting _slow_handler inline
    await asyncio.wait_for(
        client._dispatch_message({"method": "notifications/tools/list_changed", "params": {}}),
        timeout=1.0,
    )
    await asyncio.wait_for(handler_started.wait(), timeout=1.0)
    release_handler.set()

    # Content flattening on call_tool
    async def _fake_send(method: str, params: Dict[str, Any] | None = None, timeout: float = 30.0):
        return {"content": [{"type": "text", "text": "ws-ok"}]}

    client._send = _fake_send  # type: ignore[method-assign]
    res = await client.call_tool("demo", {})
    assert res.ok is True
    assert res.content == "ws-ok"


def test_create_mcp_client_supports_sse_transport():
    client = create_mcp_client("sse-srv", url="http://localhost:3000", transport="sse")
    assert isinstance(client, McpSseClient)

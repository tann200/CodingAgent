"""tests/unit/test_mcp_client.py — Tests for TASK-21 / S3-A McpStdioClient.

Uses asyncio pipes to simulate an MCP server without launching a real subprocess.
"""

from __future__ import annotations

import asyncio
import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock

from src.core.mcp.mcp_client import McpStdioClient, McpToolDefinition, McpToolResult


class TestMcpToolDefinition:
    def test_construction(self):
        t = McpToolDefinition(name="read_file", description="Reads a file")
        assert t.name == "read_file"
        assert t.server_name == ""

    def test_with_server_name(self):
        t = McpToolDefinition(name="foo", description="bar", server_name="myserver")
        assert t.server_name == "myserver"


class TestMcpToolResult:
    def test_ok_result(self):
        r = McpToolResult(ok=True, content="hello")
        assert r.ok is True
        assert r.error == ""

    def test_error_result(self):
        r = McpToolResult(ok=False, error="timeout")
        assert r.ok is False
        assert r.content is None


class TestMcpStdioClientInit:
    def test_construction(self):
        client = McpStdioClient(name="test", cmd=["echo", "hello"])
        assert client.name == "test"
        assert client.cmd == ["echo", "hello"]
        assert client._connected is False
        assert client.tools == []

    def test_next_id_increments(self):
        client = McpStdioClient(name="t", cmd=["x"])
        assert client._next_id() == 1
        assert client._next_id() == 2
        assert client._next_id() == 3


class TestMcpStdioCommandResolution:
    """MCP-1 item 4: on Windows ``npx.cmd`` works too.

    CreateProcessW only appends ``.exe``, so a bare ``npx`` on Windows
    never finds the ``npx.cmd`` shim; the spawn command is resolved
    through PATHEXT first.
    """

    def test_nt_resolves_an_extensionless_program(self, monkeypatch):
        import src.core.mcp.mcp_client as mod

        monkeypatch.setattr(mod.os, "name", "nt")
        monkeypatch.setattr(mod.shutil, "which", lambda name: r"C:\nodejs\npx.CMD")
        assert mod._resolve_program(["npx", "-y", "shop"]) == [
            r"C:\nodejs\npx.CMD",
            "-y",
            "shop",
        ]

    def test_nt_leaves_a_program_that_already_has_an_extension(self, monkeypatch):
        import src.core.mcp.mcp_client as mod

        monkeypatch.setattr(mod.os, "name", "nt")
        calls: list[str] = []
        monkeypatch.setattr(mod.shutil, "which", lambda name: calls.append(name) or "x")
        assert mod._resolve_program(["node.exe", "shop"]) == ["node.exe", "shop"]
        assert calls == []

    def test_nt_keeps_the_command_when_nothing_is_found(self, monkeypatch):
        import src.core.mcp.mcp_client as mod

        monkeypatch.setattr(mod.os, "name", "nt")
        monkeypatch.setattr(mod.shutil, "which", lambda name: None)
        assert mod._resolve_program(["npx", "-y"]) == ["npx", "-y"]

    def test_other_platforms_are_left_alone(self, monkeypatch):
        import src.core.mcp.mcp_client as mod

        monkeypatch.setattr(mod.os, "name", "posix")
        monkeypatch.setattr(mod.shutil, "which", lambda name: "/usr/local/bin/npx")
        assert mod._resolve_program(["npx", "-y"]) == ["npx", "-y"]

    def test_an_empty_command_is_left_alone(self):
        import src.core.mcp.mcp_client as mod

        assert mod._resolve_program([]) == []

    @pytest.mark.asyncio
    async def test_connect_spawns_the_resolved_program(self, monkeypatch):
        import src.core.mcp.mcp_client as mod
        from unittest.mock import AsyncMock

        seen: dict = {}

        async def fake_spawn(*args, **kwargs):
            seen["args"] = args
            return SimpleNamespace(returncode=0, pid=1)

        async def noop(self):
            return None

        monkeypatch.setattr(mod.os, "name", "nt")
        monkeypatch.setattr(mod.shutil, "which", lambda name: r"C:\nodejs\npx.CMD")
        monkeypatch.setattr(mod.asyncio, "create_subprocess_exec", fake_spawn)
        monkeypatch.setattr(McpStdioClient, "_read_loop", noop)
        monkeypatch.setattr(McpStdioClient, "_stderr_loop", noop)
        monkeypatch.setattr(McpStdioClient, "_initialize", AsyncMock())
        client = McpStdioClient(name="shop", cmd=["npx", "-y", "shop-mcp"])
        await client.connect()
        assert seen["args"][0] == r"C:\nodejs\npx.CMD"
        assert tuple(seen["args"][1:]) == ("-y", "shop-mcp")
        assert client._connected is True


class TestMcpClientCallTool:
    """Tests for call_tool without a real subprocess (mock the request)."""

    @pytest.mark.asyncio
    async def test_call_tool_ok(self):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        client._connected = True

        async def _mock_request(method, params, timeout=30):
            assert method == "tools/call"
            assert params["name"] == "read_file"
            return {"content": [{"text": "file contents"}]}

        client._request = _mock_request
        result = await client.call_tool("read_file", {"path": "foo.txt"})
        assert result.ok is True
        assert "file contents" in result.content

    @pytest.mark.asyncio
    async def test_call_tool_timeout(self):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        client._connected = True

        # We need to test the _request-level timeout.  Since _request is now
        # responsible for the timeout, mock the transport _send so _request
        # blocks forever on the future, then the timeout in _request fires.
        async def _send_block(msg):
            await asyncio.Event().wait()  # never set → blocks forever

        client._send = _send_block  # type: ignore[method-assign]
        import src.core.mcp.mcp_client as mod

        original = mod._CALL_TIMEOUT
        mod._CALL_TIMEOUT = 0.01
        try:
            result = await client.call_tool("slow_tool", {})
            assert result.ok is False
            assert "timed out" in result.error
        finally:
            mod._CALL_TIMEOUT = original

    @pytest.mark.asyncio
    async def test_call_tool_exception(self):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        client._connected = True

        async def _err_request(method, params, timeout=30):
            raise ValueError("bad tool")

        client._request = _err_request
        result = await client.call_tool("broken", {})
        assert result.ok is False
        assert "bad tool" in result.error

    @pytest.mark.asyncio
    async def test_call_tool_dict_content_passthrough(self):
        """Result where content is a plain dict (not list) passes through."""
        client = McpStdioClient(name="srv", cmd=["dummy"])
        client._connected = True

        async def _mock_request(method, params, timeout=30):
            return {"content": {"key": "value"}}

        client._request = _mock_request
        result = await client.call_tool("dict_tool", {})
        assert result.ok is True
        assert result.content == {"key": "value"}


class TestMcpClientListTools:
    @pytest.mark.asyncio
    async def test_list_tools_populated(self):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        client._connected = True

        async def _mock_request(method, params, timeout=30):
            return {
                "tools": [
                    {"name": "tool_a", "description": "desc A", "inputSchema": {}},
                    {"name": "tool_b", "description": "desc B"},
                ]
            }

        client._request = _mock_request
        tools = await client.list_tools()
        assert len(tools) == 2
        assert tools[0].name == "tool_a"
        assert tools[1].name == "tool_b"
        assert tools[0].server_name == "srv"

    @pytest.mark.asyncio
    async def test_list_tools_empty(self):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        client._connected = True

        async def _mock_request(method, params, timeout=30):
            return {"tools": []}

        client._request = _mock_request
        tools = await client.list_tools()
        assert tools == []


class TestMcpClientRegisterTools:
    @pytest.mark.asyncio
    async def test_register_tools_calls_registry(self):
        client = McpStdioClient(name="myserver", cmd=["dummy"])
        client._connected = True
        client.tools = []

        async def _mock_list():
            return [
                McpToolDefinition(
                    name="read", description="read it", server_name="myserver"
                ),
                McpToolDefinition(
                    name="write", description="write it", server_name="myserver"
                ),
            ]

        client.list_tools = _mock_list

        registry = MagicMock()
        registry.register = MagicMock()

        count = await client.register_tools(registry)
        assert count == 2
        assert registry.register.call_count == 2

    @pytest.mark.asyncio
    async def test_register_tools_into_real_registry_uses_canonical_mcp_names(self):
        from src.tools._registry import ToolRegistry

        client = McpStdioClient(name="myserver", cmd=["dummy"])
        client._connected = True

        async def _mock_list():
            return [
                McpToolDefinition(name="read", description="read it", server_name="myserver"),
            ]

        client.list_tools = _mock_list
        real_registry = ToolRegistry()
        count = await client.register_tools(real_registry)
        assert count == 1
        assert "mcp__myserver__read" in real_registry.list()
        entry = real_registry.get("mcp__myserver__read")
        assert entry is not None
        assert entry["origin"] == "mcp"

    @pytest.mark.asyncio
    async def test_register_tools_skips_conflict(self):
        client = McpStdioClient(name="myserver", cmd=["dummy"])
        client._connected = True

        async def _mock_list():
            return [McpToolDefinition(name="conflict", description="x")]

        client.list_tools = _mock_list

        registry = MagicMock()
        registry.register = MagicMock(side_effect=ValueError("conflict"))

        count = await client.register_tools(registry)
        assert count == 0  # conflict swallowed, not raised


class TestMcpClientDisconnect:
    @pytest.mark.asyncio
    async def test_disconnect_when_not_connected_is_noop(self):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        # Should not raise
        await client.disconnect()
        assert client._connected is False


# ---------------------------------------------------------------------------
# DE26-9: stdio redaction parity with the HTTP/SSE/WS siblings
# ---------------------------------------------------------------------------


class _FakeStdout:
    """Async iterator over preset byte lines, standing in for a pipe."""

    def __init__(self, lines):
        self._lines = list(lines)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._lines:
            raise StopAsyncIteration
        return self._lines.pop(0)


def _capture_debug_logs(monkeypatch_target_logger_name: str):
    """Manual logging.Handler capture (the gate runs with -p no:logging, so
    pytest's caplog fixture is unavailable).  Returns (captured, handler,
    logger, restore-fn)."""
    import logging

    captured: list = []

    class _Capture(logging.Handler):
        def emit(self, record):
            captured.append(record.getMessage())

    handler = _Capture(level=logging.DEBUG)
    target_logger = logging.getLogger(monkeypatch_target_logger_name)
    old_level = target_logger.level
    target_logger.addHandler(handler)
    target_logger.setLevel(logging.DEBUG)

    def _restore():
        target_logger.removeHandler(handler)
        target_logger.setLevel(old_level)

    return captured, _restore


class TestMcpClientRedactionParity:
    @pytest.mark.asyncio
    async def test_call_tool_error_is_redacted(self, monkeypatch):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        client._connected = True
        monkeypatch.setattr(
            "src.core.security.redaction.redact_secrets",
            lambda s: s.replace("SENTINEL", "[REDACTED]"),
        )

        async def _boom(method, params, timeout=30):
            raise RuntimeError("db auth failed: password=SENTINEL")

        client._request = _boom
        result = await client.call_tool("query", {})
        assert result.ok is False
        assert "SENTINEL" not in (result.error or "")
        assert "[REDACTED]" in (result.error or "")

    @pytest.mark.asyncio
    async def test_read_loop_redacts_server_jsonrpc_error(self, monkeypatch):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        monkeypatch.setattr(
            "src.core.security.redaction.redact_secrets",
            lambda s: s.replace("SENTINEL", "[REDACTED]"),
        )
        client._process = SimpleNamespace(
            stdout=_FakeStdout(
                [b'{"id": 1, "error": {"message": "auth failed: token=SENTINEL"}}']
            ),
            stderr=None,
            # McpStdioClient.__del__ checks returncode; a finished fake keeps
            # the safety-net kill path from running against the stub.
            returncode=0,
        )
        fut = asyncio.get_running_loop().create_future()
        client._pending[1] = fut

        await client._read_loop()

        assert fut.done()
        exc = fut.exception()
        assert isinstance(exc, RuntimeError)
        assert "SENTINEL" not in str(exc)
        assert "[REDACTED]" in str(exc)

    @pytest.mark.asyncio
    async def test_read_loop_redacts_non_json_stdout_debug_log(self, monkeypatch):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        monkeypatch.setattr(
            "src.core.security.redaction.redact_secrets",
            lambda s: s.replace("SENTINEL", "[REDACTED]"),
        )
        client._process = SimpleNamespace(
            stdout=_FakeStdout([b"server banner: credential SENTINEL exposed"]),
            stderr=None,
            returncode=0,
        )

        captured, _restore = _capture_debug_logs("src.core.mcp.mcp_client")
        try:
            await client._read_loop()
        finally:
            _restore()

        assert any("[REDACTED]" in m and "SENTINEL" not in m for m in captured)

    @pytest.mark.asyncio
    async def test_stderr_loop_redacts_debug_log(self, monkeypatch):
        client = McpStdioClient(name="srv", cmd=["dummy"])
        monkeypatch.setattr(
            "src.core.security.redaction.redact_secrets",
            lambda s: s.replace("SENTINEL", "[REDACTED]"),
        )
        client._process = SimpleNamespace(
            stdout=None,
            stderr=_FakeStdout([b"connection string password=SENTINEL"]),
            returncode=0,
        )

        captured, _restore = _capture_debug_logs("src.core.mcp.mcp_client")
        try:
            await client._stderr_loop()
        finally:
            _restore()

        assert any("[REDACTED]" in m and "SENTINEL" not in m for m in captured)


class TestSafeEnvWhitelist:
    r"""MCP-6 Playwright slice: the scrubbed spawn env must keep the
    Windows node toolchain alive without carrying secret values.

    Measured 2027-01-02: with the pre-fix whitelist, ``npx -y
    @playwright/mcp`` died before initialize — npm received the
    unexpanded ``${APPDATA}`` placeholder of its default config path and
    failed with ``lstat '...\${APPDATA}' enoent``.  The keys pinned here
    are paths and metadata only; SPEC-03's intent (no secret values to
    untrusted servers) is pinned by the second test.
    """

    #: Keys the Windows node/npm toolchain needs to expand its default
    #: paths (the APPDATA family) and to execute/resolve the .cmd shims.
    _WINDOWS_NODE_KEYS = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "PROGRAMDATA",
        "ALLUSERSPROFILE",
        "PUBLIC",
        "COMSPEC",
        "PATHEXT",
    }

    def test_the_whitelist_covers_the_windows_node_toolchain(self):
        import src.core.mcp.mcp_client as mod

        keys = set(mod._SAFE_ENV_KEYS)
        missing = self._WINDOWS_NODE_KEYS - keys
        assert not missing, f"_SAFE_ENV_KEYS missing {sorted(missing)}"

    def test_the_whitelist_carries_no_secret_shape(self):
        import re

        import src.core.mcp.mcp_client as mod

        secret_re = re.compile(r"(api[_-]?key|token|secret|password|credential)", re.IGNORECASE)
        offenders = [k for k in mod._SAFE_ENV_KEYS if secret_re.search(k)]
        assert not offenders, f"secret-shaped env keys in the whitelist: {offenders}"

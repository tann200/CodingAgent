"""mcp_client.py — Outbound MCP client (stdio transport).

TASK-21 / S3-A: Connects to an MCP server subprocess over stdio using the
Model Context Protocol JSON-RPC 2.0 wire format.

This client handles the stdio transport only (the first transport in the
dependency plan).  HTTP/SSE transport is deferred to S3-A-http.

Usage::

    from src.core.mcp.mcp_client import McpStdioClient

    client = McpStdioClient(
        name="filesystem",
        cmd=["npx", "-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
    )
    await client.connect()
    tools = await client.list_tools()
    result = await client.call_tool("read_file", {"path": "/tmp/hello.txt"})
    await client.disconnect()

Integration with ToolRegistry::

    from src.core.mcp.mcp_client import McpStdioClient
    from src.tools._registry import build_registry

    client = McpStdioClient(name="mymcp", cmd=["my-mcp-server"])
    await client.connect()
    registry = build_registry()
    await client.register_tools(registry)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from src.core.mcp.mcp_content import Picture, split_content, with_pictures

logger = logging.getLogger(__name__)


def _resolve_program(cmd: List[str]) -> List[str]:
    """Resolve an extension-less program through PATHEXT on Windows.

    CreateProcessW only appends ``.exe``, so a bare ``npx`` never finds
    the ``npx.cmd`` shim.  Returns the command with its first element
    replaced by the resolved path when one is found, else unchanged.
    """
    if os.name != "nt" or not cmd:
        return list(cmd)
    head = str(cmd[0])
    if os.path.splitext(head)[1]:
        return list(cmd)
    try:
        resolved = shutil.which(head)
    except Exception:
        return list(cmd)
    if not resolved:
        return list(cmd)
    return [resolved, *cmd[1:]]

# Scrub whitelist for MCP server subprocess environments (SPEC-03): keys
# only — paths and metadata, never secret values.  The Windows node/npm
# toolchain needs its base set: without the APPDATA family, npm receives
# the unexpanded ``${APPDATA}`` placeholder of its default config path and
# the server dies before initialize (measured 2027-01-02, MCP-6
# Playwright slice: ``lstat '<cwd>\${APPDATA}' enoent``); COMSPEC/PATHEXT
# keep the .cmd shims executable and resolvable.  Pinned by
# tests/unit/test_mcp_client.py::TestSafeEnvWhitelist.
_SAFE_ENV_KEYS = {
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "LANG",
    "LC_ALL",
    "TERM",
    "TMPDIR",
    "TMP",
    "TEMP",
    "SYSTEMROOT",
    "WINDIR",
    "APPDATA",
    "LOCALAPPDATA",
    "USERPROFILE",
    "PROGRAMDATA",
    "ALLUSERSPROFILE",
    "PUBLIC",
    "COMSPEC",
    "PATHEXT",
}

_JSONRPC_VERSION = "2.0"
_INITIALIZE_TIMEOUT = 10.0
_CALL_TIMEOUT = 30.0


@dataclass
class McpToolDefinition:
    """Describes a tool exposed by an MCP server."""

    name: str
    description: str
    input_schema: Dict[str, Any] = field(default_factory=dict)
    server_name: str = ""
    #: The server's own mark (``annotations.readOnlyHint``); not proof
    #: (MCP-4 item 1) — ``tool_choice.classify_read_only`` weighs it with
    #: the tool name.
    read_only_hint: Optional[bool] = None


def read_only_hint_from_raw(raw_tool: Any) -> Optional[bool]:
    """The server's read-only mark of one ``tools/list`` entry, if it gave one."""
    if not isinstance(raw_tool, dict):
        return None
    annotations = raw_tool.get("annotations")
    if not isinstance(annotations, dict):
        return None
    hint = annotations.get("readOnlyHint")
    return hint if isinstance(hint, bool) else None


@dataclass
class McpToolResult:
    """Result from calling an MCP server tool."""

    ok: bool
    content: Any = None
    error: str = ""
    pictures: List[Picture] = field(default_factory=list)


class McpStdioClient:
    """Async MCP client using stdio transport.

    Lifecycle:
        1. ``await client.connect()``  — launch subprocess, run ``initialize``
        2. ``await client.list_tools()`` — enumerate available tools
        3. ``await client.call_tool(name, args)`` — invoke a tool
        4. ``await client.disconnect()`` — send ``shutdown`` and terminate

    Attributes:
        name:    Human-readable server name (used as tool origin tag).
        cmd:     Command to launch the MCP server subprocess.
        tools:   Tool definitions discovered after ``connect()``.
    """

    def __init__(
        self, name: str, cmd: List[str], env: Optional[Dict[str, str]] = None
    ) -> None:
        self.name = name
        self.cmd = cmd
        # Optional environment variables to inject into the subprocess.
        # When provided we merge these with the current process environment
        # before launching so sensitive keys (eg. CONTEXT7_API_KEY) can be
        # supplied without committing them to repository files.
        self._env = dict(env) if isinstance(env, dict) else None
        self.tools: List[McpToolDefinition] = []
        self._process: Optional[asyncio.subprocess.Process] = None
        self._request_id: int = 0
        self._pending: Dict[int, asyncio.Future] = {}
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None
        self._connected: bool = False
        self._notification_handlers: List[
            Callable[[str, Dict[str, Any]], Optional[Awaitable[None]]]
        ] = []

    def __del__(self) -> None:
        """Safety net: kill the subprocess if disconnect() was not called."""
        if self._process is not None and self._process.returncode is None:
            try:
                os.kill(self._process.pid, signal.SIGTERM)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass

    def add_notification_handler(
        self,
        handler: Callable[[str, Dict[str, Any]], Optional[Awaitable[None]]],
    ) -> None:
        """Register a callback for inbound server notifications.

        The handler receives ``(method, params)`` for JSON-RPC notifications
        where the server message has a ``method`` field and no ``id``.
        """
        if not callable(handler):
            raise TypeError("notification handler must be callable")
        self._notification_handlers.append(handler)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def connect(self) -> None:
        """Start the MCP server subprocess and run ``initialize``."""
        if self._connected:
            return

        spawn_cmd = _resolve_program(list(self.cmd))
        logger.info("mcp_client[%s]: starting subprocess %s", self.name, spawn_cmd)
        # Scrub parent environment (SPEC-03): the module-level whitelist
        # carries paths and metadata only — never secret values.
        proc_env = {k: v for k, v in os.environ.items() if k in _SAFE_ENV_KEYS}
        if self._env is not None:
            proc_env.update({str(k): str(v) for k, v in self._env.items()})

        self._process = await asyncio.create_subprocess_exec(
            *spawn_cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=proc_env,
            limit=16 * 1024 * 1024,
        )

        # Start background reader and stderr draining tasks
        self._reader_task = asyncio.create_task(
            self._read_loop(), name=f"mcp-reader-{self.name}"
        )
        self._stderr_task = asyncio.create_task(
            self._stderr_loop(), name=f"mcp-stderr-{self.name}"
        )

        # Run MCP initialize handshake — clean up on failure so the client
        # does not hold a dangling process or reader task.
        try:
            await self._initialize()
        except Exception as exc:
            logger.warning(
                "mcp_client[%s]: initialize failed: %s — cleaning up", self.name, exc
            )
            if self._reader_task:
                self._reader_task.cancel()
                try:
                    await self._reader_task
                except (asyncio.CancelledError, Exception):
                    pass
                self._reader_task = None
            if self._stderr_task:
                self._stderr_task.cancel()
                try:
                    await self._stderr_task
                except (asyncio.CancelledError, Exception):
                    pass
                self._stderr_task = None
            if self._process:
                try:
                    self._process.terminate()
                    await asyncio.wait_for(self._process.wait(), timeout=3.0)
                except Exception:
                    try:
                        self._process.kill()
                    except Exception:
                        pass
                self._process = None
            raise
        self._connected = True
        logger.info("mcp_client[%s]: connected", self.name)

    async def disconnect(self) -> None:
        """Send ``shutdown`` notification and terminate the subprocess."""
        if not self._connected:
            return
        try:
            await self._notify("shutdown", {})
        except Exception:
            pass
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except (asyncio.CancelledError, Exception):
                pass
            self._reader_task = None
        if self._stderr_task:
            self._stderr_task.cancel()
            try:
                await self._stderr_task
            except (asyncio.CancelledError, Exception):
                pass
            self._stderr_task = None
        if self._process:
            try:
                self._process.terminate()
                await asyncio.wait_for(self._process.wait(), timeout=3.0)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
        self._connected = False
        logger.info("mcp_client[%s]: disconnected", self.name)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def list_tools(self) -> List[McpToolDefinition]:
        """Return the list of tools exposed by this MCP server."""
        resp = await self._request("tools/list", {})
        raw_tools = resp.get("tools", [])
        self.tools = [
            McpToolDefinition(
                name=t.get("name", ""),
                description=t.get("description", ""),
                input_schema=t.get("inputSchema", {}),
                server_name=self.name,
                read_only_hint=read_only_hint_from_raw(t),
            )
            for t in raw_tools
            if t.get("name")
        ]
        return self.tools

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> McpToolResult:
        """Invoke *name* on the MCP server with *arguments*.

        Returns a ``McpToolResult`` with ``ok=True`` on success.
        """
        try:
            resp = await self._request("tools/call", {"name": name, "arguments": arguments}, timeout=_CALL_TIMEOUT)
            # MCP spec: result has a "content" list of content blocks
            content = resp.get("content", resp)
            text, pictures = split_content(content)
            return McpToolResult(ok=True, content=text, pictures=pictures)
        except asyncio.TimeoutError:
            return McpToolResult(ok=False, error=f"Tool call '{name}' timed out")
        except Exception as exc:
            # DE26-9: redact credentials a server may embed in errors
            # (parity with the HTTP/SSE/WS sibling clients).
            from src.core.mcp.mcp_http_client import _safe_mcp_err

            return McpToolResult(ok=False, error=_safe_mcp_err(exc))

    async def register_tools(self, registry, policy=None) -> int:
        """Discover tools and register them in *registry*.

        Tools use canonical ``mcp__<server>__<tool>`` names with a legacy
        ``<server>/<tool>`` executable alias. Visibility and allowlist metadata
        come from the resolved server policy.

        Returns:
            Number of tools registered.
        """
        from src.core.mcp.tool_names import register_mcp_tool

        tools = await self.list_tools()
        count = 0
        for tool_def in tools:
            client = self  # capture for closure

            async def _async_call(
                _tool_def=tool_def, _client=client, **kwargs
            ) -> Dict[str, Any]:
                result = await _client.call_tool(_tool_def.name, kwargs)
                return with_pictures(result)

            try:
                register_mcp_tool(
                    registry,
                    server=self.name,
                    tool=tool_def.name,
                    fn=_async_call,
                    description=tool_def.description,
                    input_schema=tool_def.input_schema,
                    policy=policy,
                )
                count += 1
            except Exception as exc:
                logger.warning(
                    "mcp_client[%s]: failed to register %s: %s",
                    self.name,
                    tool_def.name,
                    exc,
                )

        logger.info("mcp_client[%s]: registered %d tool(s)", self.name, count)
        return count

    # ------------------------------------------------------------------
    # Internal JSON-RPC helpers
    # ------------------------------------------------------------------

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    async def _send(self, message: Dict[str, Any]) -> None:
        """Write a JSON-RPC message to the subprocess stdin."""
        if not self._process or not self._process.stdin:
            raise RuntimeError("MCP client not connected")
        raw = json.dumps(message) + "\n"
        self._process.stdin.write(raw.encode())
        await self._process.stdin.drain()

    async def _request(
        self, method: str, params: Dict[str, Any], timeout: float = _INITIALIZE_TIMEOUT  # noqa: ASYNC109 -- per-call JSON-RPC timeout; callers set it explicitly
    ) -> Dict[str, Any]:
        """Send a JSON-RPC request and await the response."""
        req_id = self._next_id()
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        msg = {
            "jsonrpc": _JSONRPC_VERSION,
            "id": req_id,
            "method": method,
            "params": params,
        }
        try:
            await asyncio.wait_for(self._send(msg), timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(req_id, None)
            raise
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(req_id, None)

    async def _notify(self, method: str, params: Dict[str, Any]) -> None:
        """Send a JSON-RPC notification (no response expected)."""
        msg = {
            "jsonrpc": _JSONRPC_VERSION,
            "method": method,
            "params": params,
        }
        await self._send(msg)

    async def _initialize(self) -> None:
        """Run the MCP initialize handshake."""
        # NOTE: _request() already enforces _INITIALIZE_TIMEOUT internally;
        # wrapping it in a second wait_for would cause the inner CancelledError
        # to propagate before the outer error handler runs.
        resp = await self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "clientInfo": {"name": "codingagent", "version": "1.0"},
            },
        )
        # Send initialized notification
        await self._notify("notifications/initialized", {})
        logger.debug(
            "mcp_client[%s]: initialize complete: %s", self.name, resp.get("serverInfo")
        )

    async def _read_loop(self) -> None:
        """Background task: read stdout lines and dispatch JSON-RPC responses."""
        if not self._process or not self._process.stdout:
            return
        # DE26-9: the stdio transport must apply the same redaction as the
        # HTTP/SSE/WS siblings -- server JSON-RPC errors and raw stdout
        # fragments can carry embedded credentials.
        from src.core.mcp.mcp_http_client import _safe_mcp_err

        try:
            async for raw_line in self._process.stdout:
                line = raw_line.decode(errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    logger.debug(
                        "mcp_client[%s]: non-JSON stdout: %s",
                        self.name,
                        # Redact the full line BEFORE truncating so a secret
                        # straddling the 120-char boundary is fully masked.
                        _safe_mcp_err(line)[:120],
                    )
                    continue
                msg_id = msg.get("id")
                if msg_id is not None and msg_id in self._pending:
                    fut = self._pending[msg_id]
                    if not fut.done():
                        if "error" in msg:
                            # Redact at the source: this exception propagates
                            # to every _request caller (call_tool, list_tools,
                            # initialize).
                            fut.set_exception(
                                RuntimeError(_safe_mcp_err(msg["error"]))
                            )
                        else:
                            fut.set_result(msg.get("result", {}))
                else:
                    method = msg.get("method")
                    if method and isinstance(method, str):
                        params = msg.get("params")
                        if not isinstance(params, dict):
                            params = {}
                        for handler in list(self._notification_handlers):
                            try:
                                maybe_coro = handler(method, params)
                                if asyncio.iscoroutine(maybe_coro):
                                    # Schedule async handlers off _read_loop so callbacks
                                    # (e.g. tools/list_changed -> list_tools()) cannot deadlock.
                                    async def _run_handler(coro, _m=method):
                                        try:
                                            await coro
                                        except Exception as _he:
                                            logger.debug(
                                                "mcp_client[%s]: async notification handler error (%s): %s",
                                                self.name,
                                                _m,
                                                _he,
                                            )

                                    asyncio.create_task(_run_handler(maybe_coro))
                            except Exception as notify_exc:
                                logger.debug(
                                    "mcp_client[%s]: notification handler error (%s): %s",
                                    self.name,
                                    method,
                                    notify_exc,
                                )
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.debug("mcp_client[%s]: read loop error: %s", self.name, exc)
        finally:
            # Resolve any remaining pending futures with an error
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("MCP client disconnected"))
            self._pending.clear()

    async def _stderr_loop(self) -> None:
        """Background task: drain stderr lines and log at debug level."""
        if not self._process or not self._process.stderr:
            return
        # DE26-9: stderr may carry credentials (server connection strings).
        from src.core.mcp.mcp_http_client import _safe_mcp_err

        try:
            async for raw_line in self._process.stderr:
                line = raw_line.decode(errors="replace").strip()
                if line:
                    logger.debug(
                        "mcp_client[%s:stderr]: %s", self.name, _safe_mcp_err(line)
                    )
        except (asyncio.CancelledError, Exception):
            pass


# ---------------------------------------------------------------------------
# TASK-9 / TASK-10: Multi-transport factory
# ---------------------------------------------------------------------------


def create_mcp_client(
    name: str,
    *,
    cmd: Optional[List[str]] = None,
    url: Optional[str] = None,
    headers: Optional[Dict[str, Any]] = None,
    env: Optional[Dict[str, str]] = None,
    transport: Optional[str] = None,
) -> Any:
    """Return the appropriate MCP client for the given transport.

    Transport selection:
    - If *cmd* is provided → stdio transport (``McpStdioClient``).
    - If *url* starts with ``ws://`` or ``wss://`` → WebSocket transport
      (``McpWsClient``).
    - If *transport* is ``"sse"`` with an ``http://`` or ``https://`` URL →
      HTTP+SSE transport (``McpSseClient``).
    - If *url* starts with ``http://`` or ``https://`` → HTTP Streamable
      transport (``McpHttpClient``).
    """
    if cmd is not None:
        return McpStdioClient(name=name, cmd=cmd, env=env)

    if url is not None:
        scheme = url.split("://", 1)[0].lower() if "://" in url else ""
        norm_transport = (transport or "").strip().lower()
        if scheme in ("ws", "wss") or norm_transport in ("ws", "websocket"):
            from src.core.mcp.mcp_ws_client import McpWsClient

            return McpWsClient(name=name, url=url, headers=headers)
        if scheme in ("http", "https"):
            if norm_transport == "sse":
                from src.core.mcp.mcp_sse_client import McpSseClient

                return McpSseClient(name=name, url=url, headers=headers)
            from src.core.mcp.mcp_http_client import McpHttpClient

            return McpHttpClient(name=name, url=url, headers=headers)
        raise ValueError(
            f"create_mcp_client: unrecognised URL scheme {scheme!r} in {url!r}. "
            "Expected http://, https://, ws://, or wss://."
        )

    raise ValueError(
        "create_mcp_client: provide either 'cmd' (stdio) or 'url' (HTTP/SSE/WebSocket)."
    )

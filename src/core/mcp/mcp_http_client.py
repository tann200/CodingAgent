"""mcp_http_client.py — Outbound MCP client (HTTP Streamable transport).

Implements the HTTP Streamable transport for connecting to MCP servers
over HTTP using the Model Context Protocol.

Usage::

    from src.core.mcp.mcp_http_client import McpHttpClient

    client = McpHttpClient(
        name="my-server",
        url="http://localhost:3000/mcp",
    )
    await client.connect()
    tools = await client.list_tools()
    result = await client.call_tool("my_tool", {"arg": "value"})
    await client.disconnect()

Integration with ToolRegistry::

    from src.core.mcp.mcp_http_client import McpHttpClient
    from src.core.orchestration.tool_registry import ToolRegistry

    client = McpHttpClient(name="mymcp", url="http://localhost:3000/mcp")
    await client.connect()
    registry = ToolRegistry()
    await client.register_tools(registry)
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

import httpx

from src.core.mcp.mcp_client import McpToolDefinition, McpToolResult

logger = logging.getLogger(__name__)


def _safe_mcp_url(url: str) -> str:
    """Strip userinfo and query parameters from an MCP URL before logging."""
    try:
        from urllib.parse import urlsplit

        parts = urlsplit(str(url or ""))
        if not parts.scheme or not parts.hostname:
            return "[redacted-url]"
        host = parts.hostname
        if ":" in host:
            host = f"[{host}]"
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://{host}{port}{parts.path or ''}"
    except Exception:
        return "[redacted-url]"


def _safe_mcp_err(err: Any) -> str:
    """Redact credentials/secrets from MCP error strings before logging or returning."""
    try:
        from src.core.security.redaction import redact_secrets

        return redact_secrets(str(err))
    except Exception:
        return "[mcp error redacted]"

_JSONRPC_VERSION = "2.0"
_CALL_TIMEOUT = 30.0
_SSE_TIMEOUT = 60.0  # Max time to consume an SSE response


class McpHttpClient:
    """Async MCP client using HTTP Streamable transport.

    Lifecycle:
        - Created (not connected)
        - connect() -> Connected
        - call_tool() / list_tools() -> Active
        - disconnect() -> Disconnected
    """

    def __init__(
        self,
        name: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = _CALL_TIMEOUT,
    ):
        self.name = name
        self.url = url
        self.headers = headers or {}
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None
        self._tools: List[McpToolDefinition] = []
        self._connected = False
        self._request_counter = 0

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        """Connect to the MCP server and initialize."""
        if self._connected:
            return

        from src.core.mcp._pinned_transport import build_pinned_httpx_transport
        from src.tools.web_tools import resolve_and_validate_mcp_url

        pinned_host, pinned_ips = resolve_and_validate_mcp_url(
            self.url, allowed_schemes=("http", "https")
        )
        transport = build_pinned_httpx_transport(pinned_host, pinned_ips)

        self._client = httpx.AsyncClient(
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                **self.headers,
            },
            timeout=httpx.Timeout(self.timeout),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

        try:
            await self._request(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {
                        "name": f"codingagent-mcp-{self.name}",
                        "version": "0.1.0",
                    },
                },
            )
            # Send initialized notification per MCP specification
            try:
                await self._notify("notifications/initialized", {})
            except Exception as notify_err:
                logger.debug("McpHttpClient: initialized notification failed: %s", notify_err)
            self._connected = True
            logger.info(
                "McpHttpClient: connected to %s at %s",
                self.name,
                _safe_mcp_url(self.url),
            )
        except Exception:
            await self.disconnect()
            raise

    async def disconnect(self) -> None:
        """Disconnect from the MCP server."""
        if self._client:
            await self._client.aclose()
            self._client = None
        self._connected = False
        logger.info(f"McpHttpClient: disconnected from {self.name}")

    async def list_tools(self) -> List[McpToolDefinition]:
        """Return the list of tools exposed by this MCP server."""
        if not self._connected:
            raise RuntimeError("Not connected. Call connect() first.")

        resp = await self._request("tools/list", {})
        raw_tools = resp.get("tools", [])
        self._tools = [
            McpToolDefinition(
                name=t.get("name", ""),
                description=t.get("description", ""),
                input_schema=t.get("inputSchema", {}),
                server_name=self.name,
            )
            for t in raw_tools
            if t.get("name")
        ]
        return self._tools

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> McpToolResult:
        """Invoke *name* on the MCP server with *arguments*."""
        if not self._connected:
            return McpToolResult(ok=False, error="Not connected")

        try:
            resp = await asyncio.wait_for(
                self._request("tools/call", {"name": name, "arguments": arguments}),
                timeout=self.timeout,
            )
            content = resp.get("content", resp)
            if isinstance(content, list):
                parts = []
                for block in content:
                    if isinstance(block, dict):
                        parts.append(str(block.get("text") or block.get("data") or ""))
                    else:
                        parts.append(str(block))
                return McpToolResult(ok=True, content="\n".join(parts))
            return McpToolResult(ok=True, content=content)
        except asyncio.TimeoutError:
            return McpToolResult(ok=False, error=f"Tool '{name}' timed out")
        except Exception as exc:
            return McpToolResult(ok=False, error=_safe_mcp_err(exc))

    async def register_tools(self, registry, policy=None) -> int:
        """Register MCP tools with canonical names and legacy aliases."""
        from src.core.mcp.tool_names import register_mcp_tool

        tools = await self.list_tools()
        count = 0
        for tool_def in tools:
            async def _call(tool_def=tool_def, **kwargs):
                result = await self.call_tool(tool_def.name, kwargs)
                if result.ok:
                    return {"ok": True, "output": result.content}
                return {"ok": False, "error": result.error}

            try:
                register_mcp_tool(
                    registry,
                    server=self.name,
                    tool=tool_def.name,
                    fn=_call,
                    description=tool_def.description,
                    input_schema=tool_def.input_schema,
                    policy=policy,
                )
                count += 1
            except Exception as e:
                logger.warning("Failed to register %s: %s", tool_def.name, e)

        logger.info("McpHttpClient: registered %d tools from %s", count, self.name)
        return count

    async def _notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        """Send a JSON-RPC notification (no id) to the MCP server."""
        if not self._client:
            return
        payload = {
            "jsonrpc": _JSONRPC_VERSION,
            "method": method,
            "params": params or {},
        }
        try:
            await self._client.post(self.url, json=payload)
        except Exception as exc:
            logger.debug(f"McpHttpClient: notification failed (non-fatal): {exc}")

    async def _request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Send a JSON-RPC request to the MCP server."""
        if not self._client:
            raise RuntimeError("No client. Call connect() first.")

        self._request_counter += 1
        request_id = f"{self.name}-{method}-{self._request_counter}"
        payload = {
            "jsonrpc": _JSONRPC_VERSION,
            "id": request_id,
            "method": method,
            "params": params,
        }

        try:
            response = await self._client.post(self.url, json=payload)
            if isinstance(getattr(response, "status_code", None), int) and 300 <= response.status_code < 400:
                raise PermissionError(
                    f"McpHttpClient: blocked HTTP redirect ({response.status_code}) from {_safe_mcp_url(self.url)}"
                )
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")

            if "text/event-stream" in content_type:
                data = await self._handle_sse(response)
            else:
                raw_bytes = getattr(response, "content", b"")
                if isinstance(raw_bytes, (bytes, bytearray)) and len(raw_bytes) > 10 * 1024 * 1024:
                    raise ValueError(
                        f"McpHttpClient: response exceeded 10 MiB limit ({len(raw_bytes)} bytes)"
                    )
                data = response.json()

            if isinstance(data, dict):
                if "error" in data:
                    err = data["error"]
                    err_msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                    raise RuntimeError(f"MCP server error: {_safe_mcp_err(err_msg)}")
                if "result" in data and isinstance(data["result"], dict):
                    return data["result"]
            return data
        except httpx.HTTPError as e:
            logger.error("McpHttpClient: request failed: %s", _safe_mcp_err(e))
            raise

    async def _handle_sse(self, response: httpx.Response) -> Dict[str, Any]:
        """Handle SSE stream response. Times out after _SSE_TIMEOUT to prevent hanging."""
        result: Dict[str, Any] = {"content": [], "tools": []}
        rpc_envelope: Optional[Dict[str, Any]] = None

        async def _consume_sse():
            nonlocal rpc_envelope
            total_bytes = 0
            async for line in response.aiter_lines():
                total_bytes += len(line.encode("utf-8", errors="ignore"))
                if total_bytes > 10 * 1024 * 1024:
                    raise ValueError("McpHttpClient: SSE stream exceeded 10 MiB limit")
                line = line.strip()
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if not data:
                        continue
                    try:
                        event = json.loads(data)
                        if not isinstance(event, dict):
                            continue
                        method = event.get("method")
                        if method == "tools/list":
                            result["tools"] = event.get("params", {}).get("tools", [])
                        elif event.get("id") is not None:
                            rpc_envelope = event
                            break
                    except json.JSONDecodeError:
                        pass

        try:
            await asyncio.wait_for(_consume_sse(), timeout=_SSE_TIMEOUT)
        except asyncio.TimeoutError:
            logger.debug("SSE parse timed out after %.0fs", _SSE_TIMEOUT)
        except Exception as e:
            logger.debug(f"SSE parsing: {e}")
        if rpc_envelope is not None:
            return rpc_envelope
        return result

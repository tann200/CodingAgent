"""MCP-6 — Tried with the servers people use (Playwright slice).

Owner direction 2027-01-02: "I want playwright mcp support" — Playwright
is the first server on MCP-6's list, and the catalog already ships the
preset (``browser``: ``npx -y @playwright/mcp``, stdio; catalog health
measured ok 2027-01-02, npm 0.0.88).  This is the network-marked live
half: launch the preset through the production stdio client
(``McpStdioClient`` applies the PATHEXT resolution itself) and complete
``initialize`` + ``tools/list``.

The offline half — the preset pins, the web_search survival rule (the
owner's second constraint), and the add/remove round trip — is
``tests/unit/test_mcp_browser_support.py``.  MCP-6 also asks for one
real task per server on qwen4; that agent run is owner-gated (SM rules),
and the protocol-level handshake below is the support-side proof.

Skip guards: no ``npx`` on PATH, or the npm registry unreachable (the
first ``npx -y`` run downloads the package; a cold cache can make the
10 s initialize budget tight — on CI flake, quarantine with an expiry
rather than widening the timeout).  A reachable registry with a failing
handshake is a real failure, not a skip.
"""

from __future__ import annotations

import shutil
import socket

import pytest

from src.cli.mcp_presets import resolve_preset
from src.core.mcp.mcp_client import McpStdioClient

pytestmark = [pytest.mark.integration, pytest.mark.network]

#: The documented core of @playwright/mcp (0.0.x line): navigation,
#: clicking, and the snapshot tool.  A server answering tools/list with
#: none of these is not the Playwright MCP server.
_CORE_TOOLS = {"browser_navigate", "browser_click", "browser_snapshot"}


def _registry_reachable(host: str = "registry.npmjs.org", port: int = 443) -> bool:
    try:
        with socket.create_connection((host, port), timeout=5.0):
            return True
    except OSError:
        return False


@pytest.mark.asyncio
async def test_playwright_mcp_server_completes_the_stdio_handshake():
    npx = shutil.which("npx")
    if npx is None:
        pytest.skip("npx not on PATH — the browser preset launches via npx")
    if not _registry_reachable():
        pytest.skip("npm registry unreachable — network-marked test")

    resolved = resolve_preset("browser")
    assert len(resolved) == 1
    _name, entry = resolved[0]
    client = McpStdioClient(name="browser", cmd=list(entry["cmd"]))
    try:
        # connect() spawns via _resolve_program (npx -> npx.cmd on
        # Windows) and runs initialize; list_tools() the handshake's
        # second half.
        await client.connect()
        tools = await client.list_tools()
    finally:
        await client.disconnect()

    names = {t.name for t in tools}
    assert names, "the Playwright MCP server must expose tools"
    assert _CORE_TOOLS & names, (
        f"expected the Playwright MCP core tools {sorted(_CORE_TOOLS)}, "
        f"got {sorted(names)[:12]}"
    )

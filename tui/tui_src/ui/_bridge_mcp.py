"""Bridge-side MCP server operations for the /mcp screen.

The screen in ``features/mcp/screen.py`` must not import ``src.core``
directly; these adapters are its only path to configuration, the MCP
client and the preset catalog.  Every method is a staticmethod so a
screen can call it without an app and a test can replace it.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from ._bridge_ui_services import (
    BridgeUiServicesMixin,
    _config_loader,
    _load_backend_module,
    _redact_status_error,
)

_MCP_TEST_TIMEOUT = 10.0

# Where to get the programs MCP servers commonly start with (MCP-1 item 4).
_MCP_INSTALL_HINTS = {
    "npx": "Install Node.js from https://nodejs.org — npx and npm come with it.",
    "npm": "Install Node.js from https://nodejs.org — npx and npm come with it.",
    "node": "Install Node.js from https://nodejs.org.",
    "uvx": "Install uv from https://docs.astral.sh/uv/ — uvx comes with it.",
    "uv": "Install uv from https://docs.astral.sh/uv/.",
    "pipx": "Install pipx from https://pipx.pypa.io.",
    "python": "Install Python 3.11 or newer from https://www.python.org.",
}


def _missing_program_words(head: str) -> str:
    """Words for a program that is not on this machine, with where to get it."""
    base = os.path.basename(str(head)).lower()
    for suffix in (".cmd", ".exe", ".bat", ".ps1", ".com"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    hint = _MCP_INSTALL_HINTS.get(base)
    if hint:
        return f"{head} is not installed. {hint} Then test again."
    return (
        f"{head} is not installed. Check the name, or install the program "
        "and test again."
    )


class BridgeMcpMixin:
    """MCP server rows, on/off, remove, save, test and suggestions.

    Presentation modules reach configuration and the MCP client only
    through this mixin (the ``tui/`` never-imports-src.core rule).
    """

    @staticmethod
    def mcp_server_rows(
        workdir: Any = None, orchestrator: Any = None
    ) -> list[dict[str, Any]]:
        """One display row per configured server, in words.

        Merges the configuration with the live manager state.  The state
        is a phrase (``connected``, ``off``, ``sign-in needed``,
        ``error: <reason>``, ``not connected``), never a code.
        """
        servers = BridgeUiServicesMixin.list_mcp_servers(workdir)
        snapshot = BridgeUiServicesMixin._mcp_manager_status_snapshot(orchestrator)
        live: dict[str, dict[str, Any]] = {}
        if snapshot.get("available"):
            for item in snapshot.get("servers", []):
                if isinstance(item, dict):
                    live[str(item.get("name") or "")] = item
        rows: list[dict[str, Any]] = []
        for server in servers:
            if not isinstance(server, dict):
                continue
            name = str(server.get("name") or "?")
            enabled = bool(server.get("enabled", True))
            cmd = server.get("cmd") or []
            command = (
                " ".join(str(part) for part in cmd)
                if cmd
                else str(server.get("url") or "")
            )
            if not enabled:
                state, tools = "off", 0
            elif name in live:
                item = live[name]
                status = str(item.get("status") or "")
                if status == "connected":
                    state = "connected"
                elif status == "needs_auth":
                    state = "sign-in needed"
                elif status == "failed":
                    error = str(item.get("error") or "").strip()
                    state = f"error: {error}" if error else "error"
                else:
                    state = "not connected"
                try:
                    tools = int(item.get("tool_count") or 0)
                except (TypeError, ValueError):
                    tools = 0
            else:
                state, tools = "not connected", 0
            rows.append(
                {
                    "name": name,
                    "state": state,
                    "tools": tools,
                    "enabled": enabled,
                    "command": command,
                    "scope": str(server.get("scope") or "workspace"),
                    "entry": dict(server),
                }
            )
        return rows

    @staticmethod
    def mcp_set_enabled(name: str, enabled: bool, workdir: Any = None) -> bool:
        """Turn one configured server on or off; False when not found."""
        try:
            return bool(
                _config_loader().set_mcp_server_enabled(name, enabled, workdir=workdir)
            )
        except Exception:
            return False

    @staticmethod
    def mcp_remove_server(name: str, workdir: Any = None) -> bool:
        """Remove one configured server; False when not found."""
        try:
            return bool(_config_loader().remove_mcp_server(name, workdir=workdir))
        except Exception:
            return False

    @staticmethod
    def mcp_save_server(
        name: str, entry: dict[str, Any], workdir: Any = None
    ) -> Path:
        """Save one server entry; the entry's scope decides where."""
        scope = str(entry.get("scope") or "workspace")
        clean = dict(entry)
        clean["name"] = str(name)
        return Path(
            _config_loader().upsert_mcp_server(
                str(name), clean, scope=scope, workdir=workdir
            )
        )

    @staticmethod
    def mcp_presets() -> list[dict[str, Any]]:
        """Catalog suggestions that are concrete servers (no aliases)."""
        try:
            mod = _load_backend_module(
                "src.cli.mcp_presets", "src/cli/mcp_presets.py"
            )
            catalog = mod.load_catalog()
        except Exception:
            return []
        out: list[dict[str, Any]] = []
        presets = catalog.get("presets") if isinstance(catalog, dict) else None
        if not isinstance(presets, dict):
            return []
        for name, preset in presets.items():
            if not isinstance(preset, dict):
                continue
            entry = preset.get("entry")
            if isinstance(entry, dict) and (entry.get("cmd") or entry.get("url")):
                out.append(
                    {
                        "name": str(name),
                        "description": str(preset.get("description") or ""),
                        "entry": dict(entry),
                    }
                )
        return out

    @staticmethod
    def mcp_test_entry(name: str, entry: dict[str, Any]) -> dict[str, Any]:
        """Test one server without saving it; words, never codes.

        Mirrors the CLI probe (connect, list tools, disconnect) and
        returns ``{"ok": bool, "words": str, "tools": list[str]}``.
        """
        clean = dict(entry) if isinstance(entry, dict) else {}
        cmd = clean.get("cmd") or []
        if isinstance(cmd, str):
            cmd = [cmd]
        cmd = [str(part) for part in cmd]
        url = str(clean.get("url") or "") or None
        if not cmd and not url:
            return {
                "ok": False,
                "words": (
                    f"'{name}' has no command and no address. Type one in "
                    "the add form, or fix its configuration."
                ),
                "tools": [],
            }
        try:
            client_module = _load_backend_module(
                "src.core.mcp.mcp_client", "src/core/mcp/mcp_client.py"
            )
        except Exception as exc:
            detail = _redact_status_error(exc) or type(exc).__name__
            return {
                "ok": False,
                "words": f"The MCP client could not be loaded: {detail}. Try again.",
                "tools": [],
            }

        async def probe() -> list[Any]:
            client = client_module.create_mcp_client(
                str(name),
                cmd=cmd or None,
                url=url,
                headers=clean.get("headers") or None,
                env=clean.get("env") or None,
                transport=clean.get("transport") or None,
            )
            await asyncio.wait_for(client.connect(), timeout=_MCP_TEST_TIMEOUT)
            try:
                tools = await asyncio.wait_for(
                    client.list_tools(), timeout=_MCP_TEST_TIMEOUT
                )
            finally:
                try:
                    await asyncio.wait_for(client.disconnect(), timeout=5.0)
                except Exception:
                    pass
            return list(tools or [])

        try:
            tools = asyncio.run(probe())
        except FileNotFoundError:
            program = cmd[0] if cmd else (url or name)
            return {
                "ok": False,
                "words": _missing_program_words(program),
                "tools": [],
            }
        except asyncio.TimeoutError:
            return {
                "ok": False,
                "words": (
                    f"'{name}' did not answer within {int(_MCP_TEST_TIMEOUT)} "
                    "seconds. Check the command and test again."
                ),
                "tools": [],
            }
        except Exception as exc:
            detail = _redact_status_error(exc) or type(exc).__name__
            return {
                "ok": False,
                "words": (
                    f"'{name}' did not start: {detail}. "
                    "Check the command and test again."
                ),
                "tools": [],
            }

        names = [str(getattr(tool, "name", "") or "") for tool in tools]
        names = [tool_name for tool_name in names if tool_name]
        if names:
            shown = ", ".join(names[:8])
            extra = f" And {len(names) - 8} more." if len(names) > 8 else ""
            plural = "s" if len(names) != 1 else ""
            words = f"Connected. The server has {len(names)} tool{plural}: {shown}.{extra}"
        else:
            words = "Connected. The server has no tools."
        return {"ok": True, "words": words, "tools": names}

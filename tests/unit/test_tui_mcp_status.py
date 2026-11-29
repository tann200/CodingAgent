"""Offline unit tests for TUI-side MCP status consistency (Phase 3)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tui.tui_src.ui._bridge_tools import BridgeToolsMixin
from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin
from tui.tui_src.ui._slash_session_commands_mixin import _SlashSessionCommandsMixin
from tui.tui_src.ui.bus import McpServerStatusEvent


class _State:
    """Minimal stand-in for the manager's typed McpServerState."""

    def __init__(
        self,
        *,
        connected: bool = False,
        needs_auth: bool = False,
        tool_count: int = 0,
        last_error: str = "",
    ) -> None:
        self.connected = connected
        self.needs_auth = needs_auth
        self.tool_count = tool_count
        self.last_error = last_error

    @property
    def status(self) -> str:
        if self.connected:
            return "connected"
        if self.needs_auth:
            return "needs_auth"
        if self.last_error:
            return "failed"
        return "disconnected"


class _Manager:
    def __init__(self, states=None, clients=None) -> None:
        self._states = states or {}
        self._clients = clients or {}


class _StubBridge(BridgeUiServicesMixin):
    def __init__(self, orchestrator) -> None:  # type: ignore[no-untyped-def]
        self._orchestrator = orchestrator


class _Bridge(BridgeToolsMixin):
    def __init__(self) -> None:
        self.posted: list = []

    def _post(self, event) -> None:  # type: ignore[no-untyped-def]
        self.posted.append(event)


class _App(_SlashSessionCommandsMixin):  # type: ignore[misc]
    def __init__(self, bridge) -> None:  # type: ignore[no-untyped-def]
        self._bridge = bridge
        self.mounted: list = []
        self.notifications: list = []

    def query_one(self, selector, widget_type):  # type: ignore[no-untyped-def]
        chip = MagicMock()
        chip.render.return_value = "mcp chip"
        return chip

    async def _mount_chat_widget(self, widget) -> None:  # type: ignore[no-untyped-def]
        self.mounted.append(widget)

    def notify(self, message, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.notifications.append(message)


def _text(app: _App) -> str:
    return "\n".join(str(widget.render()) for widget in app.mounted)


# ── Goal 1: manager-backed snapshot ─────────────────────────────────────────


def test_manager_status_reads_states() -> None:
    manager = _Manager(
        states={
            "alpha": _State(connected=True, tool_count=3),
            "beta": _State(needs_auth=True, last_error="unauthorized"),
            "gamma": _State(last_error="connection refused"),
        },
        clients={"alpha": object(), "beta": object(), "gamma": object()},
    )
    snap = BridgeUiServicesMixin.mcp_manager_status(
        SimpleNamespace(mcp_manager=manager)
    )

    assert snap["available"] is True
    assert snap["running"] is True
    by_name = {entry["name"]: entry for entry in snap["servers"]}
    assert by_name["alpha"] == {
        "name": "alpha",
        "status": "connected",
        "connected": True,
        "needs_auth": False,
        "tool_count": 3,
        "error": "",
    }
    assert by_name["beta"]["status"] == "needs_auth"
    assert by_name["beta"]["needs_auth"] is True
    assert by_name["gamma"]["status"] == "failed"
    assert by_name["gamma"]["connected"] is False


def test_manager_status_supports_private_manager_attribute() -> None:
    manager = _Manager(states={"only": _State(connected=True)})
    snap = BridgeUiServicesMixin.mcp_manager_status(
        SimpleNamespace(_mcp_manager=manager)
    )
    assert snap["available"] is True
    assert snap["running"] is True
    assert snap["servers"][0]["name"] == "only"


def test_manager_status_without_manager_is_unavailable() -> None:
    for orch in (None, SimpleNamespace(), SimpleNamespace(mcp_manager=None)):
        snap = BridgeUiServicesMixin.mcp_manager_status(orch)
        assert snap == {"available": False, "running": False, "servers": []}


def test_manager_status_never_exposes_secret_values() -> None:
    secret = "supersecretvalue123456"
    manager = _Manager(
        states={
            "srv": _State(
                connected=False, last_error=f"auth failed API_KEY={secret}"
            )
        },
        clients={
            "srv": SimpleNamespace(
                headers={"Authorization": f"Bearer {secret}"},
                env={"TOKEN": secret},
            )
        },
    )
    snap = BridgeUiServicesMixin.mcp_manager_status(
        SimpleNamespace(mcp_manager=manager)
    )
    rendered = repr(snap)

    assert secret not in rendered
    assert "Authorization" not in rendered
    assert "TOKEN" not in rendered
    assert secret not in snap["servers"][0]["error"]
    assert "REDACTED" in snap["servers"][0]["error"]


def test_manager_status_prefers_public_status_snapshot() -> None:
    secret = "anothersecretvalue123"
    snapshot = {
        "available": True,
        "running": True,
        "count": 1,
        "server_names": ["public"],
        "has_error": False,
        "client_count": 1,
        "servers": [
            {
                "name": "public",
                "status": "connected",
                "connected": True,
                "needs_auth": False,
                "tool_count": 7,
                "error": f"token={secret}",
            }
        ],
    }
    manager = MagicMock()
    manager.status_snapshot.return_value = snapshot
    # Deliberately poison private state: the public method must win.
    manager._states = {"private": _State()}
    manager._clients = {}

    snap = BridgeUiServicesMixin.mcp_manager_status(
        SimpleNamespace(mcp_manager=manager)
    )

    manager.status_snapshot.assert_called_once_with()
    assert set(snap) == {"available", "running", "servers"}
    assert snap["available"] is True
    assert snap["running"] is True
    assert [item["name"] for item in snap["servers"]] == ["public"]
    assert snap["servers"][0]["tool_count"] == 7
    assert secret not in repr(snap)
    assert "REDACTED" in snap["servers"][0]["error"]


def test_bridge_instance_accessor_reads_own_orchestrator() -> None:
    manager = _Manager(states={"inst": _State(connected=True)})
    bridge = _StubBridge(SimpleNamespace(mcp_manager=manager))
    snap = bridge.mcp_manager_status()

    assert snap["available"] is True
    assert snap["servers"][0]["name"] == "inst"


# ── Goal 2: /mcp status live vs config-only rendering ────────────────────────


def test_slash_mcp_status_uses_manager_snapshot_by_default() -> None:
    manager = _Manager(states={"alpha": _State(connected=True, tool_count=2)})
    bridge = _StubBridge(SimpleNamespace(mcp_manager=manager))
    app = _App(bridge)

    asyncio.run(app._slash_mcp("status"))

    text = _text(app)
    assert "MCP server status (live)" in text
    assert "alpha" in text
    assert "connected" in text
    assert "tools: 2" in text
    assert "configuration only" not in text


def test_slash_mcp_status_config_fallback_without_manager() -> None:
    configured = [{"name": "from_config", "cmd": ["server", "--flag"], "auto_register_tools": True}]
    app = _App(_StubBridge(None))
    with patch.object(
        BridgeUiServicesMixin,
        "list_mcp_servers",
        staticmethod(lambda workdir=None: configured),
    ):
        asyncio.run(app._slash_mcp("status"))

    text = _text(app)
    assert "configuration only" in text
    assert "from_config" in text
    assert "server --flag" in text


def test_slash_mcp_status_explicit_live_flag_without_manager() -> None:
    app = _App(_StubBridge(None))
    asyncio.run(app._slash_mcp("status --live"))

    text = _text(app)
    assert "MCP server status (live)" in text
    assert "No live MCP server state available" in text
    assert "configuration only" not in text


# ── Goal 3: rich servers payload survives the bridge ─────────────────────────


def test_bridge_preserves_servers_payload_on_mcp_event() -> None:
    servers = {
        "alpha": {
            "status": "connected",
            "connected": True,
            "needs_auth": False,
            "tool_count": 4,
            "error": "",
        }
    }
    bridge = _Bridge()
    bridge._on_mcp_server_status(
        {
            "running": True,
            "count": 1,
            "server_names": ["alpha"],
            "has_error": False,
            "servers": servers,
        }
    )

    assert len(bridge.posted) == 1
    event = bridge.posted[0]
    assert isinstance(event, McpServerStatusEvent)
    assert event.servers == servers
    assert event.running is True
    assert event.count == 1
    assert event.server_names == ["alpha"]
    assert event.has_error is False


def test_mcp_event_without_servers_keeps_existing_fields() -> None:
    event = McpServerStatusEvent(
        running=True, count=2, server_names=["a", "b"], has_error=True
    )
    assert event.servers is None
    assert event.running is True
    assert event.count == 2
    assert event.server_names == ["a", "b"]
    assert event.has_error is True

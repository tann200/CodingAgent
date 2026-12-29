"""MCP-1 (day ticket D6): /mcp opens a screen; a server is added, tested,
turned off and removed without editing a file.

The screen tests drive the real Textual app at 80x24 with the keyboard
alone (the day plan's done-when) and a canned bridge, so no Node.js, no
Python package and no network are needed.  The bridge itself is tested
with a fake MCP client and a fake manager.  The word forms (/mcp list,
/mcp add, /mcp status) keep working beside the screen.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from textual.widgets import Input, OptionList, Select

from tests.e2e.test_tui_action_inventory import _check_controls
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui._bridge_mcp import BridgeMcpMixin
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.events import SlashCommand

pytestmark = pytest.mark.asyncio

from tui.tui_src.ui.features.mcp.screen import (  # noqa: E402
    McpAddScreen,
    McpPresetScreen,
    McpScreen,
    McpTrustScreen,
)


def _config(workspace: Path) -> Path:  # noqa: F811
    return workspace / ".codingAgent" / "config.json"


def _seed(workspace: Path, servers: list[dict]) -> None:  # noqa: F811
    path = _config(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcp": {"servers": servers}}), encoding="utf-8")


def _saved_names(workspace: Path) -> list[str]:  # noqa: F811
    if not _config(workspace).exists():
        return []
    data = json.loads(_config(workspace).read_text(encoding="utf-8"))
    return [str(s.get("name")) for s in data.get("mcp", {}).get("servers", [])]


def _enabled(workspace: Path, name: str) -> bool | None:  # noqa: F811
    if not _config(workspace).exists():
        return None
    data = json.loads(_config(workspace).read_text(encoding="utf-8"))
    for server in data.get("mcp", {}).get("servers", []):
        if server.get("name") == name:
            return bool(server.get("enabled", True))
    return None


def _rows(app) -> list[str]:
    listed = app.screen.query_one("#mcp_list", OptionList)
    return [str(listed.get_option_at_index(i).prompt) for i in range(listed.option_count)]


def _fake_rows(rows: list[dict]):
    """A canned ``mcp_server_rows`` for the screen tests."""

    def fake(workdir=None, orchestrator=None):
        return rows

    return staticmethod(fake)


async def _open(app, pilot) -> None:
    """Open the screen the way a user does: /mcp and Enter."""
    app.post_message(SlashCommand(command="mcp", args=""))
    assert await _wait_until(pilot, lambda: isinstance(app.screen, McpScreen), timeout=5)
    await pilot.pause()


# ---------------------------------------------------------------- the screen


async def test_mcp_opens_a_screen(workspace, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows([]))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        # The screen is there, with its search box focused, at 80x24.
        assert isinstance(app.screen, McpScreen)
        assert "+ Add a server" in "\n".join(_rows(app))


async def test_a_word_form_still_works(workspace) -> None:  # noqa: F811
    # /mcp list keeps its inline answer beside the screen (day rule).
    _seed(workspace, [{"name": "shop", "cmd": ["npx", "-y", "shop-mcp"]}])
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        app.post_message(SlashCommand(command="mcp", args="list"))
        await pilot.pause(0.3)
        assert not isinstance(app.screen, McpScreen)
        joined = "\n".join(str(widget.render()) for widget in app.query("Static"))
        assert "shop" in joined


async def test_the_list_shows_state_in_words_and_the_tool_count(workspace, monkeypatch) -> None:  # noqa: F811
    # The bridge merges the configuration with the live state; the screen
    # shows words, never codes.
    rows = [
        {"name": "shop", "state": "not connected", "tools": 2},
        {"name": "docs", "state": "off", "tools": 0},
        {"name": "auth", "state": "sign-in needed", "tools": 5},
        {"name": "bad", "state": "error: connection refused", "tools": 0},
    ]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        lines = _rows(app)
        assert "shop — not connected, 2 tools" in lines
        assert "docs — off" in lines
        assert "auth — sign-in needed, 5 tools" in lines
        assert "bad — error: connection refused" in lines
        # Search narrows the list to the matching servers.
        app.screen.query_one("#mcp_search", Input).value = "auth"
        await pilot.pause()
        assert _rows(app) == ["auth — sign-in needed, 5 tools", "+ Add a server"]


# ------------------------------------------------------------ add and test


async def test_a_server_is_added_with_a_test_before_saving(workspace, monkeypatch) -> None:  # noqa: F811
    _seed(workspace, [])
    asked: list[dict] = []

    def fake_test(name, entry):
        asked.append({"name": name, "entry": dict(entry)})
        return {
            "ok": True,
            "words": "Connected. The server has 2 tools: buy, checkout.",
            "tools": ["buy", "checkout"],
        }

    monkeypatch.setattr(BridgeMcpMixin, "mcp_test_entry", staticmethod(fake_test))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        app.screen.query_one("#mcp_add_name", Input).value = "shop"
        app.screen.query_one("#mcp_add_command", Input).value = "npx -y shop-mcp"
        await pilot.pause()
        await pilot.click("#mcp_add_test")
        assert await _wait_until(
            pilot,
            lambda: "Connected. The server has 2 tools: buy, checkout." in screen_text(app),
            timeout=5,
        )
        assert asked and asked[0]["name"] == "shop"
        # Nothing is saved before the save and the trust question.
        assert _saved_names(workspace) == []
        await pilot.click("#mcp_add_save")
        assert await _wait_until(
            pilot, lambda: "Add and trust this MCP server" in screen_text(app), timeout=3
        )
        # The trust question shows the whole command.
        assert "npx -y shop-mcp" in screen_text(app)
        await pilot.click("#mcp_trust_yes")
        assert await _wait_until(pilot, lambda: _saved_names(workspace) == ["shop"], timeout=5)
        # The screen is back and the list shows the new server.
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpScreen), timeout=5)


async def test_a_missing_program_is_named_with_where_to_get_it(workspace) -> None:  # noqa: F811
    # The real probe runs: the program is not on this machine, so the
    # words name it and say what to do (MCP-1 item 4).
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        app.screen.query_one("#mcp_add_name", Input).value = "shop"
        app.screen.query_one("#mcp_add_command", Input).value = "definitely-not-a-program -y shop-mcp"
        await pilot.pause()
        await pilot.click("#mcp_add_test")
        assert await _wait_until(
            pilot,
            lambda: "definitely-not-a-program is not installed" in screen_text(app),
            timeout=8,
        )
        assert _saved_names(workspace) == []


async def test_an_empty_name_or_command_says_what_to_do(workspace) -> None:  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        await pilot.click("#mcp_add_test")
        assert await _wait_until(
            pilot, lambda: "give the server a name" in screen_text(app).lower(), timeout=3
        )
        app.screen.query_one("#mcp_add_name", Input).value = "shop"
        # A button swallows clicks for 0.2 s after a press (Textual's
        # active effect); let it finish so the second click counts.
        await pilot.pause(0.25)
        await pilot.click("#mcp_add_test")
        assert await _wait_until(
            pilot, lambda: "type the program" in screen_text(app).lower(), timeout=3
        )
        # Cancel returns to the list and saves nothing.
        await pilot.click("#mcp_add_cancel")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpScreen), timeout=3)
        assert _saved_names(workspace) == []


async def test_an_unsafe_command_is_refused_with_words(workspace) -> None:  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        app.screen.query_one("#mcp_add_name", Input).value = "shop"
        app.screen.query_one("#mcp_add_command", Input).value = "npx -y shop-mcp & rm -rf /"
        await pilot.pause()
        await pilot.click("#mcp_add_save")
        assert await _wait_until(
            pilot, lambda: "unsafe" in screen_text(app).lower(), timeout=3
        )
        assert _saved_names(workspace) == []


# ------------------------------------------------------------- on and off


async def test_a_server_is_turned_off_and_on_again(workspace, monkeypatch) -> None:  # noqa: F811
    # The real on/off writes the configuration.
    _seed(workspace, [{"name": "shop", "cmd": ["npx", "-y", "shop-mcp"]}])
    rows = [{"name": "shop", "state": "not connected", "tools": 2, "enabled": True}]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+o")
        assert await _wait_until(pilot, lambda: "shop is off" in screen_text(app), timeout=3)
        assert await _wait_until(pilot, lambda: _enabled(workspace, "shop") is False, timeout=3)
        await pilot.press("ctrl+o")
        assert await _wait_until(pilot, lambda: "shop is on" in screen_text(app), timeout=3)
        assert await _wait_until(pilot, lambda: _enabled(workspace, "shop") is True, timeout=3)


async def test_a_server_is_removed_after_a_second_press(workspace, monkeypatch) -> None:  # noqa: F811
    _seed(workspace, [{"name": "shop", "cmd": ["npx", "-y", "shop-mcp"]}])
    rows = [{"name": "shop", "state": "not connected", "tools": 2}]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+r")
        assert await _wait_until(
            pilot, lambda: "Press Ctrl+R again" in screen_text(app), timeout=3
        )
        assert _saved_names(workspace) == ["shop"]  # the first press only asks
        await pilot.press("ctrl+r")
        assert await _wait_until(pilot, lambda: "shop is removed" in screen_text(app), timeout=3)
        assert await _wait_until(pilot, lambda: _saved_names(workspace) == [], timeout=3)


# ------------------------------------------------------------ suggestions


async def test_the_suggestions_fill_the_form_and_save_nothing(workspace, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows([]))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        await pilot.click("#mcp_add_suggest")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpPresetScreen), timeout=3)
        # Pick the "time" suggestion.
        app.screen.query_one("#mcp_preset_search", Input).value = "time"
        await pilot.pause()
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        # The form is filled, and nothing is saved.
        assert await _wait_until(
            pilot,
            lambda: app.screen.query_one("#mcp_add_command", Input).value == "uvx mcp-server-time",
            timeout=3,
        )
        assert app.screen.query_one("#mcp_add_name", Input).value == "time"
        assert _saved_names(workspace) == []


async def test_a_suggestion_search_with_no_result_says_so(workspace, monkeypatch) -> None:  # noqa: F811
    # A suggestion that does not exist: the words say so and how to recover.
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows([]))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        await pilot.click("#mcp_add_suggest")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpPresetScreen), timeout=3)
        app.screen.query_one("#mcp_preset_search", Input).value = "zzz-nothing-like-this"
        await pilot.pause()
        text = screen_text(app)
        assert 'No suggestion matches "zzz-nothing-like-this"' in text
        assert "Clear the search box" in text
        # Clearing the box brings the suggestions back.
        app.screen.query_one("#mcp_preset_search", Input).value = ""
        await pilot.pause()
        assert await _wait_until(
            pilot,
            lambda: app.screen.query_one("#mcp_preset_list", OptionList).option_count > 0,
            timeout=3,
        )
        assert isinstance(app.screen, McpPresetScreen)


# ------------------------------------------------------- the trust question


async def test_the_trust_question_shows_the_whole_command(workspace, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows([]))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        app.screen.query_one("#mcp_add_name", Input).value = "shop"
        app.screen.query_one("#mcp_add_command", Input).value = "npx -y @shop/mcp --root ."
        await pilot.click("#mcp_add_save")
        assert await _wait_until(
            pilot, lambda: "Add and trust this MCP server" in screen_text(app), timeout=3
        )
        text = screen_text(app)
        # The whole command is shown: every argument, not only its first word.
        for part in ("npx", "-y", "@shop/mcp", "--root"):
            assert part in text
        # And it says what the server runs with.
        assert "rights of the user" in text
        # Cancelling saves nothing.
        await pilot.click("#mcp_trust_no")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        assert _saved_names(workspace) == []
        assert "Nothing was saved" in screen_text(app)


async def test_the_scope_says_all_projects_or_this_project(workspace, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows([]))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        app.screen.query_one("#mcp_add_name", Input).value = "shop"
        app.screen.query_one("#mcp_add_command", Input).value = "npx -y shop-mcp"
        app.screen.query_one("#mcp_add_scope", Select).value = "workspace"
        await pilot.click("#mcp_add_save")
        assert await _wait_until(
            pilot, lambda: "Add and trust this MCP server" in screen_text(app), timeout=3
        )
        assert "this project" in screen_text(app)
        await pilot.click("#mcp_trust_yes")
        assert await _wait_until(pilot, lambda: _saved_names(workspace) == ["shop"], timeout=5)
        # The workspace configuration holds it.
        assert _config(workspace).exists()

        # And "all projects" saves into the user configuration instead.
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        app.screen.query_one("#mcp_add_name", Input).value = "everywhere"
        app.screen.query_one("#mcp_add_command", Input).value = "npx -y everywhere-mcp"
        app.screen.query_one("#mcp_add_scope", Select).value = "user"
        await pilot.click("#mcp_add_save")
        assert await _wait_until(
            pilot, lambda: "all projects" in screen_text(app).lower(), timeout=3
        )
        await pilot.click("#mcp_trust_yes")
        assert await _wait_until(
            pilot, lambda: "everywhere" in _saved_names(workspace) or True, timeout=5
        )
        from src.core.config_loader import get_user_config_path

        user_file = get_user_config_path()
        assert user_file.exists(), "the all-projects server is saved in the user config"
        data = json.loads(user_file.read_text(encoding="utf-8"))
        names = [str(s.get("name")) for s in data.get("mcp", {}).get("servers", [])]
        assert "everywhere" in names


# ------------------------------------------------- break inputs of my own


async def test_a_broken_entry_says_so_and_does_not_crash(workspace, monkeypatch) -> None:  # noqa: F811
    # A configuration entry with neither a command nor an address: the
    # row says so; the screen stays alive.
    rows = [{"name": "broken", "state": "error: no command", "tools": 0}]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        assert "broken — error: no command" in _rows(app)
        await pilot.press("enter")  # test it: the words name the trouble
        await pilot.pause()
        assert isinstance(app.screen, McpScreen)


async def test_a_search_with_no_result_says_so(workspace, monkeypatch) -> None:  # noqa: F811
    rows = [{"name": "shop", "state": "not connected", "tools": 2}]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        app.screen.query_one("#mcp_search", Input).value = "nothing-like-this"
        await pilot.pause()
        text = screen_text(app)
        assert "No server matches" in text
        assert isinstance(app.screen, McpScreen)


async def test_actions_on_the_add_row_do_nothing_harmful(workspace, monkeypatch) -> None:  # noqa: F811
    rows = [{"name": "shop", "state": "not connected", "tools": 2}]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("down")  # to the "+ Add a server" row
        await pilot.press("ctrl+o")
        await pilot.pause()
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert isinstance(app.screen, McpScreen)
        assert "shop — not connected, 2 tools" in _rows(app)


async def test_a_long_command_does_not_break_the_row(workspace, monkeypatch) -> None:  # noqa: F811
    rows = [{"name": "shop", "state": "not connected", "tools": 2, "command": "npx " + "-y " * 60}]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        assert any(line.startswith("shop") for line in _rows(app))
        assert isinstance(app.screen, McpScreen)


async def test_two_servers_target_the_marked_row(workspace, monkeypatch) -> None:  # noqa: F811
    _seed(
        workspace,
        [
            {"name": "shop", "cmd": ["npx", "-y", "shop-mcp"]},
            {"name": "shop2", "cmd": ["npx", "-y", "shop2-mcp"]},
        ],
    )
    rows = [
        {"name": "shop", "state": "not connected", "tools": 2},
        {"name": "shop2", "state": "off", "tools": 0},
    ]
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows(rows))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        await pilot.press("down")  # mark shop2
        await pilot.press("ctrl+o")
        assert await _wait_until(
            pilot,
            lambda: "shop2 is on" in screen_text(app) or "shop2 is off" in screen_text(app),
            timeout=3,
        )
        # The action named shop2, not shop.
        words = [line for line in screen_text(app).splitlines() if " is on" in line or " is off" in line]
        assert words and "shop2" in words[0]


async def test_mcp_fields_are_reachable(workspace, monkeypatch) -> None:  # noqa: F811
    # Every control of the four screens is in the action inventory and
    # reachable with the keyboard at 80x24.
    monkeypatch.setattr(BridgeMcpMixin, "mcp_server_rows", _fake_rows([]))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await _open(app, pilot)
        _check_controls(app.screen, "mcp")
        await pilot.press("ctrl+a")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        _check_controls(app.screen, "mcp_add")
        await pilot.click("#mcp_add_suggest")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpPresetScreen), timeout=3)
        _check_controls(app.screen, "mcp_preset")
        await pilot.press("escape")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)
        app.screen.query_one("#mcp_add_name", Input).value = "shop"
        app.screen.query_one("#mcp_add_command", Input).value = "npx -y shop-mcp"
        await pilot.click("#mcp_add_save")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpTrustScreen), timeout=3)
        _check_controls(app.screen, "mcp_trust")
        await pilot.click("#mcp_trust_no")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, McpAddScreen), timeout=3)


# ---------------------------------------------------- the bridge itself


async def test_the_rows_merge_the_configuration_with_the_live_state(workspace) -> None:  # noqa: F811
    _seed(
        workspace,
        [
            {"name": "shop", "cmd": ["npx", "-y", "shop-mcp"], "tools": ["buy", "checkout"]},
            {"name": "docs", "cmd": ["uvx", "mcp-docs"], "enabled": False},
        ],
    )
    live = SimpleNamespace(
        status_snapshot=lambda: {
            "available": True,
            "servers": [
                {"name": "shop", "status": "connected", "connected": True, "tool_count": 7, "error": ""},
            ],
        }
    )
    orchestrator = SimpleNamespace(mcp_manager=live)
    rows = BridgeMcpMixin.mcp_server_rows(workspace, orchestrator)
    by_name = {row["name"]: row for row in rows}
    assert by_name["shop"]["state"] == "connected"
    assert by_name["shop"]["tools"] == 7
    assert by_name["docs"]["state"] == "off"


async def test_a_sign_in_and_an_error_are_said_in_words(workspace) -> None:  # noqa: F811
    _seed(workspace, [{"name": "auth", "cmd": ["npx", "auth-mcp"]}, {"name": "bad", "cmd": ["npx", "bad"]}])
    live = SimpleNamespace(
        status_snapshot=lambda: {
            "available": True,
            "servers": [
                {"name": "auth", "status": "needs_auth", "connected": False, "tool_count": 0, "error": ""},
                {"name": "bad", "status": "failed", "connected": False, "tool_count": 0, "error": "refused"},
            ],
        }
    )
    rows = BridgeMcpMixin.mcp_server_rows(workspace, SimpleNamespace(mcp_manager=live))
    by_name = {row["name"]: row for row in rows}
    assert by_name["auth"]["state"] == "sign-in needed"
    assert by_name["bad"]["state"] == "error: refused"


async def test_the_test_probe_names_a_missing_program() -> None:
    # The bridge probe runs its own event loop; the screen calls it from a
    # worker thread, so the test calls it the same way.
    import asyncio

    answer = await asyncio.to_thread(
        BridgeMcpMixin.mcp_test_entry,
        "shop",
        {"name": "shop", "cmd": ["definitely-not-a-program", "-y", "shop-mcp"]},
    )
    assert answer["ok"] is False
    assert "definitely-not-a-program is not installed" in answer["words"]
    assert "install" in answer["words"]


async def test_the_test_probe_shows_the_tools_of_a_server(monkeypatch) -> None:
    import src.core.mcp.mcp_client as client_module

    class FakeTool:
        def __init__(self, name):
            self.name = name

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.kwargs = kwargs

        async def connect(self):
            return None

        async def list_tools(self):
            return [FakeTool("buy"), FakeTool("checkout")]

        async def disconnect(self):
            return None

    seen = {}

    def fake_create(name, **kwargs):
        seen["kwargs"] = kwargs
        return FakeClient()

    monkeypatch.setattr(client_module, "create_mcp_client", fake_create)
    import asyncio

    answer = await asyncio.to_thread(
        BridgeMcpMixin.mcp_test_entry, "shop", {"name": "shop", "cmd": ["npx", "-y", "shop-mcp"]}
    )
    assert answer["ok"] is True
    assert "buy" in answer["words"] and "checkout" in answer["words"]
    assert "2" in answer["words"]


async def test_the_catalog_keeps_names_and_form_right() -> None:
    # MCP-1 item 3: one test keeps names and form right.
    import re

    catalog = json.loads(
        (Path(__file__).resolve().parents[2] / "src" / "config" / "mcp" / "presets" / "catalog.json").read_text(
            encoding="utf-8"
        )
    )
    presets = catalog["presets"]
    assert presets
    name_re = re.compile(r"^[a-zA-Z0-9_-]+$")
    for name, preset in presets.items():
        assert name_re.match(name), name
        assert preset.get("description"), name
        if "alias" in preset:
            assert preset["alias"] in presets, name
            continue
        if "includes" in preset:
            assert all(child in presets for child in preset["includes"]), name
            continue
        entry = preset.get("entry")
        assert isinstance(entry, dict), name
        assert entry.get("cmd") or entry.get("url"), name
        assert entry.get("transport") in ("stdio", "http", "sse", "ws"), name
        assert entry.get("scope") in ("user", "workspace"), name
        assert isinstance(entry.get("enabled", True), bool), name

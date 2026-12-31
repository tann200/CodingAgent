"""DP-13c: navigate real menus without losing drafts or dispatching twice."""

import pytest
from textual.command import CommandPalette
from textual.widgets import OptionList

from src.core.session_snapshot import StoredSession, save_session
from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _isolate_tui_env, _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, visible_text
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.events import SlashCommand
from tui.tui_src.ui.start_view import show_start_view

pytestmark = pytest.mark.asyncio


@pytest.fixture
def app(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    for key in ("HOME", "USERPROFILE", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(home))
    _isolate_tui_env(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    return AgentApp(working_dir=repo, trusted=True)


async def start_draft(app, pilot):
    assert await pilot.click("#user_input")
    await pilot.press(*"draft", "left")
    return app.query_one("#user_input")


async def check_return(app, pilot, area):
    assert app.focused is area
    assert area.text == "draft"
    await pilot.press("x")
    assert area.text == "drafxt"
    assert not app._bridge.history
    assert not app.query(".user_msg")


@pytest.mark.parametrize("key", ["ctrl+p", "ctrl+o", "ctrl+s", "ctrl+r"])
async def test_modal_escape_restores_draft_and_cursor(app, key):
    async with app.run_test(size=(135, 48)) as pilot:
        area = await start_draft(app, pilot)
        main = app.screen
        for _ in range(2):
            await pilot.press(key)
            assert app.screen is not main
            if key == "ctrl+r":
                assert app.focused is app.screen.query_one("#sessions_search")
                await pilot.press(*"frnd")
                assert "No sessions found" in visible_text(app)
                await pilot.press("down", "enter")
                assert app.screen.query_one("#sessions_search").value == "frnd"
            elif key == "ctrl+s":
                assert await pilot.click("#field_scroll_speed")
                await pilot.press("tab")
                assert app.focused is app.screen.query_one("#field_autonomous")
            else:
                assert isinstance(app.screen, CommandPalette)
                await pilot.press(*"zzzxzzy")
                assert await _wait_until(pilot, lambda: "No matches" in visible_text(app), timeout=3)
            await pilot.press("escape")
            assert app.screen is main
            assert app.focused is area
        await check_return(app, pilot, area)


async def test_palette_select_setup_by_mouse_then_cancel(app):
    async with app.run_test(size=(140, 50)) as pilot:
        area = await start_draft(app, pilot)
        await pilot.press("ctrl+o", *"setup")
        label = "Local Setup (/setup)"
        assert await _wait_until(pilot, lambda: label in screen_text(app), timeout=3)
        for y, row in enumerate(screen_text(app).splitlines()):
            if label in row:
                await pilot.click(offset=(row.index(label) + 2, y))
                break
        assert await _wait_until(pilot, lambda: "Guided Local Setup" in visible_text(app), timeout=3)
        await pilot.press("escape")
        await check_return(app, pilot, area)


async def test_palette_keyboard_selection_and_drawers(app):
    async with app.run_test(size=(140, 50)) as pilot:
        area = await start_draft(app, pilot)
        await pilot.press("ctrl+p", *"toggle")
        assert await _wait_until(pilot, lambda: "Toggle Console" in screen_text(app), timeout=3)
        options = app.screen.query_one(OptionList)
        assert options.highlighted == 0
        await pilot.press("down")
        assert options.highlighted == 1
        await pilot.press("up")
        assert options.highlighted == 0
        await pilot.press("escape")
        assert app.focused is area
        await pilot.press("ctrl+o", *"console")
        assert await _wait_until(pilot, lambda: "Toggle Console" in screen_text(app), timeout=3)
        await pilot.press("enter")
        assert app.query_one("#console_panel").display
        # A click before the console has its place hits something else.
        out = app.query_one("#console_output")
        assert await _wait_until(pilot, lambda: len(app.screen_stack) == 1 and out.region.height > 1, timeout=12)
        await pilot.click("#console_output", offset=(1, 1))
        # click->focus is processed asynchronously; an immediate assert can
        # race under load (flake observed in the full gate run).  The 3 s
        # window itself lost under full-suite load in the 2026-12-25 gate
        # (the async focus hop exceeded it); 12 s matches the widened
        # cold-start budget used in the sidebar/stream/user journeys and
        # only costs wall time when the hop is actually delayed.
        assert await _wait_until(
            pilot, lambda: app.focused is app.query_one("#console_output"), timeout=12
        )
        await pilot.press("ctrl+l")
        assert not app.query_one("#console_panel").display
        assert app.focused is area
        await pilot.press("f2")
        assert await _wait_until(pilot, lambda: bool(app.screen.query("#models_list")), timeout=5)
        await pilot.press("escape")
        await pilot.pause()
        await check_return(app, pilot, area)


async def test_nested_select_escape_and_sidebar_focus(app):
    async with app.run_test(size=(140, 50)) as pilot:
        area = await start_draft(app, pilot)
        show_start_view(app, False)  # the sidebar belongs to a conversation
        await pilot.press("ctrl+s")
        settings = app.screen
        await pilot.click("#field_theme", offset=(2, 1))
        await pilot.press("down", "escape")
        assert app.screen is settings
        assert not settings.query_one("#field_theme").expanded
        await pilot.press("escape")
        assert await _wait_until(pilot, lambda: app.focused is area, timeout=12)
        await pilot.click("#right_sidebar", offset=(2, 2))
        # Same async click->focus race as test_palette_keyboard_selection_and_drawers
        # (window widened 3 s -> 12 s in the same 2026-12-25 change; see there).
        assert await _wait_until(
            pilot, lambda: app.focused is app.query_one("#right_sidebar"), timeout=12
        )
        await pilot.resize_terminal(95, 36)
        assert await _wait_until(pilot, lambda: app.focused is area, timeout=12)
        await pilot.resize_terminal(140, 50)
        # A click needs the sidebar in its place, and the layout follows the resize later.
        sidebar = app.query_one("#right_sidebar")
        assert await _wait_until(
            pilot,
            lambda: sidebar.display and app.screen.get_widget_at(sidebar.region.x + 2, sidebar.region.y + 2)[0]
            in (sidebar, *sidebar.query("*")),
            timeout=12,
        )
        await pilot.click("#right_sidebar", offset=(2, 2))
        assert await _wait_until(pilot, lambda: app.focused is app.query_one("#right_sidebar"), timeout=12)
        await pilot.press("ctrl+b")
        assert not app.query_one("#right_sidebar").display
        assert await _wait_until(pilot, lambda: app.focused is area, timeout=12)
        await check_return(app, pilot, area)


async def test_unknown_tab_preserves_input_and_empty_timeline_dismisses(app):
    async with app.run_test(size=(80, 24)) as pilot:
        area = app.query_one("#user_input")
        await pilot.press("slash", *"timeline", "enter")
        assert "No messages found" in visible_text(app)
        await pilot.press("down", "enter")
        assert "No messages found" in visible_text(app)
        await pilot.press("escape")
        assert app.focused is area
        await pilot.press("slash", *"zzzz", "tab")
        assert area.text == "/zzzz"
        assert app.focused is area
        assert not app._bridge.history


def seed_sessions(app, count):
    for i in range(count):
        save_session(StoredSession(
            version=1, session_id=f"menu{i}", task_name=f"Journey {i:02d}",
            working_dir=str(app._bridge.working_dir), messages=[], message_count=0,
            turn_count=0, input_tokens=0, output_tokens=0, created_at="", timestamp=1000 + i,
        ))


async def test_session_arrows_move_one_row_and_search_resets(app):
    seed_sessions(app, 3)
    async with app.run_test(size=(130, 45)) as pilot:
        area = await start_draft(app, pilot)
        await pilot.press("ctrl+r")
        assert await _wait_until(pilot, lambda: "Journey 02" in visible_text(app), timeout=3)
        modal = app.screen
        await pilot.press("down")
        assert modal._selected == 1
        await pilot.press("down", "up")
        assert modal._selected == 1
        await pilot.press(*"journey", "space", "0", "1")
        assert modal._selected == 0
        assert "Journey 01" in visible_text(app) and "Journey 02" not in visible_text(app)
        await pilot.press("tab")
        assert app.focused is modal.query_one("#btn_session_resume")
        for name in ("fork", "revert", "delete", "new"):
            await pilot.press("tab")
            button = modal.query_one(f"#btn_session_{name}")
            assert app.focused is button
            assert modal.query_one("#sessions_dialog").region.contains_region(button.region)
        await pilot.press("escape")
        await check_return(app, pilot, area)


async def test_session_selection_stays_visible_beyond_first_page(app):
    seed_sessions(app, 23)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("ctrl+r")
        assert "Journey 22" in visible_text(app)
        await pilot.press(*(["down"] * 23))
        assert "Journey 00" in visible_text(app)
        assert app.screen.query_one("#btn_session_new").is_on_screen
        await pilot.resize_terminal(120, 40)
        assert "Journey 00" in visible_text(app)
        await pilot.press(*(["up"] * 23))
        assert "Start new session" in visible_text(app)


@pytest.mark.parametrize("selection", ["enter", "ctrl+n", "mouse"])
async def test_empty_session_new_dispatches_once(app, selection):
    events = []

    def observe(message):
        if isinstance(message, SlashCommand):
            events.append(message.command)

    async with app.run_test(size=(120, 40), message_hook=observe) as pilot:
        old = app._session_id
        assert app.focused is app.query_one("#user_input")
        await pilot.press("ctrl+r")
        assert "Start new session" in visible_text(app)
        if selection == "mouse":
            assert await pilot.click("#btn_session_new", offset=(2, 1))
        else:
            await pilot.press(selection)
        assert await _wait_until(pilot, lambda: app._session_id != old, timeout=3)
        assert events == ["new"]
        assert app.focused is app.query_one("#user_input")
        assert not app._bridge.history


async def test_help_aliases_and_unknown_submission(app, monkeypatch):
    calls = []
    _bind_scripted_llm(monkeypatch, app, ["Fallback handled."], on_call=calls.append)
    async with app.run_test(size=(150, 65)) as pilot:
        assert await pilot.click("#user_input")
        await pilot.press("slash", "h", "e", "tab", "enter")
        assert await _wait_until(pilot, lambda: "Available commands:" in visible_text(app), timeout=5)
        assert visible_text(app).count("Available commands:") == 1
        for count, alias in enumerate(("effort", "Thinking", "reasoning"), 1):
            await pilot.press("slash", *alias, "space", *"status", "enter")
            assert await _wait_until(pilot, lambda: visible_text(app).count("Reasoning effort:") >= count, timeout=5)  # noqa: B023
            assert visible_text(app).count("Reasoning effort:") == count
        assert not calls and not app._bridge.history
        await pilot.press("slash", *"NotKnown", "space", *"hello", "enter")
        assert await _wait_until(pilot, lambda: "Fallback handled." in screen_text(app), timeout=10)
        assert calls == [1]
        assert len(app.query(".user_msg")) == 1
        assert app._bridge.history[0] == ("user", "/NotKnown hello")
        assert app.focused is app.query_one("#user_input")
        await pilot.press("slash", *"timeline", "enter")
        assert "Session Timeline" in visible_text(app)
        await pilot.press(*"hello")
        assert "/NotKnown hello" in visible_text(app)
        assert "Fallback handled" not in visible_text(app)
        await pilot.press("enter")
        assert "Session Timeline" not in visible_text(app)
        assert await _wait_until(pilot, lambda: "timeline jump" in screen_text(app), timeout=3)
        assert len(app.query(".timeline_jump")) == 1
        assert "User: /NotKnown hello" in visible_text(app)
        assert app.focused is app.query_one("#user_input")
        assert calls == [1]

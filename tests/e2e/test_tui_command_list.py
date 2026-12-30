"""TUI-22: `/` shows the commands, and the list never takes a key while it is not on the screen."""
from __future__ import annotations

import pytest

from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp

pytestmark = pytest.mark.asyncio
SIZES = pytest.mark.parametrize("size", [(80, 24), (155, 60)])


@pytest.fixture
def app(workspace):  # noqa: F811
    return AgentApp(working_dir=workspace, trusted=True)


def the_list(app):
    return app.query_one("#file_picker")


@SIZES
async def test_choose_with_the_keys(app, size):
    async with app.run_test(size=size) as pilot:
        area = app.query_one("#user_input")
        await pilot.press("slash")
        await pilot.pause()
        assert the_list(app).display and the_list(app).region.height <= 10
        assert "show this list" in screen_text(app), "each command says what it does"
        assert area.region.bottom <= size[1]
        await pilot.press(*"st")
        await pilot.pause()
        assert "show agent/provider/model status" in screen_text(app) and "/help" not in the_list(app).render().plain
        await pilot.press("escape")
        await pilot.pause()
        assert not the_list(app).display and area.text == "/st"
        await pilot.press("backspace")
        await pilot.pause()
        assert the_list(app).display, "typing on brings it back"
        await pilot.press("down", "enter")
        await pilot.pause()
        assert area.text == app._palette_chosen and area.text != "/skills", "Enter takes the marked one"
        area.load_text("/model")
        await pilot.pause()
        await pilot.press("down", "tab")
        await pilot.pause()
        assert area.text == "/models"
        area.load_text("")
        await pilot.press("slash", "s", "tab", "tab")
        await pilot.pause()
        assert area.text == app._palette_chosen == "/security" and "/skills" in screen_text(app), "Tab goes on in the same list"


@SIZES
async def test_enter_after_a_whole_command_runs_it_at_once(app, size):
    async with app.run_test(size=size) as pilot:
        await pilot.press("slash", *"help", "enter")
        assert await _wait_until(pilot, lambda: len(app.query(".system_msg")) == 1, timeout=5)
        assert app.query_one("#user_input").text == "" and not the_list(app).display
        await pilot.press("slash", *"skill")  # `/skills` stands before it in the list
        await pilot.pause()
        assert app._palette_chosen == "/skill"


async def test_a_path_and_an_unknown_word_are_sent_and_catch_no_keys(app, monkeypatch):
    _bind_scripted_llm(monkeypatch, app, ["Read."] * 3)
    async with app.run_test(size=(80, 24)) as pilot:
        for count, text in enumerate(("/home/me/file", "/nothingknown"), 1):
            await pilot.press(*("slash" if letter == "/" else letter for letter in text))
            await pilot.pause()
            assert not the_list(app).display and not app._palette_active
            await pilot.press("enter")
            assert await _wait_until(
                pilot, lambda n=count: len(app._bridge.history) >= 2 * n and not app.agent_running, timeout=20
            )
            assert ("user", text) in app._bridge.history


async def test_going_back_through_earlier_prompts_is_not_stopped_by_the_list(app):
    async with app.run_test(size=(80, 24)) as pilot:
        area = app.query_one("#user_input")
        area._prompt_history = ["/status", "older prompt"]
        await pilot.press("up")
        await pilot.pause()
        assert area.text == "/status" and not the_list(app).display
        await pilot.press("up")
        await pilot.pause()
        assert area.text == "older prompt"

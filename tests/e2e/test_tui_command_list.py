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
        area.load_text("/sett")
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        assert area.text == "/settings"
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


async def test_second_names_take_no_line_but_work():
    from tui.tui_src.ui.components.chat_input import SECOND_NAMES, SLASH_COMMANDS, commands_for

    assert not SECOND_NAMES & set(commands_for("/")) and len(commands_for("/")) == len(SLASH_COMMANDS) - len(SECOND_NAMES)
    assert commands_for("/model") == ["/model"] and commands_for("/eff") == ["/effort"]
    assert commands_for("/skill") == ["/skills", "/skill"], "typed whole it is there"


@SIZES
async def test_ctrl_p_shows_our_commands_with_their_keys(app, size):
    from textual.widgets import OptionList

    from tui.tui_src.ui.palette_provider import PALETTE_GROUPS, key_of

    async with app.run_test(size=size) as pilot:
        await pilot.press("ctrl+p")
        assert await _wait_until(pilot, lambda: "New Session (/new)" in screen_text(app), timeout=5)
        rows = [str(option.prompt) for option in app.screen.query_one(OptionList).options]
        assert len(rows) == sum(len(group) for _name, group in PALETTE_GROUPS), "nothing else without a word"
        assert [row.split()[0] for row in rows if not row.startswith(" ")] == [name for name, _group in PALETTE_GROUPS]
        assert rows[1].split() == ["Sessions", "Browser", "Ctrl+R"]
        assert (key_of(app, "slash:model"), key_of(app, "slash:turbo"), key_of(app, "slash:diff")) == ("F2", "Ctrl+T", "")
        await pilot.press(*"screenshot")
        assert await _wait_until(pilot, lambda: "Save an SVG" in screen_text(app), timeout=5), "who looks for it finds it"


async def test_only_models_that_are_set_up(app, monkeypatch):
    from types import SimpleNamespace

    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin
    from tui.tui_src.ui.palette_provider import CodingAgentCommands

    def row(provider, model="", own=False):
        return SimpleNamespace(provider=provider, model=model, own=own)

    async with app.run_test(size=(120, 40)):
        app._settings._available_providers = [
            {"id": name, "name": name, "models": [f"wise-{name}"]} for name in ("chosen", "added", "known", "copilot", "keyed")
        ]
        monkeypatch.setattr(BridgeUiServicesMixin, "active_provider_name", staticmethod(lambda: "chosen"))
        monkeypatch.setattr(
            BridgeUiServicesMixin, "model_choices",
            staticmethod(lambda *_a, **_k: [row("chosen"), row("added", own=True), row("known"), row("copilot"), row("keyed", "wise-keyed")]),
        )
        found = [str(hit.match_display) async for hit in CodingAgentCommands(app.screen).search("wise-")]
        assert sorted(found) == ["Model: wise-added (added)", "Model: wise-chosen (chosen)", "Model: wise-keyed (keyed)"]

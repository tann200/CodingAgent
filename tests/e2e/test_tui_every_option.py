"""TUI-7: every option in the settings does what it says, now and after a restart. One without a test here fails."""

import json

import pytest
from textual.widgets import Input, Select

from src.core.inference.llm_manager import get_provider_manager
from src.core.inference.own_providers import save_own
from src.core.inference.server_context import working_size
from src.core.user_prefs import UserPrefs
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import pick_select, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.features.settings.screen import SettingsScreen
from tui.tui_src.ui.screens.models import ModelScreen

pytestmark = pytest.mark.asyncio

#: Where the effect of each field is tested.
TESTED = {
    "field_theme": "test_tui_user_journeys.py::test_settings_save_cancel_restart",
    "field_diff_style": "here",
    "field_scroll_speed": "here",
    "field_context_limit": "here",
    "field_autonomous": "here",
    "field_autonomous_permissive": "here",
    "field_operational_provider": "test_tui_user_journeys.py::test_settings_route_used_by_next_request",
    "field_operational_model": "test_tui_user_journeys.py::test_settings_route_used_by_next_request",
    "field_strategic_provider": "test_tui_shows_the_work.py",
    "field_strategic_model": "test_tui_shows_the_work.py",
    "field_security_profile": "tests/unit/test_security_profiles.py::test_the_settings_security_section_saves_the_profile_and_the_switch",
    "field_security_off": "tests/unit/test_security_profiles.py::test_the_settings_security_section_saves_the_profile_and_the_switch",
    "field_security_required": "here",
}


async def _settings(app, pilot):
    await pilot.press("ctrl+s")
    assert await _wait_until(pilot, lambda: isinstance(app.screen, SettingsScreen), timeout=5)
    await pilot.pause()


async def _save(app, pilot):
    assert await pilot.click("#save_btn")
    assert await _wait_until(pilot, lambda: not isinstance(app.screen, SettingsScreen), timeout=5)


@pytest.fixture
def chosen(workspace):  # noqa: F811
    """A project with a server that the user added and chose."""
    save_own("desk", "http://127.0.0.1:9/v1", "", ["m"])
    prefs = UserPrefs.load()
    prefs.selected_model_provider, prefs.selected_model_name = "desk", "m"
    prefs.save()
    get_provider_manager().reload_provider("desk")
    return workspace


async def test_no_option_without_an_effect(chosen):
    workspace = chosen  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        await _settings(app, pilot)
        fields = {w.id for w in app.screen.query("Select, Input") if (w.id or "").startswith("field_")}
        assert fields == set(TESTED)


async def test_the_wheel_and_the_way_changes_are_shown(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(180, 50)) as pilot:
        assert app.scroll_sensitivity_y == 3
        await _settings(app, pilot)
        app.screen.query_one("#field_scroll_speed", Input).value = "7"
        await pick_select(pilot, "#field_diff_style", 1)
        await _save(app, pilot)
        await pilot.pause()
        assert app.scroll_sensitivity_y == 7 and app._settings.get("diff_style") == "inline"
    again = AgentApp(working_dir=workspace, trusted=True)
    async with again.run_test(size=(180, 50)):
        assert again.scroll_sensitivity_y == 7 and again._settings.get("diff_style") == "inline"


async def test_the_context_limit_reaches_the_agent_and_the_window(chosen, monkeypatch):
    workspace = chosen  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        assert await _wait_until(pilot, lambda: bool(app._model_in_use()[1]), timeout=5)
        provider, model = app._model_in_use()
        adapter = app._bridge._orchestrator.adapter
        monkeypatch.setattr(adapter, "get_loaded_context_length", lambda: working_size(model, 100_000, adapter.provider.get("model_context_limits")))
        app._bridge.refresh_context_size()
        assert await _wait_until(pilot, lambda: app.context_window == 100_000, timeout=5)
        await _settings(app, pilot)
        assert app.screen.query_one("#field_context_limit", Select).value == "0"
        app.screen.query_one("#field_context_limit", Select).value = "16000"
        await _save(app, pilot)
        assert await _wait_until(pilot, lambda: app.context_window == 16_000, timeout=5)
        assert UserPrefs.load().data["providers"][provider]["model_context_limits"] == {model: 16_000}
        await _settings(app, pilot)
        app.screen.query_one("#field_context_limit", Select).value = "0"
        await _save(app, pilot)
        assert await _wait_until(pilot, lambda: app.context_window == 100_000, timeout=5)
        await _settings(app, pilot)
        app.screen.query_one("#field_context_limit", Select).value = "16000"
        await _save(app, pilot)
    again = AgentApp(working_dir=workspace, trusted=True)
    async with again.run_test(size=(140, 50)) as pilot:
        await _settings(again, pilot)
        assert again.screen.query_one("#field_context_limit", Select).value == "16000"


async def test_the_security_profile_and_the_required_points_reach_the_user(workspace):  # noqa: F811
    from src.core.security.change_review import profiles

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        await _settings(app, pilot)
        # Nothing stored: the profile stands at the default and the
        # required-points field is empty — the profile decides them.
        assert app.screen.query_one("#field_security_profile", Select).value == "none"
        assert app.screen.query_one("#field_security_required", Input).value == ""
        app.screen.query_one("#field_security_profile", Select).value = "payment"
        app.screen.query_one("#field_security_required", Input).value = "access, secrets"
        await _save(app, pilot)
        assert await _wait_until(
            pilot,
            lambda: profiles.project_entry(workspace).get("required") == ["access", "secrets"],
            timeout=5,
        )
    again = AgentApp(working_dir=workspace, trusted=True)
    async with again.run_test(size=(140, 50)) as pilot:
        await _settings(again, pilot)
        assert again.screen.query_one("#field_security_profile", Select).value == "payment"
        assert again.screen.query_one("#field_security_required", Input).value == "access, secrets"


async def test_working_alone_is_switched_on_and_off(workspace):  # noqa: F811
    from src.tools import command_approval, tools_config

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        for value in ("true", "false"):
            await _settings(app, pilot)
            for field in ("#field_autonomous", "#field_autonomous_permissive"):
                app.screen.query_one(field, Select).value = value
            await _save(app, pilot)
            assert tools_config.is_autonomous() is (value == "true")
            assert command_approval.autonomous_permissive_enabled() is (value == "true")


async def test_the_settings_lead_to_the_list_of_models(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        await _settings(app, pilot)
        app.screen.query_one("#settings_models").press()
        assert await _wait_until(pilot, lambda: isinstance(app.screen, ModelScreen), timeout=5)


async def test_old_settings_without_effect_disappear(workspace, tmp_path):  # noqa: F811
    path = tmp_path / "_tui_data" / "settings.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"context_window": 200000, "conceal_sensitive": False, "scroll_speed": 5}))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)):
        assert "conceal_sensitive" not in app._settings.data and app.context_window != 200000 and app.scroll_sensitivity_y == 5


async def test_a_guess_does_not_replace_the_size_that_the_server_told(chosen):
    from tui.tui_src.ui.bus import ModelRoutingEvent

    app = AgentApp(working_dir=chosen, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        assert await _wait_until(pilot, lambda: app._model_in_use()[1] == "m", timeout=5)
        app._bridge._on_provider_context_window({"context_window": 90_000, "provider": "desk"})
        assert await _wait_until(pilot, lambda: app.context_window == 90_000, timeout=5)
        app.post_message(ModelRoutingEvent(provider="desk", model="m"))
        await pilot.pause(0.3)
        assert app.context_window == 90_000

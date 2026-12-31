"""Provider settings must survive failed writes, and must not imply connectivity."""

import json
import os
from pathlib import Path
import stat
from unittest.mock import Mock

import pytest
from textual.widgets import Button, Input, Static

from src.core.user_prefs import UserPrefs
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.features.settings.screen import ProviderConfigScreen
from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin


def test_private_replace_failure_preserves_old_settings(tmp_path, monkeypatch):
    p = tmp_path / "prefs.json"
    prefs = UserPrefs({"selected_model_provider": "previous"}, path=p)
    prefs.save()
    before = p.read_bytes()

    def deny_replace(src, dest):
        assert Path(dest) == p
        if os.name == "posix":
            assert stat.S_IMODE(Path(src).stat().st_mode) == 0o600
        raise OSError("synthetic filesystem error")

    monkeypatch.setattr(os, "replace", deny_replace)
    prefs.selected_model_provider = "new"
    with pytest.raises(OSError, match="^preferences_write_failed$"):
        prefs.save()
    assert p.read_bytes() == before
    assert list(tmp_path.iterdir()) == [p]


def test_provider_edit_preserves_unreadable_preferences(tmp_path, monkeypatch):
    p = tmp_path / "prefs.json"
    p.write_text("{truncated")
    monkeypatch.setenv("CODINGAGENT_PREFS", str(p))
    with pytest.raises(OSError, match="^preferences_read_failed$"):
        BridgeUiServicesMixin.save_provider_credentials(
            "llama_server", "", "http://localhost:8080/v1"
        )
    assert p.read_text() == "{truncated"


@pytest.mark.asyncio
@pytest.mark.parametrize("adapter_available", [True, False])
async def test_connect_dialog_keeps_draft_until_saved(
    tmp_path, monkeypatch, adapter_available
):
    from src.core.inference import llm_manager

    dest = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(dest))
    app = AgentApp(working_dir=tmp_path)
    url = "http://127.0.0.1:19000"
    async with app.run_test(size=(80, 24)) as pilot:
        prefs = UserPrefs({"selected_model_provider": "previous"}, path=dest)
        prefs.save()
        original = dest.read_bytes()
        seen = Mock()
        probe = Mock()
        monkeypatch.setattr(app, "notify", seen)
        monkeypatch.setattr(app._bridge, "schedule_provider_probe", probe)
        # Use the real activation path, but do not discover or contact a provider.
        original_adapter = app._bridge._orchestrator.adapter
        candidate = Mock() if adapter_available else None
        lookup = Mock(return_value=candidate)
        monkeypatch.setattr(llm_manager.get_provider_manager(), "get_provider", lookup)
        modal = ProviderConfigScreen("llama_server", "Llama Server", url)
        await app.push_screen(modal)
        save = modal.query_one("#save_btn", Button)
        with monkeypatch.context() as m:
            m.setattr(
                os, "replace", Mock(side_effect=PermissionError("synthetic failure"))
            )
            save.press()
            await pilot.pause()
        assert not save.disabled
        assert (
            app.screen is modal
            and modal.query_one("#base_url_input", Input).value == url
        )
        assert any(c.kwargs.get("severity") == "error" for c in seen.call_args_list)
        assert not any("saved" in str(c).lower() for c in seen.call_args_list)
        lookup.assert_not_called()
        probe.assert_not_called()
        # What the start stores about the project (S8) may arrive in between; the choice of the user must not change.
        now = {key: value for key, value in json.loads(dest.read_bytes()).items() if key != "security"}
        assert now == json.loads(original)
        assert app._bridge._orchestrator.adapter is original_adapter

        seen.reset_mock()
        save.press()
        await pilot.pause()
        assert app.screen is not modal
        stored = json.loads(dest.read_bytes())
        assert stored["providers"]["llama_server"]["base_url"] == url
        assert stored["selected_model_provider"] == (
            "llama_server" if adapter_available else "previous"
        )
        assert app._bridge._orchestrator.adapter is (
            candidate if adapter_available else original_adapter
        )
        assert any("saved" in str(c).lower() for c in seen.call_args_list)
        assert not any("connected" in str(c).lower() for c in seen.call_args_list)
        assert probe.called is adapter_available
        if not adapter_available:
            assert any(
                c.kwargs.get("severity") == "warning" for c in seen.call_args_list
            )


@pytest.mark.asyncio
async def test_provider_status_reads_stay_quiet_before_the_status_bar_mounts():
    """The startup race behind test_connect_dialog_keeps_draft_until_saved.

    The bridge posts a ProviderStatusChangeEvent while compose is still
    mounting the sidebar, so ``#sb_provider`` is not in the DOM yet and the
    read raises NoMatches on the default screen -- the exact error the full
    run caught.  ``is_in_use`` already swallows that race; ``answer_is_known``
    must too, reporting "not known" rather than taking down the message pump.
    """
    from textual.app import App, ComposeResult

    from tui.tui_src.ui.calm_view import answer_is_known, is_in_use

    class _SidebarNotUpYet(App):
        def compose(self) -> ComposeResult:
            yield Static("still mounting", id="not_the_provider_line")

    app = _SidebarNotUpYet()
    async with app.run_test(size=(40, 10)):
        assert is_in_use(app, "basalt") is True  # guarded today: stays quiet
        assert answer_is_known(app, "basalt") is False  # the fix: stays quiet


def test_configured_endpoint_is_not_reported_connected():
    from tui.tui_src.ui._bridge_provider import startup_provider_status

    local = {"llama_server", "strata"}
    assert (
        startup_provider_status(
            provider_type="llama_server",
            has_credential=False,
            local_types=local,
            has_base_url=True,
        )
        == "checking"
    )
    assert (
        startup_provider_status(
            provider_type="openai",
            has_credential=True,
            local_types=local,
            has_base_url=True,
        )
        == "checking"
    )
    assert (
        startup_provider_status(
            provider_type="openai",
            has_credential=False,
            local_types=local,
            has_base_url=False,
        )
        == "disconnected"
    )


def test_saved_credentials_refresh_loaded_adapter_and_schedule_probe(monkeypatch):
    from src.core.inference import llm_manager

    class _Pool:
        def __init__(self):
            self.calls = []

        def submit(self, fn):
            self.calls.append(fn)

    class _Bridge(BridgeUiServicesMixin):
        def __init__(self):
            self._thread_pool = _Pool()
            self._provider_probe_pending = False

    adapter = Mock()
    adapter.provider = {}
    pm = Mock()
    pm.get_provider.return_value = adapter
    pm.probe_providers = Mock()
    monkeypatch.setattr(llm_manager, "get_provider_manager", lambda: pm)

    bridge = _Bridge()
    assert (
        bridge.apply_provider_runtime_settings(
            [("llama_server", "secret", "http://127.0.0.1:12345")]
        )
        is True
    )
    assert adapter.api_key == "secret"
    assert adapter.base_url == "http://127.0.0.1:12345"
    assert bridge.schedule_provider_probe() is False  # one probe already pending
    assert len(bridge._thread_pool.calls) == 1
    bridge._thread_pool.calls[0]()
    assert pm.probe_providers.call_count == 1
    assert bridge._provider_probe_pending is False


def test_runtime_refresh_skips_unknown_adapter(monkeypatch):
    from src.core.inference import llm_manager

    class _Pool:
        def submit(self, fn):
            raise AssertionError("should not probe without a loaded adapter")

    class _Bridge(BridgeUiServicesMixin):
        def __init__(self):
            self._thread_pool = _Pool()
            self._provider_probe_pending = False

    pm = Mock()
    pm.get_provider.return_value = None
    monkeypatch.setattr(llm_manager, "get_provider_manager", lambda: pm)

    assert (
        BridgeUiServicesMixin.apply_provider_runtime_settings(
            _Bridge(), [("gemini", "secret", None)]
        )
        is False
    )


@pytest.mark.asyncio
async def test_display_settings_failure_keeps_dialog_open(tmp_path):
    from textual.app import App
    from tui.tui_src.ui.events import UpdateSettings
    from tui.tui_src.ui.features.settings.screen import SettingsScreen
    from tui.tui_src.ui.settings import SettingsStore

    blocked = tmp_path / "file"
    blocked.touch()
    store = SettingsStore(path=blocked / "settings.json")
    assert store.save() is False

    posted: list[object] = []
    seen: list[object] = []

    class _Host(App):
        def on_update_settings(self, event) -> None:
            posted.append(event)

        def notify(self, *args, **kwargs):
            seen.append((args, kwargs))

    app = _Host()
    async with app.run_test() as pilot:
        screen = SettingsScreen(store)
        await app.push_screen(screen)
        screen.query_one("#save_btn", Button).press()
        # pilot.pause() is a CPU-idle heuristic, not a message-queue drain
        # (textual _wait.wait_for_idle returns after one 20 ms window when the
        # process looks idle): under CPU contention it can return before the
        # posted Button.Pressed is processed.  Wait for the outcome instead -
        # the error notification, or the dialog closing, so a real regression
        # still fails fast.  Assertions below are unchanged.
        for _ in range(100):
            await pilot.pause()
            if seen or app.screen is not screen:
                break
        assert app.screen is screen
        assert not posted
        assert any("Could not save" in str(args) for args, _ in seen)

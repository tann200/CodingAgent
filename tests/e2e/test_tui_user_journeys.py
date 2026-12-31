"""Keyboard and mouse journeys through the real Python/Textual application."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from textual.command import CommandPalette

from tests.e2e.test_tui_system_e2e import (
    _bind_scripted_llm, _init_git_repo, _isolate_tui_env, _wait_until,
)
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.start_view import show_start_view

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    from src.core.inference import llm_manager

    # A saved endpoint or synthetic key must not outlive this test's app(s).
    monkeypatch.setattr(llm_manager, "_provider_manager", llm_manager.ProviderManager())
    home = tmp_path / "home"
    home.mkdir()
    for key in ("HOME", "USERPROFILE", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(home))
    monkeypatch.setenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", "1")
    _isolate_tui_env(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    (repo / "test_calc.py").write_text("from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")
    _init_git_repo(repo)
    return repo


@pytest.fixture(autouse=True)
def _isolate_autonomy_state():
    """TG-8: settings saves apply autonomy switches to process-global core state.

    Reset before/after every journey so a leak cannot alter later agent runs
    within the same pytest process.
    """
    from src.tools.tools_config import reset_to_defaults

    reset_to_defaults()
    yield
    reset_to_defaults()


def screen_text(app):
    """Read the visible terminal cells, not message payloads or widget buffers."""
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


def visible_text(app):
    """Visible cells as one whitespace-normalised string (wrapping safe)."""
    return " ".join(screen_text(app).split())


def saved_prefs(path):
    """The prefs a journey test cares about: everything except the S8
    ``security`` section the background project detection adds on the first
    open of a project.  Empty when the file is missing or unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict):
        data.pop("security", None)
        return data
    return {}


async def type_text(pilot, text: str) -> None:
    """Type *text* through real key events (Pilot maps single symbols)."""
    await pilot.press(*text)


async def pick_select(pilot, selector: str, index: int) -> None:
    """Open a Select and move from its first option to *index*."""
    from textual.widgets import OptionList

    select = pilot.app.screen.query_one(selector)
    overlay = select.query_one(OptionList)
    await pilot.wait_for_scheduled_animations()
    select.scroll_visible(animate=False)
    await pilot.pause()
    await pilot.click(selector, offset=(2, 1))
    assert await _wait_until(pilot, lambda: select.expanded and overlay.has_focus, timeout=3), selector
    assert overlay.option_count > index, selector
    await pilot.press("home", *(["down"] * index))
    assert await _wait_until(pilot, lambda: overlay.highlighted == index, timeout=3), selector
    await pilot.press("enter")
    assert await _wait_until(pilot, lambda: not select.expanded and select.has_focus, timeout=3), selector


async def focus_input(app, pilot, widget_id: str):
    assert await _wait_until(
        pilot, lambda: bool(app.screen.query(f"#{widget_id}")), timeout=5
    ), f"widget {widget_id} not mounted"
    widget = app.screen.query_one(f"#{widget_id}")
    widget.scroll_visible(animate=False)
    await pilot.pause(0.05)
    assert await pilot.click(f"#{widget_id}")
    return widget


async def retry_click(pilot, selector):
    """Wait for Textual to accept a second press of the same button."""
    button = pilot.app.screen.query_one(selector)
    assert await _wait_until(pilot, lambda: not button.has_class("-active"), timeout=3)
    assert await pilot.click(button)


def provider_option_index(app, provider_id: str) -> int:
    """Position of *provider_id* in the Settings provider Select."""
    from tui.tui_src.ui.settings import SettingsStore

    values = ["none"] + [
        SettingsStore._normalize_provider_id(p)
        for p in app._settings.available_providers
        if p.get("name")
    ]
    return values.index(provider_id)


@pytest.fixture
def chat_endpoint(monkeypatch, request):
    """Only the remote service is simulated; the client sends real HTTP."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")
    turns = []
    models = []
    release = threading.Event()

    class ChatHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            models.append(payload.get("model"))
            turns.append([m["content"] for m in payload["messages"] if m["role"] == "user"])
            if len(turns) == 1 and not release.wait(15):
                self.send_error(504)
                return
            answer = "The answer is **forty two**." if len(turns) == 1 else "The next number is 43."
            response = {
                "model": "local-chat", "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": answer}}],
            }
            usage = getattr(request, "param", (23, 7))
            if usage is not None:
                response["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1],
                                     "total_tokens": sum(usage)}
            body = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), ChatHandler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", turns, release, models
        finally:
            release.set()
            server.shutdown()
            worker.join(timeout=3)


async def test_settings_save_cancel_restart(workspace, tmp_path):
    settings = tmp_path / "_tui_data" / "settings.json"
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.press("ctrl+s")
        assert "Diff style" in screen_text(app)
        await pilot.click("#field_theme", offset=(2, 1))
        await pilot.press("home", "down", "enter")
        assert app.screen.query_one("#field_theme").value == "textual-light"
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "8")
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: app.theme == "textual-light", timeout=3)
        saved = json.loads(settings.read_text())
        assert saved["theme"] == "textual-light" and saved["scroll_speed"] == 8
        await pilot.press("ctrl+s")
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "2")
        assert app.screen.query_one("#field_scroll_speed").value == "2"
        assert await pilot.click("#cancel_btn")
        assert json.loads(settings.read_text()) == saved

    restarted = AgentApp(working_dir=workspace, trusted=True)
    async with restarted.run_test(size=(140, 50)) as pilot:
        await pilot.pause()
        assert restarted.theme == "textual-light"
        await pilot.press("ctrl+s")
        assert restarted.screen.query_one("#field_scroll_speed").value == "8"
        await pilot.press("escape")
        assert restarted.query_one("#user_input").is_on_screen


async def test_menu_navigation_and_responsive_sidebar(workspace):
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 44)) as pilot:
        show_start_view(app, False)  # the sidebar belongs to a conversation
        await pilot.pause()
        assert "CONTEXT" in screen_text(app)
        await pilot.resize_terminal(95, 36)
        assert not app.query_one("#right_sidebar").display
        assert "CONTEXT" not in screen_text(app)
        await pilot.resize_terminal(130, 44)
        assert app.query_one("#right_sidebar").display
        await pilot.press("ctrl+p")
        assert isinstance(app.screen, CommandPalette)
        await pilot.press(*"sidebar")
        assert await _wait_until(pilot, lambda: "Toggle Sidebar" in screen_text(app), timeout=3)
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: not app.query_one("#right_sidebar").display, timeout=3)
        await pilot.resize_terminal(145, 46)
        assert not app.query_one("#right_sidebar").display
        await pilot.press("ctrl+b")
        assert await _wait_until(
            pilot, lambda: app.query_one("#right_sidebar").display and "CONTEXT" in screen_text(app), timeout=3
        )
        await pilot.press("ctrl+r")
        assert app.screen.query_one("#sessions_search").is_on_screen
        assert "Sessions" in screen_text(app)
        await pilot.press("escape")
        assert await pilot.click("#user_input")
        await pilot.press("slash", *"setup", "enter")
        assert app.screen.query_one("#setup_endpoint_input").is_on_screen
        assert await pilot.click("#setup_skip_btn")
        assert app.query_one("#user_input").is_on_screen
        assert await pilot.click("#user_input")
        await pilot.press("slash", *"model", "enter")
        assert await _wait_until(pilot, lambda: "Which model" in screen_text(app), timeout=5)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("ctrl+l")
        assert app.query_one("#console_panel").display
        await pilot.press("ctrl+l")
        assert not app.query_one("#console_panel").display
        assert not app._bridge.history


async def test_settings_write_failure_cancel_and_retry(workspace, tmp_path):
    app = AgentApp(working_dir=workspace, trusted=True)
    settings = tmp_path / "_tui_data" / "settings.json"
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.press("ctrl+s")
        original = app.screen.query_one("#field_scroll_speed").value
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "6")
        # A directory at the destination produces a real write failure on all platforms.
        settings.mkdir()
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: "Could not save display" in screen_text(app), timeout=3)
        assert app.screen.query_one("#field_scroll_speed").value == "6"
        await pilot.press("escape")
        await pilot.press("ctrl+s")
        assert app.screen.query_one("#field_scroll_speed").value == original
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "7")
        assert await pilot.click("#save_btn")
        assert app.screen.query_one("#field_scroll_speed").value == "7"
        assert await _wait_until(
            pilot, lambda: not app.screen.query_one("#save_btn").has_class("-active"), timeout=3
        )
        settings.rmdir()
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, settings.is_file, timeout=3)
        assert json.loads(settings.read_text())["scroll_speed"] == 7


async def test_model_menu_empty_and_missing_provider(workspace, tmp_path, monkeypatch):
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = []
    notify = app.notify

    def observe(message, **kwargs):
        notices.append(str(message))
        return notify(message, **kwargs)

    monkeypatch.setattr(app, "notify", observe)
    monkeypatch.setattr(app._bridge, "get_fast_model", lambda: {})
    async with app.run_test(size=(140, 50)) as pilot:
        assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=20)
        original = app._bridge._orchestrator.adapter
        app._settings.apply_system_settings({}, [{"name": "Local", "type": "openai_compat", "models": []}])
        await pilot.click("#user_input")
        # A key that is pressed before the click has moved the focus is lost; no waiting brings it back.
        assert await _wait_until(pilot, lambda: app.query_one("#user_input").has_focus, timeout=20)
        await pilot.press("f2")
        # FA26-24: under load the menu render and the notice handlers lag the
        # keypresses; wait with the same predicates instead of bare assertions.
        assert await _wait_until(pilot, lambda: "Which model" in screen_text(app), timeout=20)
        await pilot.press("escape")
        # The dialog has to be gone, else it gets the first keys (Windows on GitHub, 2026-12-31).
        assert await _wait_until(pilot, lambda: app.focused is app.query_one("#user_input"), timeout=20)
        await pilot.press("slash", *"provider", "space", *"missing", "enter")
        assert await _wait_until(
            pilot, lambda: any("Provider not found" in text for text in notices), timeout=20
        )
        # The settings arrive twice at the start; the second time brings the real models back.
        monkeypatch.setattr(app._settings, "apply_system_settings", lambda *_a, **_k: None)
        app._settings._available_providers = [{"name": "Local", "type": "openai_compat", "models": []}]
        # The keys of the next command go into an empty box that has the focus.
        box = app.query_one("#user_input")
        assert await _wait_until(pilot, lambda: box.has_focus and not box.text, timeout=20)
        await pilot.press("slash", *"fast", "enter")
        assert await _wait_until(
            pilot, lambda: any("No fast model configured" in text for text in notices), timeout=20
        )
        assert not any("Fast mode:" in text for text in notices)
        assert app._bridge._orchestrator.adapter is original
        assert not app._bridge.history
        assert not (tmp_path / "_tui_data" / "settings.json").exists()


async def test_settings_display_fields_persist_and_reopen(workspace, tmp_path):
    from tui.tui_src.ui.features.settings.screen import SettingsScreen

    settings_path = tmp_path / "_tui_data" / "settings.json"

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.press("ctrl+s")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, SettingsScreen), timeout=5)

        await pick_select(pilot, "#field_theme", 2)  # nord
        assert app.theme == "nord"
        await pick_select(pilot, "#field_diff_style", 1)  # inline
        # TG-8: the autonomy switches persist through both stores — the
        # settings.json display mirror and the canonical user config.json.
        await pick_select(pilot, "#field_autonomous", 1)  # on
        await pick_select(pilot, "#field_autonomous_permissive", 1)  # on

        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: not isinstance(app.screen, SettingsScreen), timeout=5)
        assert app.theme == "nord"

        saved = json.loads(settings_path.read_text(encoding="utf-8"))
        assert saved["theme"] == "nord"
        assert saved["diff_style"] == "inline"
        assert saved["autonomous"] is True
        assert saved["autonomous_permissive"] is True
        user_cfg = json.loads(
            (tmp_path / "_tui_data" / "config.json").read_text(encoding="utf-8")
        )
        assert user_cfg["autonomous"] is True
        assert user_cfg["autonomous_permissive"] is True

    reopened = AgentApp(working_dir=workspace, trusted=True)
    async with reopened.run_test(size=(140, 50)) as pilot:
        assert reopened.theme == "nord"
        await pilot.press("ctrl+s")
        assert await _wait_until(
            pilot, lambda: isinstance(reopened.screen, SettingsScreen), timeout=5
        )
        assert reopened.screen.query_one("#field_theme").value == "nord"
        assert reopened.screen.query_one("#field_diff_style").value == "inline"
        # TG-8: the switches reopen in their persisted state.
        assert reopened.screen.query_one("#field_autonomous").value == "true"
        assert reopened.screen.query_one("#field_autonomous_permissive").value == "true"
        await pick_select(pilot, "#field_theme", 0)
        assert reopened.theme == "textual-dark"
        await pilot.press("escape")
        assert reopened.theme == "nord"


async def test_role_models_survive_mount_and_unrelated_save(workspace, tmp_path):
    data = tmp_path / "_tui_data"
    settings = data / "settings.json"
    prefs = data / "prefs.json"
    roles = {
        "operational": ("strata", "qwen4-35b-a3b"),
        "strategic": ("strata", "qwen3.5-9b"),
    }
    original = {
        f"{role}_{field}": value
        for role, pair in roles.items()
        for field, value in zip(("provider", "model"), pair)
    }
    settings.write_text(json.dumps(original))
    prefs.write_text(json.dumps({"selected_model_provider": "strata",
                                 "selected_model_name": "qwen4-35b-a3b"}))
    before = prefs.read_bytes()
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(150, 55)) as pilot:
        # The settings screen snapshots the provider list once at mount; the
        # list is published asynchronously, so wait for it before opening.
        assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=10)
        await pilot.press("ctrl+s")
        await pilot.pause()
        for field, value in original.items():
            assert app.screen.query_one(f"#field_{field}").value == value
        await pick_select(pilot, "#field_diff_style", 1)
        assert await pilot.click("#save_btn")
        await pilot.pause()
        assert original.items() <= json.loads(settings.read_text()).items()
        # S8: the background detection added the project's security section;
        # the unrelated save must leave the rest of the prefs untouched.
        assert saved_prefs(prefs) == json.loads(before)
        await pilot.press("ctrl+s")
        await pick_select(pilot, "#field_strategic_provider", provider_option_index(app, "llama_server"))
        assert app.screen.query_one("#field_strategic_model").value == "none"
        assert await pilot.click("#save_btn")
        saved = json.loads(settings.read_text())
        assert saved["strategic_model"] == "none"
        assert saved["strategic_provider"] == "llama_server"
        assert saved_prefs(prefs) == json.loads(before)


async def test_settings_route_used_by_next_request(workspace, tmp_path, chat_endpoint, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    secret = "sk-synthetic-dp13b-export"
    endpoint, turns, release, models = chat_endpoint
    release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(150, 55)) as pilot:
        # The settings screen snapshots the provider list once at mount; the
        # list is published asynchronously, so wait for it before opening.
        assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=10)
        await pilot.press("ctrl+s")
        await pick_select(pilot, "#field_operational_provider", provider_option_index(app, "strata"))
        assert app.screen.query_one("#field_operational_provider").value == "strata"
        await pick_select(pilot, "#field_operational_model", 1)
        model = app.screen.query_one("#field_operational_model").value
        assert model == "qwen4-35b-a3b"
        await focus_input(app, pilot, "baseurl_strata")
        await pilot.press("end", "ctrl+u", *endpoint)
        await focus_input(app, pilot, "apikey_openai")
        await pilot.press(*secret)
        assert await pilot.click("#save_btn")
        await pilot.pause()
        adapter = app._bridge._orchestrator.adapter
        assert adapter.base_url == endpoint
        assert adapter.default_model == model
        prefs = json.loads((tmp_path / "_tui_data" / "prefs.json").read_text())
        assert prefs["selected_model_provider"] == "strata"
        assert prefs["selected_model_name"] == model
        await pilot.press("ctrl+s")
        assert app.screen.query_one("#baseurl_strata").value == endpoint
        assert app.screen.query_one("#field_operational_model").value == model
        await pilot.press("escape")
        assert await pilot.click("#user_input")
        await pilot.press(*"number", "enter")
        assert await _wait_until(pilot, lambda: "forty two" in screen_text(app), timeout=10)
        assert models == [model]
        # TG-9: scan all user messages — the task text is not necessarily last.
        assert any("number" in c for c in turns[0])
        assert secret not in json.dumps(turns)
        await pilot.press("slash", *"export", "enter")
        exports = tmp_path / "_tui_data"
        assert await _wait_until(pilot, lambda: any(exports.rglob("export_*.md")), timeout=3)
        transcript = next(exports.rglob("export_*.md")).read_text()
        assert "forty two" in transcript and secret not in transcript


async def test_settings_provider_route_persists_restarts_and_redacts(workspace, tmp_path):
    from tui.tui_src.ui.features.settings.screen import SettingsScreen
    from tui.tui_src.ui.logging import get_memory_handler

    data_dir = tmp_path / "_tui_data"
    settings_path = data_dir / "settings.json"
    prefs_path = data_dir / "prefs.json"
    secret = "sk-synthetic-dp13b-secret"
    local_url = "http://127.0.0.1:8081"
    model = "qwen3.5-9b"

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(150, 55)) as pilot:
        assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=5)
        await pilot.press("ctrl+s")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, SettingsScreen), timeout=5)

        await pick_select(pilot, "#field_strategic_provider", provider_option_index(app, "strata"))
        qa_model = app.screen.query_one("#field_strategic_model")
        assert qa_model.value == "none"
        await pick_select(pilot, "#field_strategic_model", 2)
        assert qa_model.value == model

        url_input = await focus_input(app, pilot, "baseurl_strata")
        assert url_input.value == "http://127.0.0.1:8080/v1"
        await pilot.press("end", "ctrl+u")
        await type_text(pilot, local_url)
        assert url_input.value == local_url

        key_input = await focus_input(app, pilot, "apikey_openai")
        await type_text(pilot, secret)
        assert key_input.value == secret
        assert secret not in screen_text(app), "masked key must not render in terminal cells"

        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: not isinstance(app.screen, SettingsScreen), timeout=5)

        saved = json.loads(settings_path.read_text(encoding="utf-8"))
        assert saved["strategic_provider"] == "strata"
        assert saved["strategic_model"] == model

        prefs = json.loads(prefs_path.read_text(encoding="utf-8"))
        assert prefs["providers"]["strata"]["base_url"] == local_url
        # N3 (TUI-8): the key is stored protected on Windows and plain
        # elsewhere; reveal restores the typed key from the stored value.
        from src.core.security.key_store import reveal

        assert reveal(prefs["providers"]["openai"]["api_key"]) == secret
        assert prefs["selected_model_provider"] == "strata"

        adapter = app._bridge._orchestrator.adapter
        assert adapter.default_model == model
        assert secret not in settings_path.read_text(encoding="utf-8")
        assert secret not in json.dumps(app._bridge.history)
        lines = get_memory_handler().get_lines()
        assert lines and all(secret not in line for line in lines)
        history_file = data_dir / "tui_conversation_history.json"
        if history_file.exists():
            assert secret not in history_file.read_text(encoding="utf-8")

    reopened = AgentApp(working_dir=workspace, trusted=True)
    async with reopened.run_test(size=(150, 55)) as pilot:
        await pilot.press("ctrl+s")
        assert await _wait_until(
            pilot, lambda: isinstance(reopened.screen, SettingsScreen), timeout=5
        )
        assert reopened.screen.query_one("#field_strategic_provider").value == "strata"
        assert reopened.screen.query_one("#field_strategic_model").value == model
        assert reopened.screen.query_one("#baseurl_strata").value == local_url
        assert reopened.screen.query_one("#apikey_openai").value == ""
        summary = str(reopened.screen.query_one("#active_route_summary").render())
        assert "strata" in summary, summary
        assert local_url in summary, summary
        assert model in summary, summary
        assert secret not in screen_text(reopened)


async def test_invalid_endpoint_and_failed_route_save_keep_active_adapter(workspace, tmp_path):
    data = tmp_path / "_tui_data"
    prefs = data / "prefs.json"
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(150, 55)) as pilot:
        # The settings screen snapshots the provider list once at mount; the
        # list is published asynchronously, so wait for it before opening.
        assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=10)
        original = app._bridge._orchestrator.adapter
        await pilot.press("ctrl+s")
        await pick_select(pilot, "#field_strategic_provider", provider_option_index(app, "strata"))
        await pick_select(pilot, "#field_strategic_model", 2)
        endpoint = await focus_input(app, pilot, "baseurl_strata")
        await pilot.press("end", "ctrl+u", *"file:///tmp")
        assert await pilot.click("#save_btn")
        # FA26-24: the save-failure notices arrive asynchronously; under load
        # 3 s was not enough patience — the predicates stay the same.
        assert await _wait_until(pilot, lambda: "HTTP or HTTPS" in visible_text(app), timeout=5)
        # S8: detection added the project's security section; the failed save
        # persisted no provider/route content of its own.
        assert saved_prefs(prefs) == {}
        await focus_input(app, pilot, "baseurl_strata")
        await pilot.press("end", "ctrl+u", *"http://127.0.0.1:12345")
        settings = data / "settings.json"
        settings.mkdir()
        await retry_click(pilot, "#save_btn")
        assert await _wait_until(pilot, lambda: "Could not save display" in visible_text(app), timeout=5)
        assert saved_prefs(prefs) == {}
        assert app._bridge._orchestrator.adapter is original
        settings.rmdir()
        if prefs.is_file():  # S8: detection wrote prefs.json; make room for the directory
            prefs.unlink()
        prefs.mkdir()
        await retry_click(pilot, "#save_btn")
        assert await _wait_until(pilot, lambda: "Could not save provider" in visible_text(app), timeout=5)
        assert endpoint.value == "http://127.0.0.1:12345"
        assert app.screen.query_one("#field_strategic_model").value == "qwen3.5-9b"
        assert app._bridge._orchestrator.adapter is original
        assert not (data / "settings.json").exists()
        prefs.rmdir()
        assert await pilot.click("#cancel_btn")
        await pilot.press("ctrl+s")
        assert app.screen.query_one("#field_strategic_model").value == "none"
        assert app.screen.query_one("#baseurl_strata").value == "http://127.0.0.1:8080/v1"
        assert saved_prefs(prefs) == {}


async def test_settings_rejects_invalid_input_and_recovers_provider_write_failure(
    workspace, tmp_path, monkeypatch
):
    from tui.tui_src.ui.features.settings.screen import SettingsScreen

    data_dir = tmp_path / "_tui_data"
    settings_path = data_dir / "settings.json"
    prefs_path = data_dir / "prefs.json"
    secret = "sk-synthetic-dp13b-retry"

    app = AgentApp(working_dir=workspace, trusted=True)
    notices: list[tuple[str, dict]] = []
    original_notify = app.notify

    def capture_notice(message, **kwargs):
        notices.append((str(message), kwargs))
        return original_notify(message, **kwargs)

    monkeypatch.setattr(app, "notify", capture_notice)

    async with app.run_test(size=(150, 55)) as pilot:
        assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=5)
        await pilot.press("ctrl+s")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, SettingsScreen), timeout=5)

        speed = await focus_input(app, pilot, "field_scroll_speed")
        await pilot.press("end", "ctrl+u")
        await type_text(pilot, "fast")
        assert await pilot.click("#save_btn")
        assert await _wait_until(
            pilot, lambda: "whole number from 1 to 10" in visible_text(app), timeout=3
        )
        assert isinstance(app.screen, SettingsScreen)
        assert speed.value == "fast"
        assert not settings_path.exists()

        await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u")
        await type_text(pilot, "11")
        assert await pilot.click("#save_btn")
        assert await _wait_until(
            pilot, lambda: "between 1 and 10" in visible_text(app), timeout=3
        )
        assert isinstance(app.screen, SettingsScreen)

        await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u")
        await type_text(pilot, "7")
        key_input = await focus_input(app, pilot, "apikey_openai")
        await type_text(pilot, secret)
        assert key_input.value == secret

        # A directory at the destination produces a real write failure.
        if prefs_path.is_file():  # S8: detection wrote prefs.json; make room
            prefs_path.unlink()
        prefs_path.mkdir()
        assert await pilot.click("#test_openai")
        assert await _wait_until(
            pilot,
            lambda: any("Could not save provider settings" in m for m, _ in notices),
            timeout=3,
        )
        assert isinstance(app.screen, SettingsScreen)
        assert key_input.value == secret, "failed credential write must keep the draft"
        assert not settings_path.exists(), "a failed credential write must not save display edits"
        assert not any("saved" in m.lower() for m, _ in notices)

        prefs_path.rmdir()
        await retry_click(pilot, "#test_openai")
        assert await _wait_until(
            pilot, lambda: (data_dir / "prefs.json").is_file(), timeout=3
        )
        assert key_input.value == "", "saved credential input is cleared"
        stored = json.loads(prefs_path.read_text(encoding="utf-8"))
        # N3 (TUI-8): the stored value is protected on Windows; reveal
        # restores the typed key from it.
        from src.core.security.key_store import reveal

        assert reveal(stored["providers"]["openai"]["api_key"]) == secret
        assert secret not in screen_text(app)

        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: not isinstance(app.screen, SettingsScreen), timeout=5)
        assert json.loads(settings_path.read_text())["scroll_speed"] == 7
        assert secret not in settings_path.read_text(encoding="utf-8")
        assert secret not in json.dumps(app._bridge.history)


async def test_setup_route_failure_preserves_previous_and_save_reopens(workspace, tmp_path, monkeypatch):
    from src.core.user_prefs import UserPrefs
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin
    from tui.tui_src.ui.features.settings.screen import SettingsScreen
    from tui.tui_src.ui.features.setup.screen import SetupScreen

    data_dir = tmp_path / "_tui_data"
    prefs_path = data_dir / "prefs.json"
    UserPrefs(
        {
            "selected_model_provider": "strata",
            "selected_model_name": "qwen3.5-9b",
        },
        path=prefs_path,
    ).save()
    prior = prefs_path.read_bytes()

    online = {"value": False}

    def discover(endpoint=None, provider=None):
        if not online["value"]:
            return (
                [{"provider": "llama_server", "endpoint": endpoint or "http://127.0.0.1:19999",
                  "online": False, "models": [], "served_context": None}],
                {"step": "discover", "ok": False, "detail": "No reachable local runtime found.",
                 "remedy": "Start llama-server, then retry."},
            )
        return (
            [{"provider": "llama_server", "endpoint": "http://127.0.0.1:8080",
              "online": True, "models": ["qwen3.5:9b"], "served_context": 32768}],
            {"step": "discover", "ok": True, "detail": "Found llama-server"},
        )

    def verify(**kwargs):
        return {
            "ok": True, "failed_step": "", "code": "",
            "detail": "Capacity OK and minimal tool exchange passed.", "remedy": "",
        }

    monkeypatch.setattr(
        BridgeUiServicesMixin, "discover_local_setup_runtimes", staticmethod(discover)
    )
    monkeypatch.setattr(
        BridgeUiServicesMixin, "verify_local_setup_route", staticmethod(verify)
    )

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.click("#user_input")
        await pilot.press("slash", *"setup", "enter")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, SetupScreen), timeout=5)
        assert "strata" in str(app.screen.query_one("#setup_current_route").render())
        assert await pilot.click("#setup_discover_btn")
        assert await _wait_until(
            pilot,
            lambda: "No reachable local runtime" in str(app.screen.query_one("#setup_status").render()),
            timeout=3,
        )
        assert app.screen.query_one("#setup_save_btn").disabled
        # S8: detection added the security section; the route keys are unchanged.
        assert saved_prefs(prefs_path) == json.loads(prior)

        online["value"] = True
        await retry_click(pilot, "#setup_discover_btn")
        assert await _wait_until(
            pilot, lambda: not app.screen.query_one("#setup_verify_btn").disabled, timeout=3
        )
        assert app.screen.query_one("#setup_runtime_select").value == "llama_server@http://127.0.0.1:8080"
        assert app.screen.query_one("#setup_model_select").value == "qwen3.5:9b"
        await focus_input(app, pilot, "setup_verify_btn")
        assert await _wait_until(
            pilot, lambda: not app.screen.query_one("#setup_save_btn").disabled, timeout=3
        )
        assert saved_prefs(prefs_path) == json.loads(prior), "verification alone must not change the route"
        await focus_input(app, pilot, "setup_endpoint_input")
        await pilot.press(*"http://127.0.0.1:8080")
        assert app.screen.query_one("#setup_save_btn").disabled
        assert app.screen.query_one("#setup_verify_btn").disabled
        assert saved_prefs(prefs_path) == json.loads(prior)
        await focus_input(app, pilot, "setup_discover_btn")
        await focus_input(app, pilot, "setup_verify_btn")
        assert not app.screen.query_one("#setup_save_btn").disabled
        assert await pilot.click("#setup_save_btn")
        assert await _wait_until(pilot, lambda: not isinstance(app.screen, SetupScreen), timeout=3)
        assert app._bridge._orchestrator.adapter.default_model == "qwen3.5:9b"

    saved = json.loads(prefs_path.read_text(encoding="utf-8"))
    assert saved["selected_model_provider"] == "llama_server"
    assert saved["selected_model_name"] == "qwen3.5:9b"

    reopened = AgentApp(working_dir=workspace, trusted=True)
    async with reopened.run_test(size=(140, 50)) as pilot:
        await pilot.press("ctrl+s")
        assert await _wait_until(
            pilot, lambda: isinstance(reopened.screen, SettingsScreen), timeout=5
        )
        summary = str(reopened.screen.query_one("#active_route_summary").render())
        assert "llama_server" in summary, summary
        assert "qwen3.5:9b" in summary, summary


# Flake history (DP-14 item 7): quarantined for a Windows load-timing race —
# the 5 s focus_input mount wait for #copilot_login_btn lost against the
# settings screen's first paint; two symptom-level hardenings (sibling mount
# wait 5f097a3, deploy-box bounded wait) moved the race instead of fixing
# it.  Root cause found 2026-12-25: the settings screen renders the Copilot
# row only once the async startup provider catalog has arrived (the row is
# gated on self._providers, screen.py), and this test pressed ctrl+s without
# waiting for that precondition — the sibling reachability test in
# test_tui_action_inventory.py has always waited for it.
# Precondition added; de-quarantined back into the baseline (pin removed
# from tests/unit/test_quality_gate_pins.py in the same commit).
async def test_copilot_cancel_and_disconnect_retry(workspace, monkeypatch):
    from tui.tui_src.ui.features.oauth.screen import DeploymentSelectScreen
    from tui.tui_src.ui.features.settings.screen import SettingsScreen
    from tui.tui_src.ui.logging import get_memory_handler

    class Auth:
        connected = False
        fail = True

        @classmethod
        def is_authenticated(cls):
            return cls.connected

        @classmethod
        def clear_token(cls):
            if cls.fail:
                raise OSError("synthetic-private-diagnostic")
            cls.connected = False

    monkeypatch.setattr(SettingsScreen, "_load_copilot_auth_module", lambda self: Auth)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(150, 55)) as pilot:
        # Precondition: the Copilot row (and thus #copilot_login_btn) mounts
        # only after the async startup provider catalog arrives.  Same wait
        # the sibling reachability test uses; the 12 s ceiling matches the
        # widened cold-start budget in the sidebar/stream journeys.
        assert await _wait_until(
            pilot, lambda: bool(app._settings.available_providers), timeout=12
        )
        await pilot.press("ctrl+s")
        form = app.screen
        await focus_input(app, pilot, "copilot_login_btn")

        def _deploy_box_on_screen():
            screen = app.screen
            if not isinstance(screen, DeploymentSelectScreen):
                return False
            try:
                return screen.query_one("#deploy_box").is_on_screen
            except Exception:
                return False

        # Load-sensitive: the modal may need a few refresh cycles to lay out
        # its box (5f097a3 hardened the sibling mount wait in this test).
        assert await _wait_until(pilot, _deploy_box_on_screen, timeout=5)
        await pilot.press("escape")
        assert app.screen is form
        assert not Auth.connected
        await pilot.press("escape")
        Auth.connected = True
        await pilot.press("ctrl+s")
        await focus_input(app, pilot, "copilot_logout_btn")
        assert await _wait_until(pilot, lambda: "Could not disconnect" in visible_text(app), timeout=3)
        assert Auth.connected
        assert "synthetic-private-diagnostic" not in visible_text(app)
        assert all("synthetic-private-diagnostic" not in line for line in get_memory_handler().get_lines())
        Auth.fail = False
        await retry_click(pilot, "#copilot_logout_btn")
        assert not Auth.connected
        await pilot.press("ctrl+s")
        assert app.screen.query_one("#copilot_login_btn")


async def test_provider_config_cloud_key_validation_save_and_cancel(workspace, tmp_path):
    from tui.tui_src.ui.features.settings.screen import ProviderConfigScreen

    data_dir = tmp_path / "_tui_data"
    prefs_path = data_dir / "prefs.json"
    secret = "sk-synthetic-dp13b-dialog"

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        modal = ProviderConfigScreen("openai", "OpenAI")
        await app.push_screen(modal)
        await pilot.pause()
        assert modal.query_one("#api_key_input").value == ""
        assert await pilot.click("#save_btn")
        assert await _wait_until(
            pilot,
            lambda: "cannot be empty" in str(modal.query_one("#validation_msg").render()),
            timeout=3,
        )
        assert app.screen is modal
        # S8: detection may have added the security section; the failed
        # empty-key save persisted no provider content of its own.
        assert saved_prefs(prefs_path) == {}

        await pilot.click("#api_key_input")
        await type_text(pilot, secret)
        assert modal.query_one("#api_key_input").value == secret
        assert secret not in screen_text(app), "password input renders masked cells"
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: app.screen is not modal, timeout=5)
        stored = json.loads(prefs_path.read_text(encoding="utf-8"))
        # N3 (TUI-8): the stored value is protected on Windows; reveal
        # restores the typed key from it.
        from src.core.security.key_store import reveal

        assert reveal(stored["providers"]["openai"]["api_key"]) == secret
        assert secret not in screen_text(app)

        before = saved_prefs(prefs_path)
        second = ProviderConfigScreen("anthropic", "Anthropic")
        await app.push_screen(second)
        await pilot.pause()
        await pilot.click("#api_key_input")
        await type_text(pilot, secret)
        assert await pilot.click("#cancel_btn")
        assert await _wait_until(pilot, lambda: app.screen is not second, timeout=3)
        assert saved_prefs(prefs_path) == before
        assert secret not in screen_text(app)


async def test_provider_config_local_endpoint_validation(workspace, tmp_path):
    from tui.tui_src.ui.features.settings.screen import ProviderConfigScreen

    prefs = tmp_path / "_tui_data" / "prefs.json"
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        modal = ProviderConfigScreen("llama_server", "Llama Server")
        await app.push_screen(modal)
        await focus_input(app, pilot, "base_url_input")
        await pilot.press("end", "ctrl+u", *"http://localhost:bad")
        assert await pilot.click("#save_btn")
        assert "valid HTTP" in visible_text(app)
        # S8: detection may have added the security section; the failed
        # invalid-endpoint save persisted no provider content of its own.
        assert saved_prefs(prefs) == {}
        await focus_input(app, pilot, "base_url_input")
        endpoint = "http://127.0.0.1:12345"
        await pilot.press("end", "ctrl+u", *endpoint)
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: app.screen is not modal, timeout=3)
        assert json.loads(prefs.read_text())["providers"]["llama_server"]["base_url"] == endpoint
        await pilot.press("ctrl+s")
        assert app.screen.query_one("#baseurl_llama_server").value == endpoint


async def test_typed_prompt_response_receipt_and_history(workspace, chat_endpoint):
    from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter

    endpoint, turns, release, _ = chat_endpoint
    app = AgentApp(working_dir=workspace, trusted=True)
    orch = app._bridge._orchestrator
    orch.adapter = OpenAICompatibleAdapter(base_url=endpoint, default_model="local-chat")
    orch._provider_name = "openai_compat"
    async with app.run_test(size=(144, 55)) as pilot:
        area = app.query_one("#user_input")
        assert await pilot.click("#user_input")
        try:
            await pilot.press(*"what", "shift+enter", *"number")
            assert area.text == "what\nnumber" and not turns
            await pilot.press("enter")
            # Cold-start budget (shared with the sidebar/stream journeys):
            # first-prompt bridge warmup + graph lazy-imports can exceed 5s
            # under full-suite load; 12s keeps real-failure detection while
            # removing the observed flake.
            assert await _wait_until(pilot, lambda: bool(turns), timeout=12)
            # TG-9: scan all user messages — the trailing one is <turn_state>.
            assert any("what\nnumber" in c for c in turns[0])
            assert area.text == ""
            assert app._bridge.history == [("user", "what\nnumber")]
            assert "what" in screen_text(app)
            assert "Working" in screen_text(app)
        finally:
            release.set()
        assert await _wait_until(pilot, lambda: "forty two" in screen_text(app), timeout=8)
        assert await _wait_until(pilot, lambda: bool(app.query(".task_receipt_card")), timeout=5)
        assert screen_text(app).count("forty two") == 1
        assert "Phase: success" in str(app.query_one("#sb_task_status").render())
        assert await pilot.click("#user_input")
        await pilot.press(*"next", "enter")
        assert await _wait_until(pilot, lambda: "next number is 43" in screen_text(app), timeout=8)
        assert len(app.query(".user_msg")) == 2
        assert await _wait_until(pilot, lambda: len(app.query(".task_receipt_card")) == 2, timeout=3)
        await pilot.press("up")
        assert area.text == "next"
        await pilot.press("down")
        assert area.text == ""
        assert [role for role, _ in app._bridge.history] == ["user", "assistant"] * 2
        # TG-9: the trailing user message is the <turn_state> reminder; the
        # follow-up text lives in the task message (scan all user messages).
        assert len(turns) == 2 and any("next" in c for c in turns[1])
        assert any("what\nnumber" in message for message in turns[1][:-1])


async def test_edit_updates_sidebar_and_expandable_evidence(workspace, monkeypatch):
    app = AgentApp(working_dir=workspace, trusted=True)
    starts = []
    app._bridge._bus.subscribe("tool.execute.start", starts.append)
    _bind_scripted_llm(monkeypatch, app, [
        "```yaml\nname: read_file\narguments:\n  path: calc.py\n```",
        "```yaml\nname: edit_file_atomic\narguments:\n  path: calc.py\n"
        "  old_string: a - b\n  new_string: a + b\n```",
        "Fixed addition in calc.py.",
    ])
    async with app.run_test(size=(150, 60)) as pilot:
        # No key before the task: a fresh start must be able to change files.
        assert "BUILD" in str(app.query_one("#sb_role").render())
        assert await pilot.click("#user_input")
        await pilot.press(*"fix", "space", *"addition", "enter")
        assert await _wait_until(pilot, lambda: bool(app.query(".task_receipt_summary")), timeout=15)
        jump = app.query_one("#jump_to_latest_btn")
        assert await _wait_until(
            pilot, lambda: jump.display or "Done" in screen_text(app), timeout=3
        )
        if jump.display:
            assert await pilot.click(jump)
            assert not jump.display
        assert await _wait_until(pilot, lambda: "✓ Done" in screen_text(app), timeout=3), (
            app._latest_receipt["outcome"], app._latest_receipt["checks_failed"],
            app._latest_receipt["settlement"], len(app.query(".user_msg")),
        )
        assert "return a + b" in (workspace / "calc.py").read_text()
        assert "Fixed addition" in screen_text(app)
        assert "calc.py" in str(app.query_one("#sb_files").render())
        assert int(str(app.query_one("#sb_tool_count").render())) == len(starts) >= 2
        assert str((workspace / "calc.py").resolve()) in app._latest_receipt["files"]
        assert "Changed     calc.py" in screen_text(app)
        evidence_title = app.query_one(".task_receipt_evidence CollapsibleTitle")
        evidence_title.scroll_visible(animate=False)
        await pilot.pause(0.05)
        assert await pilot.click(evidence_title)
        assert await _wait_until(pilot, lambda: "Checks & Evidence:" in screen_text(app), timeout=3)
        assert "tests: ok" in screen_text(app)
        assert await pilot.click("#user_input")
        await pilot.press(*"/new", "enter")
        assert str(app.query_one("#sb_files").render()) == "None"
        assert str(app.query_one("#sb_tool_count").render()) == "0"
        assert "Changed" not in screen_text(app)

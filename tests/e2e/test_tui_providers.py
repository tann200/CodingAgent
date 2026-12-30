"""TUI-7: a new user connects a server at another address and uses it without editing a file."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from textual.widgets import Input, OptionList

from src.core.inference import model_choices as choices
from src.core.inference.own_providers import ServerAnswer
from src.core.user_prefs import UserPrefs
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.screens.models import ModelScreen
from tui.tui_src.ui.screens.server import ServerScreen

pytestmark = pytest.mark.asyncio


@pytest.fixture
def server():
    """Lists two models for the right key; ``asked`` holds the key of each question."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.asked.append(self.headers.get("Authorization"))
            right = self.headers.get("Authorization") == "Bearer right-key"
            body = json.dumps({"data": [{"id": "idle"}, {"id": "loaded", "meta": {"n_ctx": 50000}}]} if right else {}).encode()
            self.send_response(200 if right else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    http.asked = []
    http.daemon_threads = True
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield http
    http.shutdown()
    http.server_close()


def _type(app, name, text):
    app.screen.query_one(f"#server_{name}", Input).value = text


async def _press(app, pilot, button):
    """Like a user: a second press counts only after the button came up again."""
    assert await _wait_until(pilot, lambda: not app.screen.query_one(button).has_class("-active"), timeout=3)
    await pilot.click(button)


def _lines(app):
    listed = app.screen.query_one("#models_list", OptionList)
    return [str(listed.get_option_at_index(i).prompt) for i in range(listed.option_count)]


async def _open(app, pilot, *keys):
    await pilot.press(*(keys or ("f2",)))
    assert await _wait_until(pilot, lambda: isinstance(app.screen, ModelScreen), timeout=5)
    assert await _wait_until(pilot, lambda: not any("asking" in line for line in _lines(app)), timeout=10)


async def test_add_use_change_and_remove_a_server(workspace, server):  # noqa: F811
    address = f"127.0.0.1:{server.server_port}"
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _open(app, pilot)
        # The last row from wherever the mark stands: it starts on the row of
        # the provider in use, and that row moved when the second Basalt conf
        # joined the list.
        await pilot.press("pagedown", "pagedown", "enter")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, ServerScreen), timeout=3)
        _type(app, "address", address)
        _type(app, "name", "My Box")
        await pilot.pause()
        await _press(app, pilot, "#server_test")
        assert await _wait_until(pilot, lambda: "wants an API key" in screen_text(app), timeout=8)
        _type(app, "key", "right-key")
        await pilot.pause()
        await _press(app, pilot, "#server_test")
        assert await _wait_until(pilot, lambda: "It works. Models: idle, loaded" in screen_text(app), timeout=8)
        assert "providers" not in UserPrefs.load().data  # a test stores nothing
        await _press(app, pilot, "#server_save")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, ModelScreen), timeout=8)
        # The loaded model is first and marked; Enter uses it.
        assert await _wait_until(pilot, lambda: any("loaded   my_box   50,000 tokens" in line for line in _lines(app)), timeout=8)
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: app._model_in_use() == ("my_box", "loaded"), timeout=5)
        adapter = app._bridge._orchestrator.adapter
        assert adapter.base_url == f"http://{address}/v1" and adapter.api_key == "right-key"

    again = AgentApp(working_dir=workspace, trusted=True)
    async with again.run_test(size=(120, 40)) as pilot:
        assert await _wait_until(pilot, lambda: again._model_in_use() == ("my_box", "loaded"), timeout=5)
        await _open(again, pilot)
        assert any("(in use)" in line and line.startswith("loaded") for line in _lines(again))
        await pilot.press("ctrl+e")
        assert await _wait_until(pilot, lambda: isinstance(again.screen, ServerScreen), timeout=3)
        await pilot.pause()
        assert "right-key" not in screen_text(again)
        # Another address does not get the stored key.
        server.asked.clear()
        _type(again, "address", f"localhost:{server.server_port}")
        await pilot.pause()
        await _press(again, pilot, "#server_test")
        assert await _wait_until(pilot, lambda: "wants an API key" in screen_text(again), timeout=8)
        assert server.asked == [None]
        await _press(again, pilot, "#server_remove")
        await pilot.pause()
        assert "my_box" in UserPrefs.load().data["providers"] and "Press the button again" in screen_text(again)
        await _press(again, pilot, "#server_remove")
        assert await _wait_until(pilot, lambda: isinstance(again.screen, ModelScreen), timeout=5)
        assert "my_box" not in UserPrefs.load().data["providers"]
        assert again._settings.get("operational_provider") == "none"


async def test_a_wrong_name_keeps_what_was_typed(workspace, server):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        app.push_screen(ServerScreen())
        await pilot.pause()
        for name, text in (("address", f"127.0.0.1:{server.server_port}"), ("name", "basalt"), ("key", "right-key")):
            _type(app, name, text)
        await pilot.pause()
        await _press(app, pilot, "#server_save")
        assert await _wait_until(pilot, lambda: "known server already" in screen_text(app), timeout=8)
        assert app.screen.query_one("#server_key", Input).value == "right-key"
        assert "providers" not in UserPrefs.load().data


async def test_the_list_can_be_searched_and_says_what_is_missing(workspace, monkeypatch):  # noqa: F811
    monkeypatch.setattr(choices.model_choices, "__kwdefaults__", {"ask": lambda url, key="": ServerAnswer(
        "8080" in url, "Nothing answers there." if "8080" not in url else "", url, ["qwen4-35b", "glimmer"] if "8080" in url else [], {"glimmer": 9000})})
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _open(app, pilot, *"/model", "enter")
        lines = _lines(app)
        # Four known names stand for one address: its models are there once.
        assert sum(line.startswith("glimmer") for line in lines) == 1 and lines[0].startswith("glimmer")
        assert any(line.startswith("OpenAI:") and "needs an API key" in line for line in lines)
        assert not any("gpt-" in line for line in lines)
        await pilot.press(*"qwen4")
        await pilot.pause()
        # The abliterated row matches the search too: its name carries Qwen4.
        assert [line.split()[0] for line in _lines(app)] == ["qwen4-35b", "Basalt", "+"]
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: app._model_in_use()[1] == "qwen4-35b", timeout=5)
        await _open(app, pilot, *"/model nowhere", "enter")
        assert 'Use "nowhere"' in _lines(app)[0]
        await pilot.press("escape")
        await pilot.pause()
        assert app._model_in_use()[1] == "qwen4-35b" and not app._bridge.history

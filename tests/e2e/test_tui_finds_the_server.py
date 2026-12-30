"""TUI-25: the chosen server does not answer, and another one runs on this computer at another port."""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from src.core.inference import find_server
from src.core.user_prefs import UserPrefs
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    visible_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp

MODEL = "qwen4-35b-a3b-abliterated"


class Model(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, owner: str, *models: str) -> None:
        rows = [{"id": name, "object": "model", "owned_by": owner, "meta": {"n_ctx": 300_000}} for name in models]
        self.asked: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def _say(self, body: dict) -> None:
                outer.asked.append(self.headers.get("Authorization") or "")
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._say({"object": "list", "data": rows})

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                message = {"role": "assistant", "content": "Basalt answers."}
                self._say({"choices": [{"index": 0, "message": message, "finish_reason": "stop"}], "usage": {}})

        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def port(self) -> int:
        return self.server_address[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def servers():
    running: list[Model] = []

    def start(owner: str, *models: str) -> Model:
        running.append(Model(owner, *models))
        return running[-1]

    yield start
    for server in running:
        server.shutdown()
        server.server_close()


@pytest.fixture
def chosen(workspace, monkeypatch):  # noqa: F811
    """The user has llama_server chosen, and nothing runs at its address."""
    monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")
    prefs = UserPrefs.load()
    prefs.selected_model_provider, prefs.selected_model_name = "llama_server", "qwen4-35b-a3b"
    prefs.data.setdefault("providers", {})["llama_server"] = {"base_url": f"http://127.0.0.1:{free_port()}/v1"}
    prefs.save()
    from src.core.inference.provider_context import set_active_context_length

    yield workspace
    set_active_context_length(0)


def ports(monkeypatch, *numbers: int) -> None:
    monkeypatch.setattr(find_server, "_config", lambda: {"ports": list(numbers), "owners": {"basalt": "basalt"}})


@pytest.mark.asyncio
async def test_the_only_server_is_used_and_answers(chosen, servers, monkeypatch):
    basalt = servers("basalt", MODEL)
    ports(monkeypatch, free_port(), basalt.port)
    app = AgentApp(working_dir=chosen, trusted=True)
    async with app.run_test(size=(317, 115), notifications=True) as pilot:
        assert await _wait_until(pilot, lambda: app._model_in_use() == ("basalt", MODEL), timeout=20), screen_text(app)
        assert await _wait_until(pilot, lambda: app.context_window == 300_000, timeout=10)
        await pilot.pause(0.5)
        assert str(app.query_one("#sb_provider").render()) in ("basalt: model ready", "basalt: connected"), "a late note that it is asked does not hide the answer"
        assert "Found basalt" in visible_text(app) and "does not answer" in visible_text(app), "the user is told"
        assert "basalt" in str(app.query_one("#mode_line").render()) and "not connected" not in str(app.query_one("#mode_line").render())
        await pilot.press(*"hello", "enter")
        assert await _wait_until(pilot, lambda: "Basalt answers." in visible_text(app) and not app.agent_running, timeout=30)
        log = app.query_one("#chat_log")
        assert log.scroll_y == 0 and log.children[0].region.y < 5, "a short conversation starts at the top of a big window"
    saved = UserPrefs.load()
    assert saved.selected_model_provider == "basalt" and saved.selected_model_name == MODEL
    assert saved.data["providers"]["basalt"]["base_url"] == f"http://127.0.0.1:{basalt.port}/v1"


@pytest.mark.asyncio
async def test_a_server_that_moves_is_found_after_the_failed_message(chosen, servers, monkeypatch):
    ports(monkeypatch)
    app = AgentApp(working_dir=chosen, trusted=True)
    async with app.run_test(size=(120, 40), notifications=True) as pilot:
        assert await _wait_until(pilot, lambda: "No other model server" in visible_text(app), timeout=20)
        assert await _wait_until(pilot, lambda: "not connected" in str(app.query_one("#sb_provider").render()), timeout=20)
        basalt = servers("basalt", MODEL)
        ports(monkeypatch, basalt.port)
        await pilot.press(*"hello", "enter")
        assert await _wait_until(pilot, lambda: "the server does not answer; trying again" in visible_text(app), timeout=10), screen_text(app)
        assert await _wait_until(pilot, lambda: "Not finished" in visible_text(app), timeout=60)
        assert await _wait_until(pilot, lambda: app._model_in_use() == ("basalt", MODEL), timeout=20)


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["two servers", "a stored key"])
async def test_the_user_decides_when_it_is_not_clear(chosen, servers, monkeypatch, why):
    found = [servers("basalt", MODEL)] + ([servers("vllm", "other")] if why == "two servers" else [])
    ports(monkeypatch, *(server.port for server in found))
    if why == "a stored key":
        prefs = UserPrefs.load()
        prefs.data["providers"]["basalt"] = {"api_key": "secret-of-the-user"}
        prefs.save()
    app = AgentApp(working_dir=chosen, trusted=True)
    async with app.run_test(size=(120, 40), notifications=True) as pilot:
        assert await _wait_until(pilot, lambda: "Press F2" in visible_text(app), timeout=20), screen_text(app)
        assert app._model_in_use()[0] == "llama_server"
    assert all("secret" not in key for server in found for key in server.asked), "no key goes to another server"
    assert UserPrefs.load().selected_model_provider == "llama_server"


def test_the_list_of_ports_and_names_is_a_settings_file():
    config = find_server._config()
    assert {8080, 8081, 1234, 11434} <= set(config["ports"]) and config["owners"]["basalt"] == "basalt"


def test_the_guided_setup_names_the_server_right(servers, monkeypatch):
    from src.core.inference.local_setup import discover_loopback_runtimes

    basalt = servers("basalt", MODEL)
    ports(monkeypatch, basalt.port)
    runtimes, step = discover_loopback_runtimes()
    assert step.ok and [(r.provider, r.models) for r in runtimes] == [("basalt", (MODEL,))]


def test_the_model_decides_between_servers():
    one = find_server.FoundServer("a", "basalt", ("x", "y"))
    two = find_server.FoundServer("b", "", ("z",))
    assert find_server.the_one([one, two], "Y") is one and find_server.the_one([one, two], "none") is None
    assert find_server.model_on(one, "Y") == "y" and find_server.model_on(one, "none") == "" and find_server.model_on(two, "none") == "z"


@pytest.mark.asyncio
async def test_another_server_that_is_silent_does_not_change_the_line(chosen, servers, monkeypatch):
    """The background asks every known server, and each answer once took the place of the chosen one."""
    from tui.tui_src.ui.bus import ProviderStatusChangeEvent

    basalt = servers("basalt", MODEL)
    ports(monkeypatch, basalt.port)
    app = AgentApp(working_dir=chosen, trusted=True)
    async with app.run_test(size=(120, 40), notifications=True) as pilot:
        assert await _wait_until(pilot, lambda: app._model_in_use()[0] == "basalt", timeout=20)
        for name in ("mlx_lm", "llama_server"):
            app.post_message(ProviderStatusChangeEvent(provider=name, new_status="disconnected", old_status=""))
        await pilot.pause(0.5)
        line = str(app.query_one("#mode_line").render())
        assert "basalt" in line and "not connected" not in line
        assert "mlx_lm is disconnected" not in visible_text(app)
        app.post_message(ProviderStatusChangeEvent(provider="basalt", new_status="disconnected", old_status=""))
        assert await _wait_until(pilot, lambda: "not connected" in str(app.query_one("#mode_line").render()), timeout=5)

"""TUI-3: the TUI starts with a model that the server has.

The saved model may no longer be the one loaded on the local server.  After
the start, off the UI thread, the bridge asks the active local server for its
models and acts on the answer with the rules of ``served_model.choose``.
Every case here has a fake server; the question never blocks the UI, so the
window appears before the server answers.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.start_view import show_start_view

pytestmark = pytest.mark.asyncio

SAVED = "bundled-default-model"  # the model the TUI starts with
ONLY = "llama-3-8b"  # the only model on the fake server
MANY = ("model-a", "model-b")  # several models on the fake server
DEAD_URL = "http://127.0.0.1:1/v1/models"  # nothing listens: no answer comes
INTERNET = "https://api.example.com/v1/models"  # a server on the internet is not asked


def _check_notices(notices):
    """Only the notices the served-model check could have sent."""
    return [
        text
        for text in notices
        if any(part in text for part in ("Using the model", "Choose one with", "does not have"))
    ]


def _capture_notices(app, monkeypatch):
    notices = []
    notify = app.notify

    def observe(message, **kwargs):
        notices.append(str(message))
        return notify(message, **kwargs)

    monkeypatch.setattr(app, "notify", observe)
    return notices


class _FakeServer:
    """A local HTTP server that lists models — the check's only server."""

    def __init__(self, models, hold=None):
        self.models = list(models)
        self.hold = hold  # when set, answers wait for this event
        self.hits = 0
        self.answered = False
        server = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                server.hits += 1
                if server.hold is not None:
                    server.hold.wait(10)
                body = json.dumps({"data": [{"id": name} for name in server.models]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                server.answered = True

            def log_message(self, *_args):
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self._httpd.server_address[1]}/v1/models"

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def servers():
    made = []

    def make(models, hold=None):
        server = _FakeServer(models, hold=hold)
        made.append(server)
        return server

    yield make
    for server in made:
        server.close()


async def _point_manager_at(monkeypatch, url, models=None):
    """Make the manager's active adapter a fake one at *url*.

    The manager is initialized first — the same ``probe=False`` initialization
    the start does — so the fake is in place before the first worker thread
    reads the manager, and the real adapters are never asked.
    """
    from src.core.inference import llm_manager

    pm = llm_manager.get_provider_manager()
    await pm.initialize(probe=False)
    key = pm.get_active_provider_name()
    assert key, "the isolated test environment has an active provider"
    fake = SimpleNamespace(
        default_model=SAVED,
        _models_endpoints=lambda: [url],
        _headers=dict,
        models=list(models) if models else [SAVED],
    )
    monkeypatch.setitem(pm._providers, key, fake)
    return fake


def _check_done(app):
    return not getattr(app._bridge, "_served_model_check_pending", False)


# ── the saved model is on the server ────────────────────────────────────────


async def test_the_saved_model_is_there_nothing_happens(workspace, monkeypatch, servers):  # noqa: F811
    server = servers([SAVED])
    fake = await _point_manager_at(monkeypatch, server.url)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        assert server.hits == 1
        assert _check_notices(notices) == []  # no message
        assert fake.default_model == SAVED  # no change


# ── not there, the server has exactly one ───────────────────────────────────


async def test_the_only_served_model_is_used_for_the_session(workspace, monkeypatch, servers):  # noqa: F811
    hold = threading.Event()
    server = servers([ONLY], hold=hold)
    fake = await _point_manager_at(monkeypatch, server.url)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: server.hits >= 1, timeout=5)
        saved_before = app._settings.get("default_model")  # the saved choice, mid-question
        hold.set()
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        # One notification says so.
        using = [text for text in notices if ONLY in text]
        assert len(using) == 1 and "Using the model" in using[0]
        # The session uses that one...
        assert fake.default_model == ONLY
        # ...and the saved choice stays as it is.
        assert app._settings.get("default_model") == saved_before


# ── not there, the server has several ───────────────────────────────────────


async def test_several_served_models_change_nothing_and_point_to_slash_model(workspace, monkeypatch, servers):  # noqa: F811
    server = servers(list(MANY))
    fake = await _point_manager_at(monkeypatch, server.url)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        assert server.hits == 1
        pointing = [text for text in notices if "/model" in text]
        assert len(pointing) == 1
        assert "--model" not in pointing[0]  # the TUI chooses with /model
        assert any(name in pointing[0] for name in MANY)  # the offered list is there
        assert fake.default_model == SAVED  # change nothing


# ── traps: no answer, an empty list, a server on the internet ───────────────


async def test_no_answer_changes_nothing(workspace, monkeypatch):  # noqa: F811
    fake = await _point_manager_at(monkeypatch, DEAD_URL)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=10)
        assert _check_notices(notices) == []
        assert fake.default_model == SAVED


async def test_an_empty_list_changes_nothing(workspace, monkeypatch, servers):  # noqa: F811
    server = servers([])
    fake = await _point_manager_at(monkeypatch, server.url)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        assert server.hits == 1
        assert _check_notices(notices) == []
        assert fake.default_model == SAVED


async def test_a_server_on_the_internet_is_not_asked(workspace, monkeypatch, servers):  # noqa: F811
    server = servers([ONLY])  # it exists, but the adapter points at the internet
    fake = await _point_manager_at(monkeypatch, INTERNET)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        assert server.hits == 0  # the question never went out
        assert _check_notices(notices) == []
        assert fake.default_model == SAVED


# ── traps: a choice made during the question; a task that runs ──────────────


async def test_a_choice_made_while_the_question_runs_wins(workspace, monkeypatch, servers):  # noqa: F811
    hold = threading.Event()
    server = servers([ONLY], hold=hold)
    fake = await _point_manager_at(monkeypatch, server.url)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: server.hits >= 1, timeout=5)
        # The user chooses a model while the question runs: this is what the
        # switch does to the adapter.
        fake.default_model = "user-choice"
        hold.set()
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        # The answer is thrown away: the choice stays, nothing is said.
        assert fake.default_model == "user-choice"
        assert _check_notices(notices) == []


async def test_a_running_task_keeps_its_model(workspace, monkeypatch, servers):  # noqa: F811
    hold = threading.Event()
    server = servers([ONLY], hold=hold)
    fake = await _point_manager_at(monkeypatch, server.url)
    app = AgentApp(working_dir=workspace, trusted=True)
    notices = _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        assert await _wait_until(pilot, lambda: server.hits >= 1, timeout=5)
        # A task starts while the question runs; it keeps its model.
        app._bridge._agent_running = True
        hold.set()
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        assert fake.default_model == SAVED
        assert _check_notices(notices) == []


# ── the start is not slower ─────────────────────────────────────────────────


async def test_the_window_appears_before_the_server_answers(workspace, monkeypatch, servers):  # noqa: F811
    hold = threading.Event()
    server = servers([ONLY], hold=hold)
    fake = await _point_manager_at(monkeypatch, server.url)
    app = AgentApp(working_dir=workspace, trusted=True)
    _capture_notices(app, monkeypatch)
    async with app.run_test(size=(155, 60)) as pilot:
        show_start_view(app, False)  # the sidebar belongs to a conversation
        # The window is up while the server has not answered: the start did
        # not wait for the question.
        assert await _wait_until(pilot, lambda: "CONTEXT" in screen_text(app), timeout=10)
        assert await _wait_until(pilot, lambda: server.hits >= 1, timeout=5)
        assert not server.answered
        hold.set()
        # The answer still arrives afterwards, and the session uses it.
        assert await _wait_until(pilot, lambda: _check_done(app), timeout=5)
        assert fake.default_model == ONLY

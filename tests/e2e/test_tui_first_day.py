"""TUI-10 first-day journeys: a stranger's whole first session through keys and mouse only.

Nothing is set from inside the app. Every journey starts from a fresh HOME,
connects a fake OpenAI-protocol server through the real Settings screen, and
then lives out the day: first task with an edit, approve and refuse, stop, go
on, plan and build, open an old conversation, change the model, close. Each
journey runs at 80x24 and 155x60 because the ticket says so.

The harness (fixtures, wait/click/type helpers, the fresh ``workspace``) is
imported from the existing journey modules rather than reinvented; no old test
is removed, so the list of tests that prove the same ground grows, never
shrinks.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401  (autouse: reset core autonomy state)
    focus_input,
    pick_select,
    provider_option_index,
    retry_click,
    screen_text,
    type_text,
    visible_text,
    workspace,  # noqa: F401  (fresh start: empty HOME, git-backed repo)
)
from tui.tui_src.ui.app import AgentApp

pytestmark = pytest.mark.asyncio

# The ticket names both sizes explicitly.
SIZES = [(80, 24), (155, 60)]


# ---------------------------------------------------------------------------
# A fake OpenAI-protocol server the journeys can script.
# ---------------------------------------------------------------------------
def _chat_response(content: str | None, tool_calls: list[dict] | None = None) -> dict:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "model": "local-chat",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if tool_calls else "stop",
                "message": message,
            }
        ],
    }


def _tool_call(name: str, arguments: dict, call_id: str = "call_first_day") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class _FirstDayServer:
    """A thread-safe scripted OpenAI endpoint. Tests push replies; the app
    reaches it only over real HTTP after connecting through the UI."""

    def __init__(self) -> None:
        self.turns: list[list[str]] = []
        self.models: list[str] = []
        self.sizes: dict[str, int] = {}  # what the server says about the context of a model
        self._script: list[dict] = []
        self._lock = threading.Lock()
        self.release = threading.Event()
        self._port = 0

    def script(self, *responses: dict) -> None:
        with self._lock:
            self._script.extend(responses)

    def _next(self) -> dict | None:
        with self._lock:
            if self._script:
                return self._script.pop(0)
        return None

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self._port}/v1"


@pytest.fixture
def first_day_server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")
    server = _FirstDayServer()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _send(self, code: int, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path.split("?")[0].rstrip("/").endswith("/models"):
                body = json.dumps(
                    {
                        "object": "list",
                        "data": [
                            {"id": name, "object": "model", **({"context_length": server.sizes[name]} if name in server.sizes else {})}
                            for name in ("local-chat", "qwen4-35b-a3b", "qwen3.5-9b")
                        ],
                    }
                ).encode()
                self._send(200, body)
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {}
            if not self.path.split("?")[0].rstrip("/").endswith("/chat/completions"):
                self.send_error(404)
                return
            server.models.append(payload.get("model"))
            server.turns.append(
                [m.get("content", "") for m in payload.get("messages", []) if m.get("role") == "user"]
            )
            if not server.release.is_set():
                # Gate the first reply so a "stop" journey can interrupt it.
                server.release.wait(12)
            reply = server._next()
            if reply is None:
                reply = _chat_response("The answer is **forty two**.")
            self._send(200, json.dumps(reply).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        server._port = httpd.server_port
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.release.set()
            httpd.shutdown()
            worker.join(timeout=3)


# ---------------------------------------------------------------------------
# Connect through the real UI: nothing is assigned to the app from inside.
# ---------------------------------------------------------------------------
async def _connect(app: AgentApp, pilot, endpoint: str) -> str:
    """Open Settings, point the operational role at *endpoint*, save. Returns
    the chosen model id. Keys and mouse only; no inner state is touched."""
    assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=10)
    await pilot.press("ctrl+s")
    assert await _wait_until(pilot, lambda: app.screen.__class__.__name__ == "SettingsScreen", timeout=5)
    await pick_select(pilot, "#field_operational_provider", provider_option_index(app, "strata"))
    assert app.screen.query_one("#field_operational_provider").value == "strata"
    await pick_select(pilot, "#field_operational_model", 1)
    model = str(app.screen.query_one("#field_operational_model").value)
    assert model and model != "none"
    await focus_input(app, pilot, "baseurl_strata")
    await pilot.press("end", "ctrl+u", *endpoint)
    await retry_click(pilot, "#save_btn")
    await pilot.pause()
    return model


async def _submit_task(app: AgentApp, pilot, text: str) -> None:
    """Click the input and type a task through real key events."""
    assert await pilot.click("#user_input")
    await type_text(pilot, text)
    await pilot.press("enter")


async def _slash(pilot, command: str) -> None:
    """Type a slash command (``/new``, ``/sessions``, ...) through real keys."""
    assert await pilot.click("#user_input")
    await pilot.press("slash", *[ch for ch in command[1:]], "enter")


async def _allow_pending(app, pilot, timeout: float = 12.0) -> bool:
    """Wait for a gated tool and approve it with Alt+Y."""
    from tui.tui_src.ui.components import ApprovalBar

    bar = app.query_one("#approval_bar", ApprovalBar)
    if not await _wait_until(pilot, lambda: bar.pending_count >= 1, timeout=timeout):
        return False
    await pilot.press("alt+y")
    return True


# ---------------------------------------------------------------------------
# Journeys.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("size", SIZES)
async def test_first_day_connect_and_first_answer(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """A fresh start connects to the fake server through Settings and the very
    first task comes back over real HTTP."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    server.script(_chat_response("Connected. The answer is **forty two**."))

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        model = await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")  # leave Settings back to the chat

        await _submit_task(app, pilot, "what is the answer")
        assert await _wait_until(
            pilot, lambda: "forty two" in screen_text(app), timeout=15
        ), screen_text(app)

        # The route really points at the fake server and was requested over HTTP.
        assert server.models == [model]
        assert any("what is the answer" in c for c in server.turns[0])
        prefs = json.loads((tmp_path / "_tui_data" / "prefs.json").read_text())
        assert prefs["selected_model_provider"] == "strata"
        assert prefs["selected_model_name"] == model


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_task_with_edit(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """The first task of a fresh, UI-connected start really edits the disk: the
    model emits a ``write_file`` tool call over HTTP and the file appears."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    target = workspace / "notes.txt"
    server.script(
        _chat_response(None, [_tool_call("write_file", {"path": "notes.txt", "content": "first day edit"})]),
        _chat_response("I created notes.txt for you."),
    )

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await _submit_task(app, pilot, "create notes.txt")
        # A workspace write auto-runs; approve once if this build gates it too.
        await _allow_pending(app, pilot, timeout=4.0)
        assert await _wait_until(pilot, lambda: target.exists(), timeout=15), screen_text(app)
        assert target.read_text() == "first day edit"
        assert await _wait_until(pilot, lambda: "notes.txt" in visible_text(app), timeout=8)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_approve_and_refuse(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """A gated tool (delete_file) is approved with Alt+Y and refused with Alt+N;
    only the approved one reaches the disk."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    from tui.tui_src.ui.components import ApprovalBar

    server = first_day_server
    server.release.set()

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        bar = app.query_one("#approval_bar", ApprovalBar)

        # Approve a gated delete. The session must make the file first (the
        # read-before-write guardrail refuses a file it has never seen), so the
        # model writes it and then deletes it; the delete is what gates.
        server.script(
            _chat_response(
                None, [_tool_call("write_file", {"path": "doomed_a.txt", "content": "a"}, "call_make_a")]
            ),
            _chat_response(None, [_tool_call("delete_file", {"path": "doomed_a.txt"}, "call_del_a")]),
            _chat_response("Deleted doomed_a.txt."),
        )
        await _submit_task(app, pilot, "make and delete doomed a")
        assert await _allow_pending(app, pilot, timeout=15), "no approval gate appeared"
        assert await _wait_until(pilot, lambda: not (workspace / "doomed_a.txt").exists(), timeout=10)
        assert await _wait_until(pilot, lambda: bar.pending_count == 0, timeout=8)

        # Refuse a second gated delete: the file is made, the delete is denied.
        server.script(
            _chat_response(
                None, [_tool_call("write_file", {"path": "doomed_b.txt", "content": "b"}, "call_make_b")]
            ),
            _chat_response(None, [_tool_call("delete_file", {"path": "doomed_b.txt"}, "call_del_b")]),
            _chat_response("I left doomed_b.txt alone."),
        )
        await _submit_task(app, pilot, "make and delete doomed b")
        assert await _wait_until(pilot, lambda: bar.pending_count >= 1, timeout=15)
        await pilot.press("alt+n")
        assert await _wait_until(pilot, lambda: bar.pending_count == 0, timeout=8)
        await pilot.pause(1.0)
        assert (workspace / "doomed_b.txt").exists(), "a refused delete still removed the file"


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_stop(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """Escape twice stops a turn that is still waiting on the model; the
    interrupted reply never lands on screen."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    # Leave the release unset: the first reply stays in flight, so the turn runs.
    server.script(_chat_response("The answer is **forty two**."))

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await _submit_task(app, pilot, "count the answer")
        assert await _wait_until(pilot, lambda: app.agent_running, timeout=10)
        await pilot.press("escape", "escape")
        assert await _wait_until(pilot, lambda: not app.agent_running, timeout=8)
        await pilot.pause(1.0)
        assert "forty two" not in screen_text(app), "the stopped turn still printed its answer"
        server.release.set()


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_go_on(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """After a finished task the same conversation goes on: a follow-up turn is
    answered and reaches the screen."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    server.script(
        _chat_response(None, [_tool_call("write_file", {"path": "part1.txt", "content": "one"})]),
        _chat_response("Part one is written."),
        _chat_response("Part two is written; here is the rest."),
    )

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await _submit_task(app, pilot, "write part one")
        await _allow_pending(app, pilot, timeout=4.0)
        assert await _wait_until(pilot, lambda: (workspace / "part1.txt").exists(), timeout=12)
        assert await _wait_until(pilot, lambda: "Part one is written" in visible_text(app), timeout=8)

        await _submit_task(app, pilot, "go on")
        assert await _wait_until(pilot, lambda: "Part two is written" in visible_text(app), timeout=12)
        assert any("go on" in c for turn in server.turns for c in turn)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_plan_and_build(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """Shift+Tab shows the plan (reads-only) mode, then a build turn writes the
    file. Both directions go through the keyboard from a fresh start."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    target = workspace / "planned.txt"

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")

        await pilot.press("shift+tab")
        assert await _wait_until(pilot, lambda: "PLAN" in visible_text(app), timeout=5), screen_text(app)

        # Build: leave plan mode and let the write run.
        server.script(
            _chat_response(None, [_tool_call("write_file", {"path": "planned.txt", "content": "built"})]),
            _chat_response("Built planned.txt."),
        )
        await _submit_task(app, pilot, "make planned.txt")
        await _allow_pending(app, pilot, timeout=4.0)
        assert await _wait_until(pilot, lambda: target.exists(), timeout=15), screen_text(app)
        assert target.read_text() == "built"

        await pilot.press("shift+tab")
        assert await _wait_until(pilot, lambda: "BUILD" in visible_text(app), timeout=5), screen_text(app)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_open_old_conversation(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """A finished conversation can be renamed, left with /new, then reopened
    from /sessions with its history back on screen."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    server.script(_chat_response("The first answer was forty two."))

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await _submit_task(app, pilot, "remember this")
        assert await _wait_until(pilot, lambda: "forty two" in visible_text(app), timeout=12)

        await _slash(pilot, "/rename FirstDay")
        await pilot.pause()
        await _slash(pilot, "/new")
        assert await _wait_until(pilot, lambda: not app._bridge.history, timeout=6)

        await _slash(pilot, "/sessions")
        assert await _wait_until(pilot, lambda: "FirstDay" in screen_text(app), timeout=6)
        await pilot.press(*"firstday")
        await pilot.pause()
        assert await pilot.click("#btn_session_resume")
        assert await _wait_until(pilot, lambda: "forty two" in screen_text(app), timeout=8)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_change_model(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """The /model picker switches the operational model; Settings then shows the
    new choice."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        model = await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        assert model == "qwen4-35b-a3b"

        await _slash(pilot, "/model")
        assert await _wait_until(pilot, lambda: app.screen.__class__.__name__ == "ModelScreen", timeout=6)
        await pilot.press(*"qwen3.5")

        def _target_row_listed() -> bool:
            try:
                opt = app.screen.query_one("#models_list")
                return any("qwen3.5-9b" in str(getattr(o, "prompt", o)) for o in opt.options)
            except Exception:
                return False

        # The picker asks the server for its models in the background; until a
        # real row is listed the search has nothing to match and Enter would
        # fall back to using the typed text as the model name.
        assert await _wait_until(pilot, _target_row_listed, timeout=10)
        await pilot.press("enter")
        await pilot.pause()

        # The choice is really live: the operational role now names the other model.
        assert app._settings.get("operational_model") == "qwen3.5-9b"
        assert app._settings.get("operational_provider") == "strata"


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_close(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """Ctrl+Q closes a connected session cleanly."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await pilot.press("ctrl+q")
        await pilot.pause()
        assert app._shutdown_completion is not None, "Ctrl+Q did not begin the shutdown"


# ---------------------------------------------------------------------------
# Break-it inputs: what a real user types that is not in the happy path.
# These are the self-written inputs the day plan asks for; each becomes a test.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("size", SIZES)
async def test_first_day_break_empty_enter(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """Pressing Enter on an empty box must not send a blank message."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await pilot.click("#user_input")
        await pilot.press("enter")
        await pilot.pause(1.0)
        assert not any(not c.strip() for turn in server.turns for c in turn)
        assert not app.agent_running


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_break_whitespace_only(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """A message of only spaces is not a task; it must not be sent."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await pilot.click("#user_input")
        await pilot.press(*"   ")
        await pilot.press("enter")
        await pilot.pause(1.0)
        assert not any(not c.strip() for turn in server.turns for c in turn)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_break_special_characters(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """Unicode, quotes and markup in a task reach the model intact."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    server.script(_chat_response("Handled the special task."))
    task = "compare café and ñ and 日本語"
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await _submit_task(app, pilot, task)
        assert await _wait_until(pilot, lambda: "Handled the special task" in visible_text(app), timeout=12)
        assert any("café" in c and "日本語" in c for turn in server.turns for c in turn)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_break_very_long_task(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """A long task is submitted and answered, not truncated away."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    server.script(_chat_response("Handled the long task."))
    task = "review this change carefully and explain the reasoning " * 12
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await _submit_task(app, pilot, task)
        assert await _wait_until(pilot, lambda: "Handled the long task" in visible_text(app), timeout=15)
        assert any("review this change carefully" in c for turn in server.turns for c in turn)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_break_unknown_slash_command(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """An unknown slash command must not kill the session; a real task after it
    is still answered."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await _slash(pilot, "/notacommand")
        await pilot.pause(1.0)
        server.script(_chat_response("Recovered after the unknown command."))
        await _submit_task(app, pilot, "real task now")
        assert await _wait_until(pilot, lambda: "Recovered" in visible_text(app), timeout=12)


@pytest.mark.parametrize("size", SIZES)
async def test_first_day_break_multiline_task(workspace, tmp_path, first_day_server, monkeypatch, size):  # noqa: F811
    """A task written over two lines (Shift+Enter) submits as one message."""
    import sys

    monkeypatch.setitem(sys.modules, "pyperclip", None)
    server = first_day_server
    server.release.set()
    server.script(_chat_response("Handled the multiline task."))
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        await pilot.click("#user_input")
        await pilot.press(*"summarise", "space", *"the", "space", *"first", "space", *"line")
        await pilot.press("shift+enter")
        await pilot.press(*"and", "space", *"the", "space", *"second", "space", *"line")
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: "Handled the multiline task" in visible_text(app), timeout=12)
        assert any("first" in c and "second" in c for turn in server.turns for c in turn)

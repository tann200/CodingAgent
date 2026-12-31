"""N2: tools, changes and approvals over ACP — a client starts the program
against a scripted server, exactly as in ``test_acp_talk.py`` (copied, never
changed), and lives the journeys of the ticket: yes, session (the second
``git diff`` does not ask, ``git push`` does), no, an unknown option, the app
closing while a question is open, and turbo.  After each no the file is the
same byte for byte.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

import pytest

acp = pytest.importorskip("acp")
from acp import RequestError, schema  # noqa: E402
from acp.stdio import spawn_agent_process  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# The scripted server (the _FirstDayServer pattern, copied from test_acp_talk).
# ---------------------------------------------------------------------------
def _chat_response(content: Optional[str], tool_calls: Optional[list] = None) -> dict:
    """One complete OpenAI chat-completion reply (the first-day pattern)."""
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


def _tool_call(name: str, arguments: dict, call_id: str) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _sse_data(delta: dict) -> str:
    return "data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}) + "\n\n"


class _ScriptedServer:
    """A thread-safe scripted OpenAI endpoint. Tests push replies; the agent
    reaches it only over real HTTP. Every request payload is kept."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self._script: list[dict] = []
        self._lock = threading.Lock()
        self.release = threading.Event()
        self.release.set()
        self.fail_next_n = 0
        self._port = 0
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._worker: Optional[threading.Thread] = None

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # keep the pytest output clean
                pass

            def _respond(self, status: int, body: bytes, content_type: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # a probe may ask for the model list
                if self.path.split("?")[0].rstrip("/").endswith("/models"):
                    self._respond(
                        200,
                        json.dumps({"data": [{"id": "qwen4-35b-a3b"}, {"id": "qwen3.5-9b"}]}).encode(),
                        "application/json",
                    )
                else:
                    self.send_error(404)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    payload = json.loads(raw) if raw else {}
                except ValueError:
                    payload = {}
                if not self.path.split("?")[0].rstrip("/").endswith("/chat/completions"):
                    self.send_error(404)
                    return
                with server._lock:
                    server.requests.append(payload)
                    if server.fail_next_n > 0:
                        server.fail_next_n -= 1
                        fail = True
                    else:
                        fail = False
                if fail:
                    self.send_error(500)
                    return
                if not server.release.is_set():
                    server.release.wait(8)
                with server._lock:
                    reply = server._script.pop(0) if server._script else None
                if reply is None:
                    reply = {"json": _chat_response("The answer is forty two.")}
                if "sse" in reply:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for piece in reply["sse"]:
                        self.wfile.write(_sse_data({"content": piece}).encode())
                        self.wfile.flush()
                        time.sleep(0.15)
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                else:
                    self._respond(200, json.dumps(reply["json"]).encode(), "application/json")

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._port = self._httpd.server_port
        self._worker = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._worker.start()

    def script_json(self, *bodies: dict) -> None:
        with self._lock:
            self._script.extend({"json": body} for body in bodies)

    def script_sse(self, *pieces: str) -> None:
        with self._lock:
            self._script.append({"sse": list(pieces)})

    def fail_next(self, n: int) -> None:
        self.fail_next_n = n

    def shutdown(self) -> None:
        self.release.set()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self._port}/v1"


# ---------------------------------------------------------------------------
# The environment and the client side.
# ---------------------------------------------------------------------------
def _env_for(tmp_path: Path, endpoint: str) -> dict[str, str]:
    """A settings folder in tmp_path that points the agent at *endpoint*."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    data = tmp_path / "_data"
    (data / "sessions").mkdir(parents=True, exist_ok=True)
    prefs = tmp_path / "prefs.json"
    prefs.write_text(
        json.dumps(
            {
                "selected_model_provider": "strata",
                "selected_model_name": "qwen4-35b-a3b",
                "providers": {"strata": {"base_url": endpoint, "api_key": "not a real key"}},
            }
        ),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env.update(
        {
            "CODINGAGENT_PREFS": str(prefs),
            "CODINGAGENT_DATA_DIR": str(data),
            "CODINGAGENT_DISABLE_BACKGROUND_PROBES": "1",
            "CODINGAGENT_OFFLINE_TEST_ISOLATION": "1",
            "HOME": str(home),
            "USERPROFILE": str(home),
            "XDG_DATA_HOME": str(home),
            "XDG_CONFIG_HOME": str(home),
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return env


# The scripted answers a test app gives to questions.
_KIND_FOR = {"once": "allow_once", "session": "allow_always", "no": "reject_once"}


async def _respond(answer: Any, tool_call: Any, options: list) -> Any:
    """One scripted answer to a question.

    ``once``/``session``/``no`` pick the option of that kind; ``hold`` keeps
    the question open; ``made-up`` picks an option the agent never offered;
    anything else that is callable answers for itself.  With no answer left
    the default is a no.
    """
    if callable(answer):
        result = answer(tool_call, options)
        if inspect.isawaitable(result):
            result = await result
        return result
    if answer == "hold":
        # The question stays open: the test closes the app under it.
        await asyncio.Event().wait()
        return schema.RequestPermissionResponse(
            outcome=schema.DeniedOutcome(outcome="cancelled")
        )
    want = _KIND_FOR.get(str(answer))
    for option in options:
        if want is not None and option.kind == want:
            return schema.RequestPermissionResponse(
                outcome=schema.AllowedOutcome(outcome="selected", option_id=option.option_id)
            )
    return schema.RequestPermissionResponse(
        outcome=schema.AllowedOutcome(
            outcome="selected", option_id="an-option-that-does-not-exist"
        )
    )


class _App:
    """The client side: collects what the agent streams, records every tool
    call update and every permission question, and answers from a script."""

    def __init__(self) -> None:
        self.conn: Any = None
        self.messages: list[str] = []
        self.thoughts: list[str] = []
        self.tool_updates: list[Any] = []
        self.permissions: list[tuple[str, Any, list]] = []
        self.answers: list[Any] = []
        self._lock = threading.Lock()

    def on_connect(self, conn: Any) -> None:
        self.conn = conn

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        kind = getattr(update, "session_update", "")
        with self._lock:
            if kind in ("tool_call", "tool_call_update"):
                self.tool_updates.append(update)
                return
        text = getattr(getattr(update, "content", None), "text", None)
        if text is None:
            return
        with self._lock:
            if kind == "agent_thought_chunk":
                self.thoughts.append(text)
            else:
                self.messages.append(text)

    def script_answer(self, *answers: Any) -> None:
        with self._lock:
            self.answers.extend(answers)

    async def request_permission(
        self, session_id: str, tool_call: Any, options: list, **_: Any
    ) -> Any:
        with self._lock:
            self.permissions.append((session_id, tool_call, options))
            answer = self.answers.pop(0) if self.answers else "no"
        return await _respond(answer, tool_call, options)

    def answer(self) -> str:
        with self._lock:
            return "".join(self.messages)


async def _wait_until(predicate: Callable[[], bool], timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return bool(predicate())


class _Harness:
    def __init__(
        self, conn: Any, process: Any, app: _App, server: _ScriptedServer, repo: Path
    ) -> None:
        self.conn = conn
        self.process = process
        self.app = app
        self.server = server
        self.repo = repo
        self.session_id = ""

    async def start_session(self, cwd: Optional[Path] = None, mcp_servers: Optional[list] = None):
        resp = await self.conn.new_session(cwd=str(cwd or self.repo), mcp_servers=mcp_servers or [])
        self.session_id = resp.session_id
        return resp

    async def say(self, text: str):
        return await self.conn.prompt(
            session_id=self.session_id, prompt=[schema.TextContentBlock(type="text", text=text)]
        )


@asynccontextmanager
async def _agent(tmp_path: Path, *, trusted: bool = False) -> AsyncIterator[_Harness]:
    """Start ``python -m src.main acp`` as a program; initialize it; yield a harness."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    server = _ScriptedServer()
    server.start()
    app = _App()
    env = _env_for(tmp_path, server.endpoint)
    args = [sys.executable, "-m", "src.main", "acp", "--workdir", str(repo)]
    if trusted:
        args.append("--trusted")
    try:
        async with spawn_agent_process(app, *args, env=env, cwd=str(ROOT)) as (conn, process):
            init = await conn.initialize(protocol_version=1)
            assert init.protocol_version == 1
            yield _Harness(conn, process, app, server, repo)
    finally:
        server.release.set()
        server.shutdown()


# ---------------------------------------------------------------------------
# Reading what the app received.
# ---------------------------------------------------------------------------
def _system_message(request: dict) -> Optional[str]:
    for message in request.get("messages", []):
        if isinstance(message, dict) and message.get("role") == "system":
            return str(message.get("content", ""))
    return None


def _tool_messages(request: dict) -> list[str]:
    return [
        str(m.get("content", ""))
        for m in request.get("messages", [])
        if isinstance(m, dict) and m.get("role") == "tool"
    ]


def _diff_blocks(app: _App) -> list[Any]:
    blocks: list[Any] = []
    for update in app.tool_updates:
        for block in getattr(update, "content", None) or []:
            if getattr(block, "type", "") == "diff":
                blocks.append(block)
    return blocks


def _option_by_kind(options: list, kind: str) -> Optional[Any]:
    for option in options:
        if option.kind == kind:
            return option
    return None


# ---------------------------------------------------------------------------
# The named cases of the ticket.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_yes_lets_the_tool_run(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            target = h.repo / "note.txt"
            target.write_text("the first bytes\n", encoding="utf-8")
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call("read_file", {"path": "note.txt"}, "call_yes_read"),
                        _tool_call("delete_file", {"path": "note.txt"}, "call_yes_del"),
                    ],
                ),
                _chat_response("The note is gone."),
            )
            h.app.script_answer("once")
            resp = await h.say("delete the note")
            assert resp.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1, "delete_file asked once"
            assert not target.exists(), "the tool ran: the file is gone"
            assert await _wait_until(lambda: "The note is gone." in h.app.answer())


@pytest.mark.asyncio
async def test_a_session_yes_covers_the_same_command_and_no_other(tmp_path: Path) -> None:
    async with asyncio.timeout(150):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            # 1. A look into the project needs no question at all.
            h.server.script_json(
                _chat_response(None, [_tool_call("bash", {"command": "git diff"}, "call_s_diff1")]),
                _chat_response("First look done."),
                _chat_response(None, [_tool_call("bash", {"command": "git fetch"}, "call_s_fetch1")]),
                _chat_response("Fetched."),
                _chat_response(None, [_tool_call("bash", {"command": "git fetch"}, "call_s_fetch2")]),
                _chat_response("Fetched again."),
                _chat_response(None, [_tool_call("bash", {"command": "git diff"}, "call_s_diff2")]),
                _chat_response("Second look done."),
                _chat_response(None, [_tool_call("bash", {"command": "git push"}, "call_s_push1")]),
                _chat_response("Pushed."),
            )
            h.app.script_answer("session", "no")
            # 2. git diff: no question.
            first = await h.say("look at the diff")
            assert first.stop_reason == "end_turn"
            assert h.app.permissions == [], "a read does not ask"
            # 3. git fetch: a question; a yes for the session.
            second = await h.say("fetch from the remote")
            assert second.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1
            _sid, _tc, options = h.app.permissions[0]
            session_option = _option_by_kind(options, "allow_always")
            assert session_option is not None, "bash carries the session option"
            assert session_option.name == "Yes, every `git fetch` in this session"
            # 4. The second git fetch: the session yes covers it, no question.
            third = await h.say("fetch again")
            assert third.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1, "the session yes covered the second git fetch"
            # 5. A second git diff: still no question.
            fourth = await h.say("look at the diff again")
            assert fourth.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1, "the second git diff does not ask"
            # 6. git push: a different command — it does ask.
            fifth = await h.say("push it")
            assert fifth.stop_reason == "end_turn"
            assert len(h.app.permissions) == 2, "git push does ask"
            _sid, _tc, push_options = h.app.permissions[1]
            push_session = _option_by_kind(push_options, "allow_always")
            assert push_session is not None
            assert push_session.name == "Yes, every `git push` in this session"


@pytest.mark.asyncio
async def test_no_leaves_the_file_the_same_byte_for_byte(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            target = h.repo / "note.txt"
            target.write_text("the same bytes\n", encoding="utf-8")
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call("read_file", {"path": "note.txt"}, "call_no_read"),
                        _tool_call("delete_file", {"path": "note.txt"}, "call_no_del"),
                    ],
                ),
                _chat_response("It stays."),
            )
            h.app.script_answer("no")
            resp = await h.say("delete the note")
            assert resp.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1
            assert target.exists(), "the tool did not run"
            assert target.read_text(encoding="utf-8") == "the same bytes\n"
            # The model was told about the denial.
            assert await _wait_until(
                lambda: any(
                    "denied" in content
                    for req in h.server.requests
                    for content in _tool_messages(req)
                )
            )


@pytest.mark.asyncio
async def test_an_unknown_option_is_a_no(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            target = h.repo / "note.txt"
            target.write_text("the same bytes\n", encoding="utf-8")
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call("read_file", {"path": "note.txt"}, "call_u_read"),
                        _tool_call("delete_file", {"path": "note.txt"}, "call_u_del"),
                    ],
                ),
                _chat_response("It stays."),
            )
            h.app.script_answer("made-up")
            resp = await h.say("delete the note")
            assert resp.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1
            assert target.exists(), "an unknown option is a no: the file stays"
            assert target.read_text(encoding="utf-8") == "the same bytes\n"


@pytest.mark.asyncio
async def test_the_app_closes_while_the_question_is_open(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response(None, [_tool_call("bash", {"command": "git push"}, "call_gone")]),
                _chat_response("Never mind."),
            )
            h.app.script_answer("hold")
            waiting = asyncio.create_task(h.say("push it"))
            assert await _wait_until(lambda: bool(h.app.permissions), timeout=30)
            # The question is open; now the app is gone.
            await h.conn.close()
            stdin = h.process.stdin
            if stdin is not None:
                stdin.close()
            await asyncio.wait_for(h.process.wait(), 15)
            assert h.process.returncode == 0, "the program ends within fifteen seconds"
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)


@pytest.mark.asyncio
async def test_turbo_answers_nothing(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            await h.conn.set_session_mode(session_id=h.session_id, mode_id="turbo")
            h.server.script_json(
                _chat_response(None, [_tool_call("bash", {"command": "git push"}, "call_turbo")]),
                _chat_response("Done without asking."),
            )
            resp = await h.say("push it")
            assert resp.stop_reason == "end_turn"
            assert h.app.permissions == [], "turbo: nothing is a question"
            assert await _wait_until(lambda: "Done without asking." in h.app.answer())


# ---------------------------------------------------------------------------
# Five inputs of my own that a real user would have.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_the_untrusted_folder_is_asked_once_and_a_no_keeps_working(
    tmp_path: Path,
) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:  # no --trusted
            await h.start_session()
            h.server.script_json(
                _chat_response("Works on."),
                _chat_response("Still works on."),
            )
            h.app.script_answer("no")
            first = await h.say("hello")
            assert first.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1, "the folder question is asked once"
            _sid, tool_call, options = h.app.permissions[0]
            assert tool_call.title == (
                "Do you trust this folder? Its settings, hooks and skills then count."
            )
            assert _option_by_kind(options, "reject_once") is not None
            assert await _wait_until(lambda: "Works on." in h.app.answer())
            # Without a yes it stays untrusted and works on: no second question.
            second = await h.say("hello again")
            assert second.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1, "the question is not asked twice"
            assert await _wait_until(lambda: "Still works on." in h.app.answer())


@pytest.mark.asyncio
async def test_a_yes_to_trust_makes_the_question_stop(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:  # no --trusted
            await h.start_session()
            h.server.script_json(
                _chat_response("Trusted work."),
                _chat_response("More trusted work."),
            )
            h.app.script_answer("once")
            first = await h.say("hello")
            assert first.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1
            assert await _wait_until(lambda: "Trusted work." in h.app.answer())
            second = await h.say("hello again")
            assert second.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1, "a yes to trust ends the questions"
            assert await _wait_until(lambda: "More trusted work." in h.app.answer())


@pytest.mark.asyncio
async def test_the_session_option_says_what_it_covers(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            resp = await h.start_session()
            modes = resp.modes
            assert modes is not None
            assert modes.current_mode_id == "build"
            assert [m.id for m in modes.available_modes] == ["build", "plan", "turbo"]
            # A bad mode is refused with an error, not a crash.
            with pytest.raises(RequestError):
                await h.conn.set_session_mode(session_id=h.session_id, mode_id="bogus")
            # The options of a bash question: once, session, no.
            h.server.script_json(
                _chat_response(None, [_tool_call("bash", {"command": "git fetch"}, "call_opts")]),
                _chat_response("Done."),
            )
            h.app.script_answer("no")
            await h.say("fetch")
            assert len(h.app.permissions) == 1
            _sid, _tc, options = h.app.permissions[0]
            kinds = [o.kind for o in options]
            assert kinds == ["allow_once", "allow_always", "reject_once"]
            assert [o.name for o in options] == [
                "Yes, just this once",
                "Yes, every `git fetch` in this session",
                "No",
            ]


@pytest.mark.asyncio
async def test_delete_file_has_the_session_option_and_it_covers_deletes(
    tmp_path: Path,
) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            target = h.repo / "note.txt"
            target.write_text("first\n", encoding="utf-8")
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call("read_file", {"path": "note.txt"}, "call_ds_read1"),
                        _tool_call("delete_file", {"path": "note.txt"}, "call_ds_del1"),
                    ],
                ),
                _chat_response("Gone."),
                _chat_response(
                    None,
                    [
                        _tool_call("read_file", {"path": "note.txt"}, "call_ds_read2"),
                        _tool_call("delete_file", {"path": "note.txt"}, "call_ds_del2"),
                    ],
                ),
                _chat_response("Gone again."),
            )
            h.app.script_answer("session")
            first = await h.say("delete the note")
            assert first.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1
            _sid, _tc, options = h.app.permissions[0]
            session_option = _option_by_kind(options, "allow_always")
            assert session_option is not None, "delete_file carries the session option"
            assert not target.exists()
            # The second delete: the session yes covers it, no question.
            target.write_text("second\n", encoding="utf-8")
            second = await h.say("delete it again")
            assert second.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1, "the session yes covered the second delete"
            assert not target.exists()


@pytest.mark.asyncio
async def test_a_write_without_a_question_arrives_as_a_diff(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            target = h.repo / "note.txt"
            target.write_bytes("before the change\n".encode("utf-8"))
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call("read_file", {"path": "note.txt"}, "call_d_read"),
                        _tool_call(
                            "write_file",
                            {"path": "note.txt", "content": "after the change\n"},
                            "call_d_write",
                        ),
                    ],
                ),
                _chat_response("Written."),
            )
            resp = await h.say("change the note")
            assert resp.stop_reason == "end_turn"
            assert h.app.permissions == [], "a write in the workspace does not ask"
            assert target.read_text(encoding="utf-8") == "after the change\n"
            assert await _wait_until(lambda: bool(_diff_blocks(h.app)))
            diff = _diff_blocks(h.app)[0]
            assert diff.path.replace("\\", "/").endswith("note.txt")
            assert diff.old_text == "before the change\n"
            assert diff.new_text == "after the change\n"


@pytest.mark.asyncio
async def test_plan_mode_changes_the_prompt_the_model_gets(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response("Built."),
                _chat_response("Planned."),
            )
            await h.say("first")
            assert await _wait_until(lambda: len(h.server.requests) >= 1)
            build_sys = _system_message(h.server.requests[-1])
            await h.conn.set_session_mode(session_id=h.session_id, mode_id="plan")
            await h.conn.set_session_mode(session_id=h.session_id, mode_id="build")
            await h.conn.set_session_mode(session_id=h.session_id, mode_id="plan")
            await h.say("second")
            assert await _wait_until(lambda: len(h.server.requests) >= 2)
            plan_sys = _system_message(h.server.requests[-1])
            assert build_sys is not None, "the system prompt is on the wire"
            assert plan_sys is not None
            assert build_sys != plan_sys, "plan mode did not change the prompt"

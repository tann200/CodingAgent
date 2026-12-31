"""N1: ``codingagent acp`` talks — a client starts the program against a scripted server.

The client pattern is copied from ``tests/unit/test_acp_stdio.py`` (a client starts
the agent as a program and speaks the protocol over pipes); the scripted server is
the ``_FirstDayServer`` pattern from ``tests/e2e/test_tui_first_day.py`` (copied,
never changed): the agent reaches a fake OpenAI-protocol server over real HTTP and
a settings folder in ``tmp_path`` points it there. Every case is a journey a real
user lives: talk, stop, a tool that prints, a wrong folder, a closed window, a
secret cut in two by the stream.
"""
from __future__ import annotations

import asyncio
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
# The scripted server (the _FirstDayServer pattern, copied).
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


def _tool_call(name: str, arguments: dict, call_id: str = "call_n1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _sse_data(delta: dict) -> str:
    return "data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}) + "\n\n"


class _ScriptedServer:
    """A thread-safe scripted OpenAI endpoint. Tests push replies; the agent
    reaches it only over real HTTP. Every request payload is kept so a test can
    read what the model was asked. ``release`` gates the answers (unset: the
    first reply stays in flight). ``fail_next`` answers with a 500 that many
    times."""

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


class _App:
    """The client side: collects what the agent streams."""

    def __init__(self) -> None:
        self.conn: Any = None
        self.messages: list[str] = []
        self.thoughts: list[str] = []
        self._lock = threading.Lock()

    def on_connect(self, conn: Any) -> None:
        self.conn = conn

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        kind = getattr(update, "session_update", "")
        text = getattr(getattr(update, "content", None), "text", None)
        if text is None:
            return
        with self._lock:
            if kind == "agent_thought_chunk":
                self.thoughts.append(text)
            else:
                self.messages.append(text)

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
    def __init__(self, conn: Any, process: Any, app: _App, server: _ScriptedServer, repo: Path) -> None:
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
            assert init.agent_info is not None
            assert init.agent_info.name == "codingagent"
            assert init.agent_info.title == "CodingAgent"
            assert init.agent_info.version  # the real version, or the honest "dev"
            yield _Harness(conn, process, app, server, repo)
    finally:
        server.release.set()
        server.shutdown()


# ---------------------------------------------------------------------------
# The named cases of the ticket.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_two_prompts_and_the_second_request_holds_the_first_question(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(_chat_response("First answer."), _chat_response("Second answer."))
            first = await h.say("What is 2 + 2?")
            assert first.stop_reason == "end_turn"
            assert await _wait_until(lambda: "First answer." in h.app.answer())
            after_first = len(h.server.requests)
            second = await h.say("And 3 + 3?")
            assert second.stop_reason == "end_turn"
            assert await _wait_until(lambda: "Second answer." in h.app.answer())
            held = any(
                any(
                    m.get("role") == "user" and "What is 2 + 2?" in str(m.get("content", ""))
                    for m in req.get("messages", [])
                    if isinstance(m, dict)
                )
                for req in h.server.requests[after_first:]
            )
            assert held, "the second prompt lost the first question"


@pytest.mark.asyncio
async def test_stop_during_an_answer(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_sse(*([f"word{i} " for i in range(20)]))
            waiting = asyncio.create_task(h.say("count for me"))
            assert await _wait_until(lambda: bool(h.app.answer()), timeout=30)
            asked = time.monotonic()
            await h.conn.cancel(session_id=h.session_id)
            resp = await asyncio.wait_for(waiting, 30)
            assert resp.stop_reason == "cancelled"
            assert time.monotonic() - asked < 20


@pytest.mark.asyncio
async def test_a_tool_that_prints_does_not_break_the_protocol(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path, trusted=True) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response(None, [_tool_call("bash", {"command": "echo hello"}, "call_echo_1")]),
                _chat_response("The tool said hello."),
            )
            resp = await h.say("say hello with a tool")
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "The tool said hello." in h.app.answer())
            # the tool ran: its printed output went back to the model, and the
            # protocol stream stayed clean (the answer above arrived over it).
            tool_results = [
                m
                for req in h.server.requests
                for m in req.get("messages", [])
                if isinstance(m, dict) and m.get("role") == "tool"
            ]
            assert any("hello" in str(m.get("content", "")) for m in tool_results)


@pytest.mark.asyncio
async def test_a_folder_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            with pytest.raises(RequestError):
                await h.conn.new_session(cwd=str(tmp_path / "nope"), mcp_servers=[])


@pytest.mark.asyncio
async def test_another_folder_is_refused_and_the_first_session_goes_on(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            other = tmp_path / "other"
            other.mkdir()
            h.server.script_json(_chat_response("Still here."))
            with pytest.raises(RequestError) as excinfo:
                await h.conn.new_session(cwd=str(other), mcp_servers=[])
            assert (
                "One CodingAgent works on one project. Start another one for this folder."
                in str(excinfo.value)
            )
            resp = await h.say("are you there?")
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "Still here." in h.app.answer())


@pytest.mark.asyncio
async def test_the_app_is_closed_in_the_middle_of_a_run(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_sse(*([f"word{i} " for i in range(20)]))
            waiting = asyncio.create_task(h.say("count for me"))
            assert await _wait_until(lambda: bool(h.app.answer()), timeout=30)
            await h.conn.close()  # the app is gone mid-run
            # The app's end of the pipe closes with it: that EOF is the signal.
            stdin = h.process.stdin
            if stdin is not None:
                stdin.close()
            await asyncio.wait_for(h.process.wait(), 10)
            assert h.process.returncode == 0, "the program ends within ten seconds"
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_made_up_key_in_two_chunks_does_not_arrive(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            # The key is cut in two by the chunks: neither chunk alone holds it.
            h.server.script_sse("The key is sk-notarealsecretkey", "0000000000 for the docs.")
            resp = await h.say("repeat the key")
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: bool(h.app.answer()))
            answer = h.app.answer()
            assert "sk-notarealsecretkey0000000000" not in answer
            assert "[REDACTED]" in answer


# ---------------------------------------------------------------------------
# Five inputs of my own that a real user would have.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_user_asks_in_unicode_and_the_answer_arrives_intact(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(_chat_response("It is Ankara. \U0001F1F7\U0001F1F7"))
            resp = await h.say("What is the capital of T\u00fcrkiye? \U0001F1F7\U0001F1F7")
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "Ankara" in h.app.answer())
            assert "\U0001F1F7\U0001F1F7" in h.app.answer()
            assert any("T\u00fcrkiye" in json.dumps(req, ensure_ascii=False) for req in h.server.requests)


@pytest.mark.asyncio
async def test_a_user_attaches_an_image_and_gets_words_not_an_error(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            resp = await h.conn.prompt(
                session_id=h.session_id,
                prompt=[
                    schema.ImageContentBlock(
                        type="image",
                        data="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
                        mime_type="image/png",
                    )
                ],
            )
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "cannot read" in h.app.answer())
            assert not h.server.requests, "the model was asked about an image it cannot see"


@pytest.mark.asyncio
async def test_a_user_reopens_the_same_folder_and_starts_clean(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            first_id = (await h.start_session()).session_id
            h.server.script_json(_chat_response("Old session."))
            resp = await h.say("hello")
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "Old session." in h.app.answer())
            second = await h.start_session()  # the same folder again
            assert second.session_id and second.session_id != first_id
            h.server.script_json(_chat_response("Fresh start."))
            resp2 = await h.conn.prompt(
                session_id=second.session_id,
                prompt=[schema.TextContentBlock(type="text", text="hello again")],
            )
            assert resp2.stop_reason == "end_turn"
            assert await _wait_until(lambda: "Fresh start." in h.app.answer())
            last = h.server.requests[-1]
            contents = [
                str(m.get("content")) for m in last.get("messages", []) if isinstance(m, dict)
            ]
            assert any("hello again" in c for c in contents)
            assert not any(
                "Old session." in c for c in contents
            ), "the new session kept the old conversation"


@pytest.mark.asyncio
async def test_two_prompts_at_once_the_second_gets_an_error_and_the_first_goes_on(
    tmp_path: Path,
) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(_chat_response("First answer."))
            h.server.release.clear()  # the first answer waits until the second prompt was refused
            first = asyncio.create_task(h.say("question one"))
            assert await _wait_until(lambda: len(h.server.requests) == 1)
            second = asyncio.create_task(h.say("question two"))
            with pytest.raises(RequestError):
                await second
            h.server.release.set()
            resp = await asyncio.wait_for(first, 60)
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "First answer." in h.app.answer())


@pytest.mark.asyncio
async def test_a_model_server_error_does_not_kill_the_program(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.fail_next(1)
            resp = await h.say("hello")
            assert resp.stop_reason == "end_turn"
            h.server.script_json(_chat_response("Recovered answer."))
            resp2 = await h.say("hello again")
            assert resp2.stop_reason == "end_turn"
            assert await _wait_until(lambda: "Recovered answer." in h.app.answer())


# ---------------------------------------------------------------------------
# The package boundary and the run exception, in process.
# ---------------------------------------------------------------------------
def test_without_the_package_one_sentence_on_stderr_and_exit_two(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from src.acp_server.run import run_acp

    monkeypatch.setitem(sys.modules, "acp", None)
    rc = run_acp(None, None, [])  # type: ignore[arg-type]
    assert rc == 2
    err = capsys.readouterr().err
    assert 'pip install "codingagent[app]"' in err
    assert len(err.strip().splitlines()) == 1, "one sentence on stderr"


def test_mcp_servers_in_the_request_are_not_started_and_one_line_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from src.acp_server.agent import CodingAgentServer

    server = CodingAgentServer(workdir=None, trusted=None)
    resp = asyncio.run(
        server.new_session(
            cwd=str(tmp_path),
            mcp_servers=[{"type": "http", "name": "demo", "url": "http://127.0.0.1:9/mcp"}],
        )
    )
    assert resp.session_id
    err = capsys.readouterr().err
    assert sum(1 for line in err.splitlines() if "not started" in line) == 1
    assert server._orchestrator is not None


def test_an_exception_in_the_run_becomes_a_redacted_message_and_the_program_goes_on(
    tmp_path: Path,
) -> None:
    from src.acp_server.agent import CodingAgentServer

    server = CodingAgentServer(workdir=None, trusted=None)

    class _StubBus:
        def subscribe(self, name: str, cb: Any) -> None:
            pass

        def unsubscribe(self, name: str, cb: Any) -> None:
            pass

    class _StubOrchestrator:
        msg_mgr = None
        stream_responses: Any = False
        event_bus = _StubBus()
        _gate_closed = None

        def run_agent_once(self, **kwargs: Any) -> dict:
            raise ValueError("the server said sk-notarealsecretkey0000000000 is bad")

    class _StubConn:
        def __init__(self) -> None:
            self.updates: list[Any] = []

        async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
            self.updates.append(update)

    async def go():
        conn = _StubConn()
        server.on_connect(conn)
        server._loop = asyncio.get_running_loop()
        server._orchestrator = _StubOrchestrator()
        server._session_id = "s-stub"
        server._session_dir = str(tmp_path)
        first = await server.prompt(
            "s-stub", [schema.TextContentBlock(type="text", text="do a thing")]
        )
        second = await server.prompt(
            "s-stub", [schema.TextContentBlock(type="text", text="do another thing")]
        )
        return first, second, conn

    first, second, conn = asyncio.run(go())
    assert first.stop_reason == "end_turn"
    assert second.stop_reason == "end_turn", "the program goes on"
    texts = [
        getattr(getattr(u, "content", None), "text", "") for u in conn.updates
    ]
    joined = "".join(texts)
    assert "sk-notarealsecretkey0000000000" not in joined
    assert "[REDACTED]" in joined
    assert "ValueError" in joined

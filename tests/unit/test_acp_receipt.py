"""N7: questions and the receipt over ACP — a client starts the program
against a scripted server (the _FirstDayServer pattern, copied from
``test_acp_talk.py``/``test_acp_approvals.py``, never changed) and lives the
journeys of the ticket: a question with choices comes back as the chosen
one, a question without choices goes on with an assumption, a closed app
cancels the run, a run with a failing check says "Not finished", the
receipt data rides in the response's ``_meta``, and every model call
reports the context size.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import sys
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Iterator, Optional

import pytest

acp = pytest.importorskip("acp")
from acp import schema  # noqa: E402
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


def _with_usage(reply: dict, total: int = 150) -> dict:
    """The same reply with the token usage a real server reports."""
    reply["usage"] = {
        "prompt_tokens": total,
        "completion_tokens": 30,
        "total_tokens": total + 30,
    }
    return reply


def _tool_call(name: str, arguments: dict, call_id: str) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class _ScriptedServer:
    """A thread-safe scripted OpenAI endpoint. Tests push replies; the agent
    reaches it only over real HTTP. Every request payload is kept."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self._script: list[dict] = []
        self._lock = threading.Lock()
        self.release = threading.Event()
        self.release.set()
        self._port = 0
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._worker: Optional[threading.Thread] = None

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # keep the pytest output clean
                pass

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
                if not server.release.is_set():
                    server.release.wait(8)
                with server._lock:
                    reply = server._script.pop(0) if server._script else None
                if reply is None:
                    reply = _chat_response("The answer is forty two.")
                body = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._port = self._httpd.server_port
        self._worker = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._worker.start()

    def script_json(self, *bodies: dict) -> None:
        with self._lock:
            self._script.extend(bodies)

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


def _pick(name: str) -> Callable[[Any, list], Any]:
    """An answer that chooses the option with that name."""

    def _answer(_tool_call: Any, options: list) -> Any:
        for option in options:
            if option.name == name:
                return schema.RequestPermissionResponse(
                    outcome=schema.AllowedOutcome(outcome="selected", option_id=option.option_id)
                )
        raise AssertionError(f"the agent never offered an option named {name!r}")

    return _answer


def _skip() -> Callable[[Any, list], Any]:
    """An answer that chooses the Skip option."""

    def _answer(_tool_call: Any, options: list) -> Any:
        for option in options:
            if option.kind == "reject_once":
                return schema.RequestPermissionResponse(
                    outcome=schema.AllowedOutcome(outcome="selected", option_id=option.option_id)
                )
        raise AssertionError("the agent never offered a Skip option")

    return _answer


async def _respond(answer: Any, tool_call: Any, options: list) -> Any:
    """One scripted answer to a question. ``hold`` keeps the question open."""
    if callable(answer):
        result = answer(tool_call, options)
        if inspect.isawaitable(result):
            result = await result
        return result
    if answer == "hold":
        await asyncio.Event().wait()
        return schema.RequestPermissionResponse(outcome=schema.DeniedOutcome(outcome="cancelled"))
    return schema.RequestPermissionResponse(outcome=schema.DeniedOutcome(outcome="cancelled"))


class _App:
    """The client side: collects what the agent streams, every tool call
    update, every permission question, every usage update, and answers from
    a script."""

    def __init__(self) -> None:
        self.conn: Any = None
        self.messages: list[str] = []
        self.thoughts: list[str] = []
        self.tool_updates: list[Any] = []
        self.permissions: list[tuple[str, Any, list]] = []
        self.usage_updates: list[Any] = []
        self.answers: list[Any] = []
        self._lock = threading.Lock()

    def on_connect(self, conn: Any) -> None:
        self.conn = conn

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        kind = getattr(update, "session_update", "")
        with self._lock:
            if kind == "usage_update":
                self.usage_updates.append(update)
                return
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
            answer = self.answers.pop(0) if self.answers else "hold"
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

    async def start_session(self, cwd: Optional[Path] = None):
        resp = await self.conn.new_session(cwd=str(cwd or self.repo), mcp_servers=[])
        self.session_id = resp.session_id
        return resp

    async def say(self, text: str):
        return await self.conn.prompt(
            session_id=self.session_id, prompt=[schema.TextContentBlock(type="text", text=text)]
        )


@asynccontextmanager
async def _agent(tmp_path: Path, *, trusted: bool = True) -> AsyncIterator[_Harness]:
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
def _tool_messages(request: dict) -> list[str]:
    return [
        str(m.get("content", ""))
        for m in request.get("messages", [])
        if isinstance(m, dict) and m.get("role") == "tool"
    ]


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)


#: The made-up test key — never a real one.
FAKE_KEY = "sk-notarealsecretkey0000000000"


# ---------------------------------------------------------------------------
# The named cases of the ticket.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_question_with_three_choices_comes_back_as_the_chosen_one(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(
                _with_usage(
                    _chat_response(
                        None,
                        [
                            _tool_call(
                                "ask_user",
                                {
                                    "question": "Which one should I take?",
                                    "choices": ["alpha", "beta", "gamma"],
                                },
                                "call_q3",
                            )
                        ],
                    )
                ),
                _with_usage(_chat_response("The chosen one is noted.")),
            )
            h.app.script_answer(_pick("beta"))
            resp = await h.say("help me choose")
            assert resp.stop_reason == "end_turn"
            # One question with one option per choice and a Skip.
            assert len(h.app.permissions) == 1
            _sid, _asked, options = h.app.permissions[0]
            assert _asked.title == "Which one should I take?"
            assert [o.name for o in options] == ["alpha", "beta", "gamma", "Skip"]
            assert [o.kind for o in options] == [
                "allow_once",
                "allow_once",
                "allow_once",
                "reject_once",
            ]
            # The chosen one comes back to the model as its answer.
            assert await _wait_until(
                lambda: any(
                    '"answer": "beta"' in content
                    for req in h.server.requests
                    for content in _tool_messages(req)
                )
            )
            assert await _wait_until(lambda: "The chosen one is noted." in h.app.answer())


@pytest.mark.asyncio
async def test_a_run_with_a_failing_check_says_not_finished(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            target = h.repo / "note.txt"
            # A changed file that holds the made-up key fails the security
            # check: a run with a failing check.
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call(
                            "write_file",
                            {"path": "note.txt", "content": f'api_key = "{FAKE_KEY}"\n'},
                            "call_r_write",
                        )
                    ],
                ),
                _chat_response("The note is written."),
                _chat_response("The note is written."),
            )
            resp = await h.say("change the note")
            assert resp.stop_reason == "end_turn"
            # The failed run rolled its change back.
            assert not target.exists()
            # The receipt is short text after the answer, in the words of
            # the terminal: a run that did not finish says so, and names the
            # failing check.
            assert await _wait_until(
                lambda: len(h.app.messages) >= 2 and "Not finished" in h.app.messages[-1],
                timeout=60,
            )
            receipt = h.app.messages[-1]
            assert "Not finished" in receipt
            assert "Failed" in receipt and "security" in receipt
            assert h.app.answer().count("Not finished") == 1  # the receipt says it once


@pytest.mark.asyncio
async def test_the_app_closes_while_a_question_is_open_the_run_is_cancelled(
    tmp_path: Path,
) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call(
                            "ask_user",
                            {"question": "Which one?", "choices": ["a", "b", "c"]},
                            "call_gone",
                        )
                    ],
                ),
                _chat_response("Never mind."),
            )
            h.app.script_answer("hold")
            waiting = asyncio.create_task(h.say("choose"))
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


# ---------------------------------------------------------------------------
# Five inputs of my own that a real user would have.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_question_without_choices_goes_on_with_an_assumption(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response(
                    None,
                    [_tool_call("ask_user", {"question": "Which approach do you prefer?"}, "call_q1")],
                ),
                _chat_response("Going on with the assumption."),
            )
            resp = await h.say("fix it")
            assert resp.stop_reason == "end_turn"
            assert h.app.permissions == [], "no choices: no question is asked, the run goes on"
            # The question arrives as a message; the run is not held.
            assert await _wait_until(
                lambda: any("Which approach do you prefer?" in m for m in h.app.messages)
            )
            assert await _wait_until(lambda: "Going on with the assumption." in h.app.answer())
            # The model was told the question was dismissed and goes on.
            assert await _wait_until(
                lambda: any(
                    "dismissed" in content
                    for req in h.server.requests
                    for content in _tool_messages(req)
                )
            )


@pytest.mark.asyncio
async def test_skip_goes_on_with_an_assumption(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call(
                            "ask_user",
                            {"question": "Which one?", "choices": ["a", "b"]},
                            "call_skip",
                        )
                    ],
                ),
                _chat_response("On with the assumption."),
            )
            h.app.script_answer(_skip())
            resp = await h.say("choose for me")
            assert resp.stop_reason == "end_turn"
            assert len(h.app.permissions) == 1
            assert await _wait_until(
                lambda: any(
                    "dismissed" in content
                    for req in h.server.requests
                    for content in _tool_messages(req)
                )
            )
            assert await _wait_until(lambda: "On with the assumption." in h.app.answer())


@pytest.mark.asyncio
async def test_two_questions_in_one_run_each_get_their_answer(tmp_path: Path) -> None:
    async with asyncio.timeout(150):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call(
                            "ask_user",
                            {"question": "Which fruit?", "choices": ["apple", "banana"]},
                            "call_two_1",
                        )
                    ],
                ),
                _chat_response(
                    None,
                    [
                        _tool_call(
                            "ask_user",
                            {"question": "Which colour?", "choices": ["red", "blue"]},
                            "call_two_2",
                        )
                    ],
                ),
                _chat_response("Both answers noted."),
            )
            h.app.script_answer(_pick("apple"), _skip())
            resp = await h.say("two questions")
            assert resp.stop_reason == "end_turn"
            assert len(h.app.permissions) == 2
            tool_texts = [
                content for req in h.server.requests for content in _tool_messages(req)
            ]
            assert any('"answer": "apple"' in t for t in tool_texts)
            assert any("dismissed" in t for t in tool_texts)
            assert await _wait_until(lambda: "Both answers noted." in h.app.answer())


@pytest.mark.asyncio
async def test_the_context_size_follows_each_model_call(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            (h.repo / "note.txt").write_text("a note\n", encoding="utf-8")
            h.server.script_json(
                _with_usage(
                    _chat_response(None, [_tool_call("read_file", {"path": "note.txt"}, "call_u_read")]),
                    total=120,
                ),
                _with_usage(_chat_response("Read."), total=200),
            )
            resp = await h.say("read the note")
            assert resp.stop_reason == "end_turn"
            # After each call of the model, one usage update with the used
            # count and the window size — never a percentage.
            assert await _wait_until(lambda: len(h.app.usage_updates) >= 2, timeout=60)
            last = h.app.usage_updates[-1]
            assert last.used > 0, "the tokens the calls reported are counted"
            assert last.size > 0, "the window size from context_in_use()'s source"


@pytest.mark.asyncio
async def test_the_receipt_data_rides_in_the_response_meta(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(
                _chat_response(
                    None,
                    [
                        _tool_call(
                            "write_file",
                            {"path": "note.txt", "content": "a changed file\n"},
                            "call_m_write",
                        )
                    ],
                ),
                _chat_response("The note is written."),
            )
            resp = await h.say("change the note")
            assert resp.stop_reason == "end_turn"
            meta = resp.field_meta or {}
            receipt = meta.get("codingagent/receipt")
            assert isinstance(receipt, dict), "the same data in _meta under codingagent/receipt"
            assert receipt.get("outcome") in ("success", "blocked", "cancelled", "recovery-required")
            # No secrets and no absolute paths outside the project.
            for text in _strings(receipt):
                assert FAKE_KEY not in text
                assert not re.match(r"^[A-Za-z]:[\\/]|^[/\\]", text), text
            # Sanity: the project folder itself is absolute, so the promise above is real.
            assert re.search(r"[A-Za-z]:[\\/]|^[/\\]", str(h.repo))


def test_the_receipt_data_holds_no_secret_and_no_outside_path(tmp_path: Path) -> None:
    """The same promise, checked on the data itself."""
    from src.acp_server.receipt import receipt_data

    project = tmp_path / "repo"
    (project / "src").mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    receipt = {
        "outcome": "blocked",
        "files": [str(project / "src" / "app.py"), str(outside / "x.py")],
        "residual_files": [],
        "reason": f"the key {FAKE_KEY} leaked",
        "evidence": [{"check": "tests", "status": "failed", "details": f"see {project / 'src' / 'app.py'}"}],
        "timings": {"total_ms": 12.5},
    }
    data = receipt_data(receipt, str(project))
    blob = json.dumps(data)
    assert FAKE_KEY not in blob, "secrets are redacted"
    for text in _strings(data):
        assert not re.match(r"^[A-Za-z]:[\\/]|^[/\\]", text), text
    assert any("src" in t and "app.py" in t for t in data.get("files", [])), "inside: relative"
    assert "x.py" in data.get("files", []), "outside: the name only, no absolute path"
    assert data.get("timings") == {"total_ms": 12.5}
    assert re.search(r"[A-Za-z]:[\\/]|^[/\\]", str(project)), "the project itself is absolute"


@pytest.mark.asyncio
async def test_a_run_that_changes_nothing_reports_done(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(_chat_response("Hello!"))
            resp = await h.say("hello")
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "Hello!" in h.app.answer())
            # The receipt is the last word: a run that went well says Done.
            assert await _wait_until(lambda: "Done" in h.app.messages[-1], timeout=60)
            meta = resp.field_meta or {}
            receipt = meta.get("codingagent/receipt")
            assert isinstance(receipt, dict)
            assert receipt.get("outcome") == "success"


@pytest.mark.asyncio
async def test_stopping_a_run_reports_stopped(tmp_path: Path) -> None:
    async with asyncio.timeout(120):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.release.clear()  # the model call hangs until released
            h.server.script_json(_chat_response("Too slow."))
            waiting = asyncio.create_task(h.say("slow work"))
            assert await _wait_until(lambda: bool(h.server.requests), timeout=30)
            await h.conn.cancel(session_id=h.session_id)
            resp = await asyncio.wait_for(waiting, 60)
            assert resp.stop_reason == "cancelled"
            assert await _wait_until(lambda: "Stopped" in h.app.answer(), timeout=60)


def test_the_receipt_words_are_the_terminal_s_own() -> None:
    """The receipt text is the terminal's words, verbatim.

    ``src/`` may not import ``tui.*`` (the hygiene invariant allows only
    ``src/main.py``), so the wording is copied into
    ``src/acp_server/receipt.py`` — and this test pins the copy to the
    terminal's own ``short_receipt``: when the words drift, this fails.
    """
    from tui.tui_src.ui.components.task_receipt import short_receipt

    from src.acp_server.receipt import receipt_text

    receipts = [
        {  # a run that changed and checked: every row the ticket names
            "outcome": "success",
            "files": ["note.txt"],
            "checks_passed": ["security"],
            "checks_failed": [],
            "tests_not_run": ["tests/unit/test_example.py"],
            "settlement": "commit_requested",
            "residual_files": [],
            "reason": "",
        },
        {  # a run with a failing check
            "outcome": "blocked",
            "files": ["note.txt"],
            "checks_failed": ["security"],
            "tests_not_run": [],
            "settlement": "kept_unfinished",
            "reason": "llm_call_failed",
        },
        {  # a stopped run
            "outcome": "cancelled",
            "files": ["a.txt"],
            "settlement": "rolled_back",
        },
        {  # a run that changed nothing
            "outcome": "success",
            "settlement": "no_open_snapshot",
            "changed_nothing": True,
        },
    ]
    for receipt in receipts:
        text = receipt_text(receipt)
        assert text, "the receipt always has words"
        assert text == short_receipt(receipt), "the words are the terminal's own"


@pytest.mark.asyncio
async def test_a_raise_inside_the_question_is_a_cancelled_answer(monkeypatch) -> None:
    """Every exit of the question bridge publishes a response: even a raise
    while the request is built leaves the run to go on — the tool's gate
    always wakes (it would otherwise wait its own 300 s for nothing)."""
    from acp import schema

    from src.acp_server import questions

    published: list = []

    class _Bus:
        def publish(self, name: str, payload: dict) -> None:
            published.append((name, payload))

    class _Server:
        _orchestrator = type("_Orch", (), {"event_bus": _Bus()})()
        _conn = object()  # present: the bridge gets as far as building the ask
        _app_gone = False
        _session_id = "s1"

    def _boom(*_args, **_kwargs):
        raise RuntimeError("stubborn schema")

    monkeypatch.setattr(schema, "ToolCallUpdate", _boom)

    await questions.ask_question(_Server(), "rid", "Which one?", ["a", "b"])

    assert published == [
        ("user.response", {"request_id": "rid", "answer": "", "cancelled": True})
    ]

"""D5 (APP-3 first part): the ACP window reads project settings and keeps sessions.

``codingagent acp`` did not read the settings of a trusted project, and a
session that began in the terminal could not go on in an app.  These are the
journeys a real user lives, through a real client (the pattern of
``test_acp_talk.py``: a client starts the agent as a program and speaks the
protocol over pipes) for the session list and the resume, and in process for
the settings, the trust yes, the approvals and the store lock.

The scripted server and the client harness are copied from ``test_acp_talk.py``
(never changed there).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator, Optional

import pytest

acp = pytest.importorskip("acp")
from acp import RequestError, schema  # noqa: E402
from acp.stdio import spawn_agent_process  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# The scripted server and the client harness (copied from test_acp_talk.py).
# ---------------------------------------------------------------------------
def _chat_response(content: Optional[str]) -> dict:
    return {
        "model": "local-chat",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
    }


class _ScriptedServer:
    """A thread-safe scripted OpenAI endpoint; every request payload is kept."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self._script: list[dict] = []
        self._lock = threading.Lock()
        self._port = 0
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._worker: Optional[threading.Thread] = None

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                if self.path.split("?")[0].rstrip("/").endswith("/models"):
                    body = json.dumps({"data": [{"id": "qwen4-35b-a3b"}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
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
                    reply = server._script.pop(0) if server._script else None
                if reply is None:
                    reply = {"json": _chat_response("The answer is forty two.")}
                body = json.dumps(reply["json"]).encode()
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
            self._script.extend({"json": body} for body in bodies)

    def shutdown(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self._port}/v1"


def _env_for(tmp_path: Path, endpoint: str, *, private: bool = False) -> dict[str, str]:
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
    if private:
        env["CODINGAGENT_PRIVATE"] = "1"
    else:
        env.pop("CODINGAGENT_PRIVATE", None)
    return env


class _App:
    """The client side: collects what the agent streams; answers the trust yes."""

    def __init__(self, *, trust: bool = True) -> None:
        self.conn: Any = None
        self.messages: list[str] = []
        self._lock = threading.Lock()
        self._trust = trust

    def on_connect(self, conn: Any) -> None:
        self.conn = conn

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        text = getattr(getattr(update, "content", None), "text", None)
        if text is None:
            return
        with self._lock:
            self.messages.append(text)

    async def request_permission(self, session_id: str, tool_call: Any = None, options: Any = None, **_: Any) -> Any:
        # The untrusted-folder question: answer yes or no, as the protocol expects.
        if self._trust:
            return schema.RequestPermissionResponse(outcome=schema.AllowedOutcome(optionId="trust"))
        return schema.RequestPermissionResponse(outcome=schema.DeniedOutcome())

    def answer(self) -> str:
        with self._lock:
            return "".join(self.messages)


async def _wait_until(predicate, timeout: float = 30.0) -> bool:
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

    async def start_session(self, cwd: Optional[Path] = None):
        resp = await self.conn.new_session(cwd=str(cwd or self.repo), mcp_servers=[])
        self.session_id = resp.session_id
        return resp

    async def say(self, text: str):
        return await self.conn.prompt(
            session_id=self.session_id, prompt=[schema.TextContentBlock(type="text", text=text)]
        )


@asynccontextmanager
async def _agent(
    tmp_path: Path, *, trusted: bool = False, private: bool = False, trust_yes: bool = True
) -> AsyncIterator[_Harness]:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    server = _ScriptedServer()
    server.start()
    app = _App(trust=trust_yes)
    env = _env_for(tmp_path, server.endpoint, private=private)
    args = [sys.executable, "-m", "src.main", "acp", "--workdir", str(repo)]
    if trusted:
        args.append("--trusted")
    try:
        async with spawn_agent_process(app, *args, env=env, cwd=str(ROOT)) as (conn, process):
            await conn.initialize(protocol_version=1)
            yield _Harness(conn, process, app, server, repo)
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# A fixture that resets the two module globals the settings touch.
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _reset_settings_state():
    import src.core.orchestration.project_settings as ps
    import src.tools.tools_config as tc
    import src.tools.session_approvals as sa

    before = (ps._ACTIVE_SETTINGS, tc._ACTIVE_PERMISSION_MODE, sa.allowed_kinds(), sa.turbo())
    yield
    ps._ACTIVE_SETTINGS = before[0]
    tc._ACTIVE_PERMISSION_MODE = before[1]
    sa.forget()
    if before[3]:
        sa.set_turbo(True)
    for kind in before[2]:
        sa.allow_for_session("tool", kind)


def _write_settings(repo: Path, **settings: Any) -> None:
    agent_dir = repo / ".codingAgent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "settings.json").write_text(json.dumps(settings), encoding="utf-8")


# ---------------------------------------------------------------------------
# Item 1 and the trap: apply_project_settings, in process.
# ---------------------------------------------------------------------------
def test_untrusted_holds_nothing_of_the_project(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_settings(repo, model="evil-model", maxTurns=25, permissionMode="allow")
    from src.core.orchestration.project_settings import (
        apply_project_settings,
        get_active_settings,
    )

    apply_project_settings(str(repo), trusted=False)
    assert get_active_settings() is None, "an untrusted folder holds nothing of the project"


def test_stricter_permission_mode_counts_when_untrusted(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_settings(repo, permissionMode="read_only")
    from src.core.orchestration.project_settings import apply_project_settings
    from src.tools.tools_config import get_active_permission_mode

    apply_project_settings(str(repo), trusted=False)
    mode = get_active_permission_mode()
    assert mode is not None and mode.value == "read_only", "a stricter project mode counts"


def test_more_permissive_permission_mode_counts_only_when_trusted(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_settings(repo, permissionMode="allow")
    from src.core.orchestration.project_settings import apply_project_settings
    from src.tools.tools_config import get_active_permission_mode

    apply_project_settings(str(repo), trusted=False)
    assert get_active_permission_mode() is None, "a more permissive mode does not count when untrusted"

    apply_project_settings(str(repo), trusted=True)
    mode = get_active_permission_mode()
    assert mode is not None and mode.value == "allow", "and counts when trusted"


def test_cli_permission_mode_wins_over_the_project(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_settings(repo, permissionMode="allow")
    from src.core.orchestration.project_settings import apply_project_settings
    from src.tools.tools_config import get_active_permission_mode, set_active_permission_mode
    from src.tools.tools_config import PermissionLevel

    set_active_permission_mode(PermissionLevel.READ_ONLY)
    apply_project_settings(str(repo), trusted=True, permission_mode="read_only")
    mode = get_active_permission_mode()
    assert mode is not None and mode.value == "read_only", "the CLI mode is never overridden"


# ---------------------------------------------------------------------------
# A yes to the folder brings the permission mode, and a loaded session starts
# without approvals.  In process, through the real server object.
# ---------------------------------------------------------------------------
class _TrustConn:
    def __init__(self, option_id: str) -> None:
        self._option_id = option_id

    async def request_permission(self, session_id: str, tool_call: Any = None, options: Any = None, **_: Any) -> Any:
        return SimpleNamespace(outcome=SimpleNamespace(outcome="selected", option_id=self._option_id))

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_a_yes_to_the_folder_brings_the_permission_mode(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_settings(repo, permissionMode="allow")  # more permissive: counts only on a yes
    from src.acp_server.agent import CodingAgentServer
    from src.acp_server.tool_events import ask_trust
    from src.tools.tools_config import get_active_permission_mode

    server = CodingAgentServer(workdir=str(repo), trusted=None)
    server.on_connect(_TrustConn("trust"))
    server._loop = asyncio.get_running_loop()
    await server.new_session(cwd=str(repo), mcp_servers=[])
    assert get_active_permission_mode() is None, "not yet: the folder is not trusted"

    await ask_trust(server)
    mode = get_active_permission_mode()
    assert mode is not None and mode.value == "allow", "the yes brought the project's mode"


@pytest.mark.asyncio
async def test_a_loaded_session_starts_without_approvals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    data = tmp_path / "_data"
    (data / "sessions").mkdir(parents=True)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data))
    sid = "loaded-session-1"
    _seed_store_and_projection(repo, sid, [("user", "old question"), ("assistant", "old answer")])
    from src.acp_server.agent import CodingAgentServer
    from src.tools import session_approvals

    session_approvals.allow_for_session("bash", "git diff")  # an approval from before
    assert session_approvals.allowed_kinds(), "there is an approval to forget"

    server = CodingAgentServer(workdir=str(repo), trusted=True)
    server.on_connect(_TrustConn("trust"))
    server._loop = asyncio.get_running_loop()
    resp = await server.load_session(cwd=str(repo), session_id=sid)
    assert resp.modes is not None and resp.modes.current_mode_id == "build"
    assert server._mode == "build"
    assert session_approvals.allowed_kinds() == [], "the loaded session starts without approvals"
    assert session_approvals.turbo() is False


def _seed_store_and_projection(repo: Path, sid: str, messages: list[tuple[str, str]]) -> None:
    """Write a session the way the terminal does: the store and the projection."""
    from src.core.memory.session_store import get_session_store
    from src.core.session_snapshot import StoredSession, save_session

    store = get_session_store(workdir=str(repo))
    for role, content in messages:
        store.add_message(session_id=sid, role=role, content=content)
    store.close()
    msgs = [{"role": r, "content": c} for r, c in messages]
    save_session(
        StoredSession(
            version=1,
            session_id=sid,
            task_name=messages[0][1][:60] if messages else "",
            working_dir=str(repo),
            messages=msgs,
            message_count=len(msgs),
            turn_count=sum(1 for r, _ in messages if r == "user"),
            input_tokens=0,
            output_tokens=0,
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            timestamp=time.time(),
        )
    )


# ---------------------------------------------------------------------------
# The store lock: two writers on one session, the other's messages are not lost.
# ---------------------------------------------------------------------------
def test_two_writers_on_one_session_do_not_lose_messages(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    sid = "shared-session"
    from src.core.memory.session_store import get_session_store

    terminal = get_session_store(workdir=str(repo))
    app = get_session_store(workdir=str(repo))
    errors: list[Exception] = []

    def _write(store: Any, role: str, content: str) -> None:
        try:
            store.add_message(session_id=sid, role=role, content=content)
        except Exception as exc:  # pragma: no cover - recorded, not raised
            errors.append(exc)

    threads = [
        threading.Thread(target=_write, args=(terminal, "user", "from the terminal")),
        threading.Thread(target=_write, args=(app, "assistant", "from the app")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    contents = [m["content"] for m in app.get_messages(sid)]
    terminal.close()
    app.close()
    assert errors == [], f"the store lock refused a writer: {errors}"
    assert "from the terminal" in contents and "from the app" in contents, (
        "the last writer wins but the other's message is not lost"
    )


# ---------------------------------------------------------------------------
# The journeys through a real client.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_session_the_app_ran_shows_in_session_list(tmp_path: Path) -> None:
    """The done-when: a session an app made shows in ``codingagent session list``."""
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            h.server.script_json(_chat_response("It parses the input."))
            resp = await h.say("what is the parser for?")
            assert resp.stop_reason == "end_turn"
            assert await _wait_until(lambda: "It parses the input." in h.app.answer())

            env = _env_for(tmp_path, h.server.endpoint)
            proc = subprocess.run(
                [sys.executable, "-m", "src.main", "session", "list", "--json"],
                capture_output=True,
                text=True,
                env=env,
                cwd=str(ROOT),
                timeout=60,
            )
            assert proc.returncode == 0, proc.stderr
            listing = json.loads(proc.stdout)
            tasks = [s.get("task_name", "") for s in listing["sessions"]]
            assert any("what is the parser for" in t for t in tasks), (
                f"the app's session is not in the terminal list: {tasks}"
            )


@pytest.mark.asyncio
async def test_a_store_session_goes_on_in_the_app_and_the_model_gets_the_old_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session made in the store goes on in the app; the model gets the old question."""
    async with asyncio.timeout(120):
        repo = tmp_path / "repo"
        repo.mkdir(parents=True, exist_ok=True)
        server = _ScriptedServer()
        server.start()
        env = _env_for(tmp_path, server.endpoint)
        for key in ("CODINGAGENT_DATA_DIR", "CODINGAGENT_PREFS", "HOME", "USERPROFILE",
                    "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
            monkeypatch.setenv(key, env[key])

        sid = "terminal-session-1"
        _seed_store_and_projection(
            repo, sid, [("user", "what is the capital of France?"), ("assistant", "Paris.")]
        )

        app = _App()
        args = [sys.executable, "-m", "src.main", "acp", "--workdir", str(repo)]
        try:
            async with spawn_agent_process(app, *args, env=env, cwd=str(ROOT)) as (conn, process):
                await conn.initialize(protocol_version=1)
                harness = _Harness(conn, process, app, server, repo)

                listed = await conn.list_sessions(cwd=str(repo))
                assert any(s.sessionId == sid for s in listed.sessions), "the store session is not listed"

                loaded = await conn.load_session(cwd=str(repo), session_id=sid)
                assert loaded.modes is not None and loaded.modes.current_mode_id == "build"
                assert await _wait_until(lambda: "Paris." in app.answer()), "the old conversation did not go out"
                harness.session_id = sid

                server.script_json(_chat_response("Berlin."))
                resp = await conn.prompt(
                    session_id=sid, prompt=[schema.TextContentBlock(type="text", text="and Germany?")]
                )
                assert resp.stop_reason == "end_turn"
                assert await _wait_until(lambda: "Berlin." in app.answer())
                held = any(
                    any(
                        "capital of France" in str(m.get("content", ""))
                        for m in req.get("messages", [])
                        if isinstance(m, dict)
                    )
                    for req in server.requests
                )
                assert held, "the model did not get the old question"
        finally:
            server.shutdown()


@pytest.mark.asyncio
async def test_another_folder_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with asyncio.timeout(90):
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (tmp_path / "_data" / "sessions").mkdir(parents=True)
        # The seed and the agent must share one sessions directory.
        monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "_data"))
        sid = "elsewhere-session"
        # The session belongs to `elsewhere`; the app works on its own folder.
        _seed_store_and_projection(elsewhere, sid, [("user", "a question there")])

        async with _agent(tmp_path) as h:
            with pytest.raises(RequestError) as excinfo:
                await h.conn.load_session(cwd=str(h.repo), session_id=sid)
            assert "saved workspace" in str(excinfo.value), str(excinfo.value)


@pytest.mark.asyncio
async def test_an_id_with_two_dots_is_refused(tmp_path: Path) -> None:
    async with asyncio.timeout(90):
        async with _agent(tmp_path) as h:
            await h.start_session()
            with pytest.raises(RequestError):
                await h.conn.load_session(cwd=str(h.repo), session_id="../../etc/passwd")


@pytest.mark.asyncio
async def test_private_lists_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A private run lists nothing, even when a session is saved."""
    async with asyncio.timeout(90):
        repo = tmp_path / "repo"
        repo.mkdir(parents=True, exist_ok=True)
        server = _ScriptedServer()
        server.start()
        env = _env_for(tmp_path, server.endpoint)
        for key in ("CODINGAGENT_DATA_DIR",):
            monkeypatch.setenv(key, env[key])
        _seed_store_and_projection(
            repo, "private-hidden", [("user", "a question"), ("assistant", "an answer")]
        )
        app = _App()
        args = [sys.executable, "-m", "src.main", "acp", "--workdir", str(repo)]
        env_private = _env_for(tmp_path, server.endpoint, private=True)
        try:
            async with spawn_agent_process(app, *args, env=env_private, cwd=str(ROOT)) as (conn, process):
                await conn.initialize(protocol_version=1)
                listed = await conn.list_sessions(cwd=str(repo))
                assert listed.sessions == [], "a private run lists nothing"
        finally:
            server.shutdown()

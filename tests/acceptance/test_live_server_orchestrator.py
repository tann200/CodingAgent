"""Acceptance coverage for POST /task with a real in-process Orchestrator.

The model boundary is scripted so the test stays deterministic and offline, but
the HTTP app, task executor, EventBus, and Orchestrator are the production
objects. This closes the gap between pure TestClient mocks and a live provider
run without authorizing external calls.
"""

from __future__ import annotations

import asyncio
import ipaddress
import inspect
import json
import shutil
import ssl
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

import src.server.app as server_app
from src.core.inference.adapters.mock_adapter import MockAdapter
from src.core.orchestration.event_bus import EventBus
from src.server import task_endpoints
from src.server.app import app, register_event_bus


_CALL_MODEL_TARGETS = [
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
]


def _patch_scripted_model(monkeypatch: pytest.MonkeyPatch, adapter: MockAdapter) -> None:
    async def _call_model(messages, model=None, provider=None, *args, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for target in _CALL_MODEL_TARGETS:
        try:
            monkeypatch.setattr(target, _call_model)
        except AttributeError:
            pass

    monkeypatch.setattr(
        "src.core.orchestration.orchestrator._ensure_provider_manager_initialized_sync",
        lambda: None,
    )
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator.Orchestrator._background_model_check",
        lambda self: None,
    )
    for target, value in (
        ("src.core.memory.distiller.generate_session_title", lambda _msg: "Acceptance Session"),
        ("src.core.memory.distiller.compact_messages_to_prose", lambda *a, **kw: "Summary"),
    ):
        try:
            monkeypatch.setattr(target, value)
        except AttributeError:
            pass

    try:
        import src.core.orchestration.graph.builder as _builder

        _builder._reset_compiled_graph()
    except Exception:
        pass

    def _fake_run_subprocess(cmd, *args, **kwargs):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "pytest" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="1 passed in 0.01s\n", stderr=""
            )
        if "ruff" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="All checks passed!\n", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", _fake_run_subprocess)


def _make_orchestrator_factory(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
    bus: EventBus,
    responses: list[str],
) -> Any:
    adapter = MockAdapter(responses=responses, strict=False)
    _patch_scripted_model(monkeypatch, adapter)

    from src.core.orchestration.orchestrator import Orchestrator

    def _factory(_working_dir, _model, event_bus=None):
        orch = Orchestrator(
            adapter=adapter,
            working_dir=str(workdir),
            event_bus=event_bus or bus,
            allow_external_working_dir=True,
        )
        orch._session_title = "Acceptance Session"
        return orch

    return _factory


def _wait_for_task(
    client: Any,
    task_id: str,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/task/{task_id}", headers=headers)
        assert response.status_code == 200
        last = response.json()
        if last["status"] in {"completed", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"task {task_id} did not terminate; last status={last}")


def test_server_task_with_real_orchestrator_completes_and_publishes_agent_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workdir = tmp_path / "approved"
    workdir.mkdir()
    (workdir / "notes.txt").write_text("hello\n", encoding="utf-8")
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", "local-acceptance-token")
    monkeypatch.setenv("CODINGAGENT_ALLOWED_WORKSPACE_ROOTS", str(workdir))

    bus = EventBus()
    ended: list[dict] = []
    bus.subscribe("agent.end", lambda payload: ended.append(dict(payload)))
    register_event_bus(bus)
    monkeypatch.setattr(
        "src.server.app._get_or_create_orchestrator",
        _make_orchestrator_factory(monkeypatch, workdir, bus, ["DONE"]),
    )

    headers = {"Authorization": "Bearer local-acceptance-token"}
    with TestClient(app) as client:
        accepted = client.post(
            "/task",
            json={
                "task": "Reply with the exact text DONE.",
                "session_id": "live-orch-acceptance-1",
                "working_dir": str(workdir),
            },
            headers=headers,
        )
        assert accepted.status_code == 202
        final = _wait_for_task(client, accepted.json()["task_id"], headers=headers)

    assert final["status"] == "completed", final
    assert final["error"] is None
    assert isinstance(final["result"], str)
    assert ended and ended[-1]["status"] == "completed"

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    denied = TestClient(app)
    with denied:
        outside = denied.post(
            "/task",
            json={
                "task": "should be rejected",
                "session_id": "live-orch-acceptance-2",
                "working_dir": str(outside_dir),
            },
            headers=headers,
        )
    assert outside.status_code == 403


def test_server_task_cancelled_before_start_has_cancelled_envelope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workdir = tmp_path / "approved"
    workdir.mkdir()
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.delenv("CODINGAGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("CODINGAGENT_ALLOWED_WORKSPACE_ROOTS", str(workdir))

    bus = EventBus()
    register_event_bus(bus)
    blocking = threading.Event()
    factory = _make_orchestrator_factory(monkeypatch, workdir, bus, ["DONE"])

    def _blocking_factory(*args, **kwargs):
        blocking.wait(timeout=5.0)
        return factory(*args, **kwargs)

    monkeypatch.setattr("src.server.app._get_or_create_orchestrator", _blocking_factory)
    try:
        with TestClient(app) as client:
            accepted = client.post(
                "/task",
                json={
                    "task": "Reply with the exact text DONE.",
                    "session_id": "live-orch-cancel-1",
                    "working_dir": str(workdir),
                },
            )
            assert accepted.status_code == 202
            task_id = accepted.json()["task_id"]
            cancelled = client.post(f"/task/{task_id}/cancel")
            assert cancelled.status_code == 200
            final = _wait_for_task(client, task_id)
            blocking.set()
    finally:
        blocking.set()

    assert final["status"] == "cancelled", final


@pytest.fixture
def live_loopback_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Run the production app on a real loopback uvicorn socket."""
    workdir = tmp_path / "approved"
    workdir.mkdir()
    (workdir / "notes.txt").write_text("hello\n", encoding="utf-8")
    token = "loopback-acceptance-token"

    # The lifespan resolver reads env, not uvicorn.Config(host=...).
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("CODING_AGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("UVICORN_HOST", "127.0.0.1")
    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", token)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("CODINGAGENT_ALLOWED_WORKSPACE_ROOTS", str(workdir))
    monkeypatch.setenv("CODINGAGENT_HTTP_SERVER", "false")
    monkeypatch.delenv("CODING_AGENT_HTTP_SERVER", raising=False)
    monkeypatch.delenv("CODINGAGENT_TASK_TIMEOUT", raising=False)

    old_roots = task_endpoints._ALLOWED_WORKSPACE_ROOTS
    old_bus = server_app.event_bus
    old_sse = server_app.sse_adapter
    old_corrective_bus = server_app._REGISTERED_CORRECTIVE_BUS
    task_endpoints.set_allowed_workspace_roots([workdir])

    bus = EventBus()
    ended: list[dict] = []
    bus.subscribe("agent.end", lambda payload: ended.append(dict(payload)))
    server_app.register_event_bus(bus)
    monkeypatch.setattr(
        "src.server.app._get_or_create_orchestrator",
        _make_orchestrator_factory(monkeypatch, workdir, bus, ["DONE"]),
    )

    config = uvicorn.Config(
        server_app.app,
        host="127.0.0.1",
        port=0,
        log_level="warning",
        access_log=False,
        loop="asyncio",
        lifespan="on",
    )
    server = uvicorn.Server(config)
    errors: list[BaseException] = []

    def _run() -> None:
        try:
            server.run()
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=_run, name="acceptance-uvicorn", daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10.0
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            if errors:
                break
            time.sleep(0.01)
        if errors:
            raise errors[0]
        if not server.started or not thread.is_alive():
            raise AssertionError("uvicorn did not start on loopback")

        host, port = server.servers[0].sockets[0].getsockname()[:2]
        assert host == "127.0.0.1"
        assert ipaddress.ip_address(host).is_loopback
        base_url = f"http://{host}:{port}"

        with httpx.Client(base_url=base_url, timeout=5.0) as probe:
            for _ in range(100):
                try:
                    if probe.get("/health").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.05)
            else:
                raise AssertionError("loopback uvicorn never became healthy")

        yield {
            "base_url": base_url,
            "token": token,
            "workdir": workdir,
            "tmp_path": tmp_path,
            "bus": bus,
            "ended": ended,
        }
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        if thread.is_alive():
            server.force_exit = True
            thread.join(timeout=5.0)
        if thread.is_alive():
            raise AssertionError("uvicorn thread leaked after shutdown")

        with server_app._REGISTER_EVENT_BUS_LOCK:
            if server_app.event_bus is bus:
                try:
                    bus.unsubscribe(
                        "perception.corrective_prompt",
                        server_app._on_perception_corrective,
                    )
                except Exception:
                    pass
            server_app.event_bus = old_bus
            server_app.sse_adapter = old_sse
            server_app._REGISTERED_CORRECTIVE_BUS = old_corrective_bus

        task_endpoints._ALLOWED_WORKSPACE_ROOTS = old_roots
        with task_endpoints._TASK_REGISTRY_LOCK:
            task_endpoints._TASK_REGISTRY.clear()
        with task_endpoints._SESSION_LOCKS_GUARD:
            task_endpoints._SESSION_LOCKS.clear()
        if errors:
            raise errors[0]


@pytest.fixture
def loopback_tcp_proxy(live_loopback_server: dict[str, Any]):
    """Relay raw bytes through a second loopback port in front of uvicorn."""
    parsed = urlsplit(live_loopback_server["base_url"])
    upstream_host = parsed.hostname
    upstream_port = parsed.port
    assert upstream_host and upstream_port

    ready = threading.Event()
    holder: dict[str, Any] = {}
    errors: list[BaseException] = []

    def _run() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        holder["loop"] = loop
        holder["tasks"] = set()

        async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                while True:
                    data = await reader.read(65536)
                    if not data:
                        break
                    writer.write(data)
                    await writer.drain()
            except (ConnectionError, asyncio.CancelledError):
                pass
            finally:
                try:
                    writer.close()
                except Exception:
                    pass

        async def _handle(
            client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
        ) -> None:
            current = asyncio.current_task()
            if current is not None:
                holder["tasks"].add(current)
            try:
                upstream_reader, upstream_writer = await asyncio.open_connection(
                    upstream_host, upstream_port
                )
                await asyncio.gather(
                    _pipe(client_reader, upstream_writer),
                    _pipe(upstream_reader, client_writer),
                    return_exceptions=True,
                )
            except Exception as exc:
                errors.append(exc)
                client_writer.close()
            finally:
                if current is not None:
                    holder["tasks"].discard(current)

        async def _start() -> None:
            server = await asyncio.start_server(_handle, "127.0.0.1", 0)
            holder["server"] = server
            holder["port"] = server.sockets[0].getsockname()[1]
            ready.set()

        try:
            loop.run_until_complete(_start())
            loop.run_forever()
        except BaseException as exc:
            errors.append(exc)
            ready.set()

    thread = threading.Thread(target=_run, name="acceptance-tcp-proxy", daemon=True)
    thread.start()
    try:
        assert ready.wait(10.0), "loopback TCP proxy did not start"
        if errors:
            raise errors[0]
        yield {
            **live_loopback_server,
            "base_url": f"http://127.0.0.1:{holder['port']}",
        }
    finally:
        loop = holder.get("loop")
        server = holder.get("server")
        if loop is not None and not loop.is_closed():
            for task in list(holder.get("tasks") or ()):
                loop.call_soon_threadsafe(task.cancel)
        if loop is not None and server is not None and not loop.is_closed():
            loop.call_soon_threadsafe(server.close)
            loop.call_soon_threadsafe(lambda: loop.call_later(0.05, loop.stop))
        thread.join(timeout=5.0)
        if thread.is_alive():
            raise AssertionError("loopback TCP proxy thread leaked after shutdown")
        if loop is not None and not loop.is_closed():
            loop.close()
        if errors:
            raise errors[0]


@pytest.fixture
def loopback_tls_proxy(live_loopback_server: dict[str, Any], tmp_path: Path):
    """Terminate TLS on a loopback port and relay decrypted bytes to uvicorn."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl is required for the local self-signed TLS fixture")
    cert = tmp_path / "proxy.crt"
    key = tmp_path / "proxy.key"
    try:
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-sha256",
                "-days",
                "1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1,DNS:localhost",
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("local self-signed certificate generation is unavailable")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certfile=str(cert), keyfile=str(key))
    parsed = urlsplit(live_loopback_server["base_url"])
    upstream_host = parsed.hostname
    upstream_port = parsed.port
    assert upstream_host and upstream_port

    ready = threading.Event()
    holder: dict[str, Any] = {}
    errors: list[BaseException] = []

    def _run() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        holder["loop"] = loop
        holder["tasks"] = set()

        async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                while True:
                    data = await reader.read(65536)
                    if not data:
                        break
                    writer.write(data)
                    await writer.drain()
            except (ConnectionError, asyncio.CancelledError):
                pass
            finally:
                try:
                    writer.close()
                except Exception:
                    pass

        async def _handle(
            client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
        ) -> None:
            current = asyncio.current_task()
            if current is not None:
                holder["tasks"].add(current)
            try:
                upstream_reader, upstream_writer = await asyncio.open_connection(
                    upstream_host, upstream_port
                )
                await asyncio.gather(
                    _pipe(client_reader, upstream_writer),
                    _pipe(upstream_reader, client_writer),
                    return_exceptions=True,
                )
            except Exception as exc:
                errors.append(exc)
                client_writer.close()
            finally:
                if current is not None:
                    holder["tasks"].discard(current)

        async def _start() -> None:
            server = await asyncio.start_server(
                _handle, "127.0.0.1", 0, ssl=context
            )
            holder["server"] = server
            holder["port"] = server.sockets[0].getsockname()[1]
            ready.set()

        try:
            loop.run_until_complete(_start())
            loop.run_forever()
        except BaseException as exc:
            errors.append(exc)
            ready.set()

    thread = threading.Thread(target=_run, name="acceptance-tls-proxy", daemon=True)
    thread.start()
    try:
        assert ready.wait(10.0), "loopback TLS proxy did not start"
        if errors:
            raise errors[0]
        yield {
            **live_loopback_server,
            "base_url": f"https://127.0.0.1:{holder['port']}",
            "cert": str(cert),
        }
    finally:
        loop = holder.get("loop")
        server = holder.get("server")
        if loop is not None and not loop.is_closed():
            for task in list(holder.get("tasks") or ()):
                loop.call_soon_threadsafe(task.cancel)
        if loop is not None and server is not None and not loop.is_closed():
            loop.call_soon_threadsafe(server.close)
            loop.call_soon_threadsafe(lambda: loop.call_later(0.05, loop.stop))
        thread.join(timeout=5.0)
        if thread.is_alive():
            raise AssertionError("loopback TLS proxy thread leaked after shutdown")
        if loop is not None and not loop.is_closed():
            loop.close()
        if errors:
            raise errors[0]


def test_uvicorn_loopback_single_client_task_over_real_http(
    live_loopback_server: dict[str, Any],
) -> None:
    """Real socket path: uvicorn startup, auth, POST /task, and agent.end."""
    base_url = live_loopback_server["base_url"]
    headers = {"Authorization": f"Bearer {live_loopback_server['token']}"}
    workdir = live_loopback_server["workdir"]

    unauthenticated = httpx.get(f"{base_url}/tasks", timeout=5.0)
    assert unauthenticated.status_code == 401

    with httpx.Client(
        base_url=base_url, headers=headers, timeout=10.0
    ) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert "uvicorn" in health.headers.get("server", "").lower()

        accepted = client.post(
            "/task",
            json={
                "task": "Reply with the exact text DONE.",
                "session_id": "uvicorn-loopback-1",
                "working_dir": str(workdir),
            },
        )
        assert accepted.status_code == 202
        final = _wait_for_task(client, accepted.json()["task_id"], timeout=15.0)

        outside = live_loopback_server["tmp_path"] / "outside"
        outside.mkdir()
        denied = client.post(
            "/task",
            json={
                "task": "should be rejected",
                "session_id": "uvicorn-loopback-2",
                "working_dir": str(outside),
            },
        )
        assert denied.status_code == 403

    assert final["status"] == "completed", final
    assert final["error"] is None
    ended = live_loopback_server["ended"]
    assert ended and ended[-1]["status"] == "completed"


def test_uvicorn_loopback_two_http_clients_submit_independent_tasks(
    live_loopback_server: dict[str, Any],
) -> None:
    """Two independent httpx clients share the real loopback server registry."""
    base_url = live_loopback_server["base_url"]
    headers = {"Authorization": f"Bearer {live_loopback_server['token']}"}
    workdir = live_loopback_server["workdir"]

    with httpx.Client(
        base_url=base_url, headers=headers, timeout=10.0
    ) as client_a, httpx.Client(
        base_url=base_url, headers=headers, timeout=10.0
    ) as client_b:
        accepted_a = client_a.post(
            "/task",
            json={
                "task": "Reply with A.",
                "session_id": "uvicorn-multi-a",
                "working_dir": str(workdir),
            },
        )
        accepted_b = client_b.post(
            "/task",
            json={
                "task": "Reply with B.",
                "session_id": "uvicorn-multi-b",
                "working_dir": str(workdir),
            },
        )
        assert accepted_a.status_code == 202
        assert accepted_b.status_code == 202
        task_a = accepted_a.json()["task_id"]
        task_b = accepted_b.json()["task_id"]
        assert task_a != task_b

        final_a = _wait_for_task(client_a, task_a, timeout=15.0)
        final_b = _wait_for_task(client_b, task_b, timeout=15.0)
        listed = client_a.get("/tasks", params={"limit": 10})
        assert listed.status_code == 200
        listed_ids = {item["task_id"] for item in listed.json()}
        assert {task_a, task_b} <= listed_ids

        wrong_token = httpx.get(
            f"{base_url}/tasks",
            headers={"Authorization": "Bearer wrong-token"},
            timeout=5.0,
        )
        assert wrong_token.status_code == 401

    assert final_a["status"] == "completed", final_a
    assert final_b["status"] == "completed", final_b


def _connect_real_ws(
    uri: str,
    headers: dict[str, str],
    *,
    ssl_context: ssl.SSLContext | None = None,
) -> Any:
    """Open a real WebSocket connection with optional legacy header support."""
    client_module = pytest.importorskip("websockets.sync.client")
    ws_connect = client_module.connect
    kwargs: dict[str, Any] = {
        "open_timeout": 5.0,
        "ping_interval": None,
        "close_timeout": 2.0,
    }
    if ssl_context is not None:
        kwargs["ssl"] = ssl_context
    if "proxy" in inspect.signature(ws_connect).parameters:
        kwargs["proxy"] = None
    try:
        return ws_connect(uri, additional_headers=headers, **kwargs)
    except TypeError:
        return ws_connect(uri, extra_headers=headers, **kwargs)


def _recv_ws_json(ws: Any, timeout: float = 2.0) -> dict[str, Any]:
    payload = json.loads(ws.recv(timeout=timeout))
    assert isinstance(payload, dict)
    return payload


def _wait_for_ws_subscriptions(ws: Any, *events: str) -> None:
    # accept() completes the handshake before the server registers its handlers.
    # The control receiver, however, starts only after registration.
    ws.send(json.dumps({"type": "list"}))
    reply = _recv_ws_json(ws)
    assert reply["event"] == "_control"
    assert reply["data"]["type"] == "subscriptions"
    assert set(reply["data"]["events"]) == set(events)


def test_uvicorn_loopback_real_websocket_multi_client_isolation_and_auth(
    live_loopback_server: dict[str, Any],
) -> None:
    """Real socket WebSocket clients receive only their own session events."""
    parsed = urlsplit(live_loopback_server["base_url"])
    host, port = parsed.hostname, parsed.port
    assert host and port
    origin = f"http://{host}:{port}"
    token = live_loopback_server["token"]
    auth_headers = {
        "Authorization": f"Bearer {token}",
        "Origin": origin,
    }

    def _uri(session: str) -> str:
        return (
            f"ws://{host}:{port}/ws/session/{session}"
            "?events=agent.start,agent.end"
        )

    bus = live_loopback_server["bus"]
    with (
        _connect_real_ws(_uri("ws-real-a"), auth_headers) as ws_a,
        _connect_real_ws(_uri("ws-real-b"), auth_headers) as ws_b,
        _connect_real_ws(_uri("all"), auth_headers) as ws_all,
    ):
        for ws in (ws_a, ws_b, ws_all):
            _wait_for_ws_subscriptions(ws, "agent.start", "agent.end")
        bus.publish("agent.start", {"session_id": "ws-real-a", "status": "running"})
        bus.publish("agent.start", {"session_id": "ws-real-b", "status": "running"})

        msg_a = _recv_ws_json(ws_a)
        assert msg_a["event"] == "agent.start"
        assert msg_a["data"]["session_id"] == "ws-real-a"

        msg_b = _recv_ws_json(ws_b)
        assert msg_b["event"] == "agent.start"
        assert msg_b["data"]["session_id"] == "ws-real-b"

        admin_sessions = {
            _recv_ws_json(ws_all)["data"]["session_id"] for _ in range(2)
        }
        assert admin_sessions == {"ws-real-a", "ws-real-b"}

        bus.publish("agent.end", {"session_id": "ws-real-a", "status": "completed"})
        ended = _recv_ws_json(ws_a)
        assert ended["event"] == "agent.end"
        assert ended["data"]["status"] == "completed"
        with pytest.raises(TimeoutError):
            ws_b.recv(timeout=0.5)

    # Deployment guardrails apply to real sockets, not only TestClient ASGI calls.
    with pytest.raises(Exception):
        _connect_real_ws(_uri("ws-real-no-auth"), {"Origin": origin})
    with pytest.raises(Exception):
        _connect_real_ws(
            _uri("ws-real-bad-origin"),
            {**auth_headers, "Origin": "https://evil.example"},
        )


def test_uvicorn_loopback_real_websocket_control_subscribe_and_unsubscribe(
    live_loopback_server: dict[str, Any],
) -> None:
    """Dynamic subscriptions work and unsubscribe stops delivery on a real socket."""
    parsed = urlsplit(live_loopback_server["base_url"])
    host, port = parsed.hostname, parsed.port
    assert host and port
    headers = {
        "Authorization": f"Bearer {live_loopback_server['token']}",
        "Origin": f"http://{host}:{port}",
    }
    uri = f"ws://{host}:{port}/ws/session/ws-real-control?events=none"
    bus = live_loopback_server["bus"]

    with _connect_real_ws(uri, headers) as ws:
        ws.send(json.dumps({"type": "subscribe", "event": "custom.real"}))
        subscribed = _recv_ws_json(ws)
        assert subscribed["event"] == "_control"
        assert subscribed["data"]["type"] == "subscribed"
        assert subscribed["data"]["event"] == "custom.real"

        bus.publish("custom.real", {"session_id": "ws-real-control", "marker": "alpha"})
        event = _recv_ws_json(ws)
        assert event["event"] == "custom.real"
        assert event["data"]["marker"] == "alpha"

        ws.send(json.dumps({"type": "unsubscribe", "event": "custom.real"}))
        unsubscribed = _recv_ws_json(ws)
        assert unsubscribed["event"] == "_control"
        assert unsubscribed["data"]["type"] == "unsubscribed"
        assert unsubscribed["data"]["event"] == "custom.real"

        bus.publish("custom.real", {"session_id": "ws-real-control", "marker": "beta"})
        with pytest.raises(TimeoutError):
            ws.recv(timeout=0.5)


def test_loopback_tcp_proxy_preserves_http_auth_and_workdir_guards(
    loopback_tcp_proxy: dict[str, Any],
) -> None:
    """A raw loopback relay cannot bypass HTTP admin auth or workdir checks."""
    base_url = loopback_tcp_proxy["base_url"]
    headers = {"Authorization": f"Bearer {loopback_tcp_proxy['token']}"}
    workdir = loopback_tcp_proxy["workdir"]

    assert httpx.get(f"{base_url}/tasks", timeout=5.0).status_code == 401
    with httpx.Client(base_url=base_url, headers=headers, timeout=10.0) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/tasks").status_code == 200
        accepted = client.post(
            "/task",
            json={
                "task": "Reply with the exact text DONE.",
                "session_id": "proxy-http-1",
                "working_dir": str(workdir),
            },
        )
        assert accepted.status_code == 202
        final = _wait_for_task(client, accepted.json()["task_id"], timeout=15.0)

        outside = loopback_tcp_proxy["tmp_path"] / "outside-proxy"
        outside.mkdir()
        denied = client.post(
            "/task",
            json={
                "task": "should be rejected",
                "session_id": "proxy-http-2",
                "working_dir": str(outside),
            },
        )
        assert denied.status_code == 403

    assert final["status"] == "completed", final


def test_loopback_tcp_proxy_preserves_websocket_auth_and_origin_guards(
    loopback_tcp_proxy: dict[str, Any],
) -> None:
    """A raw loopback relay forwards WS events without weakening token/Origin guards."""
    proxy_url = loopback_tcp_proxy["base_url"]
    parsed = urlsplit(proxy_url)
    host, port = parsed.hostname, parsed.port
    assert host and port
    origin = f"http://{host}:{port}"
    headers = {
        "Authorization": f"Bearer {loopback_tcp_proxy['token']}",
        "Origin": origin,
    }
    uri = f"ws://{host}:{port}/ws/session/proxy-ws?events=agent.start"
    bus = loopback_tcp_proxy["bus"]

    with _connect_real_ws(uri, headers) as ws:
        _wait_for_ws_subscriptions(ws, "agent.start")
        bus.publish("agent.start", {"session_id": "proxy-ws", "status": "running"})
        event = _recv_ws_json(ws)
        assert event["event"] == "agent.start"
        assert event["data"]["session_id"] == "proxy-ws"

    with pytest.raises(Exception):
        _connect_real_ws(uri, {"Origin": origin})
    with pytest.raises(Exception):
        _connect_real_ws(uri, {**headers, "Origin": "https://evil.example"})


def test_loopback_tls_termination_preserves_http_auth_and_workdir_guards(
    loopback_tls_proxy: dict[str, Any],
) -> None:
    """A local TLS-terminating relay cannot bypass token or workspace guards."""
    headers = {"Authorization": f"Bearer {loopback_tls_proxy['token']}"}
    workdir = loopback_tls_proxy["workdir"]

    with httpx.Client(
        base_url=loopback_tls_proxy["base_url"],
        verify=loopback_tls_proxy["cert"],
        timeout=10.0,
    ) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/tasks").status_code == 401

        client.headers.update(headers)
        accepted = client.post(
            "/task",
            json={
                "task": "Reply with the exact text DONE.",
                "session_id": "proxy-tls-http-1",
                "working_dir": str(workdir),
            },
        )
        assert accepted.status_code == 202
        final = _wait_for_task(client, accepted.json()["task_id"], timeout=15.0)

        outside = loopback_tls_proxy["tmp_path"] / "outside-tls-proxy"
        outside.mkdir()
        denied = client.post(
            "/task",
            json={
                "task": "should be rejected",
                "session_id": "proxy-tls-http-2",
                "working_dir": str(outside),
            },
        )
        assert denied.status_code == 403

    assert final["status"] == "completed", final


def test_loopback_tls_termination_preserves_websocket_auth_and_origin_guards(
    loopback_tls_proxy: dict[str, Any],
) -> None:
    """A local TLS relay forwards WSS without weakening token/Origin guards."""
    parsed = urlsplit(loopback_tls_proxy["base_url"])
    host, port = parsed.hostname, parsed.port
    assert host and port
    origin = f"https://{host}:{port}"
    ssl_context = ssl.create_default_context(cafile=loopback_tls_proxy["cert"])
    headers = {
        "Authorization": f"Bearer {loopback_tls_proxy['token']}",
        "Origin": origin,
    }
    uri = f"wss://{host}:{port}/ws/session/proxy-tls-ws?events=agent.start"
    bus = loopback_tls_proxy["bus"]

    with _connect_real_ws(uri, headers, ssl_context=ssl_context) as ws:
        _wait_for_ws_subscriptions(ws, "agent.start")
        bus.publish("agent.start", {"session_id": "proxy-tls-ws", "status": "running"})
        event = _recv_ws_json(ws)
        assert event["event"] == "agent.start"
        assert event["data"]["session_id"] == "proxy-tls-ws"

    with pytest.raises(Exception):
        _connect_real_ws(
            uri, {"Origin": origin}, ssl_context=ssl_context
        )
    with pytest.raises(Exception):
        _connect_real_ws(
            uri,
            {**headers, "Origin": "https://evil.example"},
            ssl_context=ssl_context,
        )


def test_server_lifespan_fails_closed_for_unauthenticated_non_loopback_bind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deployment exposure checks run during lifespan startup, not only in run_server."""
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "0.0.0.0")
    monkeypatch.delenv("CODINGAGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)

    with pytest.raises(RuntimeError, match="non-loopback"):
        with TestClient(server_app.app):
            pass


def test_server_lifespan_allows_non_loopback_bind_with_admin_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicitly authenticated deployment bind starts and enforces the token."""
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", "deployment-acceptance-token")
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)

    old_bus = server_app.event_bus
    old_sse = server_app.sse_adapter
    old_corrective_bus = server_app._REGISTERED_CORRECTIVE_BUS
    bus = EventBus()
    server_app.register_event_bus(bus)
    try:
        with TestClient(server_app.app) as client:
            assert client.get("/health").status_code == 200
            assert client.get("/tasks").status_code == 401
            authorized = client.get(
                "/tasks",
                headers={"Authorization": "Bearer deployment-acceptance-token"},
            )
            assert authorized.status_code == 200
    finally:
        with server_app._REGISTER_EVENT_BUS_LOCK:
            if server_app.event_bus is bus:
                try:
                    bus.unsubscribe(
                        "perception.corrective_prompt",
                        server_app._on_perception_corrective,
                    )
                except Exception:
                    pass
            server_app.event_bus = old_bus
            server_app.sse_adapter = old_sse
            server_app._REGISTERED_CORRECTIVE_BUS = old_corrective_bus

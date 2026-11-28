"""Acceptance coverage for POST /task with a real in-process Orchestrator.

The model boundary is scripted so the test stays deterministic and offline, but
the HTTP app, task executor, EventBus, and Orchestrator are the production
objects. This closes the gap between pure TestClient mocks and a live provider
run without authorizing external calls.
"""

from __future__ import annotations

import ipaddress
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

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

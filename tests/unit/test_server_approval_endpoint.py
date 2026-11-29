"""Server approval endpoint: authenticated, session-bound gate resolution."""

from __future__ import annotations

from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

import src.core.orchestration.approval_gate as approval_gate
import src.server.app as server_app
from src.core.orchestration.event_bus import EventBus
from src.core.orchestration.orchestrator_event_subscriptions import (
    _register_bash_approval_subscriptions,
    _register_permission_gate_subscriptions,
)
from src.server import task_endpoints

_TOKEN = "approval-admin-token"
_DIGEST = "a" * 64
_OTHER_DIGEST = "b" * 64
_AUTH = {"Authorization": f"Bearer {_TOKEN}"}


class _FakeOrchestrator:
    """Minimal orchestrator surface required by approval event subscriptions."""

    def __init__(self, bus: EventBus) -> None:
        self.event_bus = bus
        self._permission_gate: Any = None
        self._permission_granted = False


@pytest.fixture
def approval_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, _FakeOrchestrator]]:
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", _TOKEN)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)

    old_bus = server_app.event_bus
    old_sse = server_app.sse_adapter
    old_corrective_bus = server_app._REGISTERED_CORRECTIVE_BUS
    bus = EventBus()
    orch = _FakeOrchestrator(bus)
    _register_permission_gate_subscriptions(orch)
    _register_bash_approval_subscriptions(orch)
    server_app.register_event_bus(bus)

    with task_endpoints._TASK_REGISTRY_LOCK:
        old_registry = dict(task_endpoints._TASK_REGISTRY)
        task_endpoints._TASK_REGISTRY.clear()
        for index, session_id in enumerate(("session-A", "session-B")):
            task_endpoints._TASK_REGISTRY[f"approval-task-{index}"] = {
                "task_id": f"approval-task-{index}",
                "session_id": session_id,
                "status": task_endpoints.TaskStatus.RUNNING,
            }

    approval_gate.reset_approval_gate()
    try:
        with TestClient(server_app.app) as client:
            yield client, orch
    finally:
        approval_gate.reset_approval_gate()
        with task_endpoints._TASK_REGISTRY_LOCK:
            task_endpoints._TASK_REGISTRY.clear()
            task_endpoints._TASK_REGISTRY.update(old_registry)
        server_app.event_bus = old_bus
        server_app.sse_adapter = old_sse
        server_app._REGISTERED_CORRECTIVE_BUS = old_corrective_bus


def _decision(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "gate_type": "tool",
        "session_id": "session-A",
        "tool_id": "gate-1",
        "action_digest": _DIGEST,
        "approved": True,
    }
    payload.update(overrides)
    return payload


def test_approval_fails_closed_without_a_configured_admin_token(
    approval_client: tuple[TestClient, _FakeOrchestrator],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = approval_client
    monkeypatch.delenv("CODINGAGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)

    response = client.post("/approval", json=_decision())

    assert response.status_code == 503
    assert "CODINGAGENT_ADMIN_TOKEN" in response.json()["detail"]


def test_approval_rejects_a_wrong_admin_token(
    approval_client: tuple[TestClient, _FakeOrchestrator],
) -> None:
    client, _ = approval_client
    gate = approval_gate.register_tool_gate(
        "gate-1", session_id="session-A", action_digest=_DIGEST
    )

    response = client.post(
        "/approval",
        json=_decision(),
        headers={"Authorization": "Bearer wrong-token"},
    )

    assert response.status_code == 401
    assert not gate.is_set()
    assert approval_gate.is_tool_pending("gate-1")


def test_tool_approval_is_bound_to_session_and_action_digest(
    approval_client: tuple[TestClient, _FakeOrchestrator],
) -> None:
    client, orch = approval_client
    orch._permission_gate = approval_gate.AsyncGate()
    gate = approval_gate.register_tool_gate(
        "gate-1", session_id="session-A", action_digest=_DIGEST
    )

    foreign = client.post(
        "/approval", json=_decision(session_id="session-B"), headers=_AUTH
    )
    assert foreign.status_code == 409
    assert not gate.is_set()
    assert orch._permission_granted is False

    stale = client.post(
        "/approval", json=_decision(action_digest=_OTHER_DIGEST), headers=_AUTH
    )
    assert stale.status_code == 409
    assert not gate.is_set()
    assert approval_gate.is_tool_pending("gate-1")

    accepted = client.post("/approval", json=_decision(), headers=_AUTH)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["approved"] is True
    assert gate.is_set()
    assert not approval_gate.is_tool_pending("gate-1")
    assert orch._permission_granted is True


def test_bash_denial_is_bound_to_session_and_action_digest(
    approval_client: tuple[TestClient, _FakeOrchestrator],
) -> None:
    client, _ = approval_client
    gate = approval_gate.register_bash_gate(
        "gate-1", session_id="session-A", action_digest=_DIGEST
    )

    wrong_digest = client.post(
        "/approval",
        json=_decision(gate_type="bash", action_digest=_OTHER_DIGEST, approved=False),
        headers=_AUTH,
    )
    assert wrong_digest.status_code == 409
    assert not gate.is_set()

    accepted = client.post(
        "/approval",
        json=_decision(gate_type="bash", approved=False),
        headers=_AUTH,
    )
    assert accepted.status_code == 200, accepted.text
    assert gate.is_set()
    assert approval_gate.is_bash_denied(
        "gate-1", session_id="session-A", action_digest=_DIGEST
    )
    assert not approval_gate.is_bash_denied(
        "gate-1", session_id="session-B", action_digest=_DIGEST
    )


def test_approval_rejects_inactive_session_and_invalid_inputs(
    approval_client: tuple[TestClient, _FakeOrchestrator],
) -> None:
    client, _ = approval_client

    inactive = client.post(
        "/approval", json=_decision(session_id="session-C"), headers=_AUTH
    )
    assert inactive.status_code == 404

    bad_digest = client.post(
        "/approval", json=_decision(action_digest="not-a-digest"), headers=_AUTH
    )
    assert bad_digest.status_code == 422

    bad_session = client.post(
        "/approval", json=_decision(session_id="../escape"), headers=_AUTH
    )
    assert bad_session.status_code == 422

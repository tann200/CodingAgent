"""Approval events may only resolve gates that are actually pending."""

from __future__ import annotations

from typing import Any

import pytest

import src.core.orchestration.approval_gate as ag
from src.core.orchestration.orchestrator_event_subscriptions import (
    _register_bash_approval_subscriptions,
    _register_permission_gate_subscriptions,
)


class _CapturingBus:
    def __init__(self) -> None:
        self.handlers: dict[str, Any] = {}

    def subscribe(self, event_name: str, handler: Any) -> None:
        self.handlers[event_name] = handler


class _FakeOrchestrator:
    def __init__(self) -> None:
        self.event_bus = _CapturingBus()
        self._permission_gate: Any = None
        self._permission_granted = False


@pytest.fixture(autouse=True)
def _clean_gates() -> None:
    ag.reset_approval_gate()
    yield
    ag.reset_approval_gate()


def test_forged_tool_permission_event_cannot_release_a_gate() -> None:
    orch = _FakeOrchestrator()
    _register_permission_gate_subscriptions(orch)
    orch._permission_gate = ag.AsyncGate()

    forged = ag.register_tool_gate("legitimate-tool")
    orch.event_bus.handlers["tool.permission_granted"]({"tool_id": "forged-tool"})

    assert not forged.is_set()
    assert ag.is_tool_pending("legitimate-tool")
    assert orch._permission_gate is not None and not orch._permission_gate.is_set()
    assert orch._permission_granted is False

    orch.event_bus.handlers["tool.permission_granted"]({"tool_id": "legitimate-tool"})

    assert forged.is_set()
    assert not ag.is_tool_pending("legitimate-tool")
    assert orch._permission_granted is True


def test_forged_bash_approval_event_cannot_release_a_gate() -> None:
    orch = _FakeOrchestrator()
    _register_bash_approval_subscriptions(orch)

    forged = ag.register_bash_gate("legitimate-bash")
    orch.event_bus.handlers["bash.approval_denied"]({"tool_id": "forged-bash"})

    assert not forged.is_set()
    assert ag.is_bash_pending("legitimate-bash")
    assert not ag.is_bash_denied("forged-bash")

    orch.event_bus.handlers["bash.approval_denied"]({"tool_id": "legitimate-bash"})

    assert forged.is_set()
    assert not ag.is_bash_pending("legitimate-bash")
    assert ag.is_bash_denied("legitimate-bash")


def test_foreign_session_tool_event_cannot_release_a_bound_gate() -> None:
    orch = _FakeOrchestrator()
    _register_permission_gate_subscriptions(orch)
    orch._permission_gate = ag.AsyncGate()

    bound = ag.register_tool_gate("t-1", session_id="session-A")

    orch.event_bus.handlers["tool.permission_granted"](
        {"tool_id": "t-1", "session_id": "session-B"}
    )
    assert not bound.is_set()
    assert ag.is_tool_pending("t-1")
    assert orch._permission_granted is False

    orch.event_bus.handlers["tool.permission_granted"](
        {"tool_id": "t-1", "session_id": "session-A"}
    )
    assert bound.is_set()
    assert not ag.is_tool_pending("t-1")
    assert orch._permission_granted is True


def test_foreign_session_bash_event_cannot_release_a_bound_gate() -> None:
    orch = _FakeOrchestrator()
    _register_bash_approval_subscriptions(orch)

    bound = ag.register_bash_gate("b-1", session_id="session-A")

    orch.event_bus.handlers["bash.approval_denied"](
        {"tool_id": "b-1", "session_id": "session-B"}
    )
    assert not bound.is_set()
    assert ag.is_bash_pending("b-1")
    assert not ag.is_bash_denied("b-1", session_id="session-B")

    orch.event_bus.handlers["bash.approval_denied"](
        {"tool_id": "b-1", "session_id": "session-A"}
    )
    assert bound.is_set()
    assert ag.is_bash_denied("b-1", session_id="session-A")
    assert not ag.is_bash_denied("b-1", session_id="session-B")


def test_event_without_session_cannot_release_session_bound_gate() -> None:
    """M-1: Omitting session_id must NOT release a session-bound gate."""
    orch = _FakeOrchestrator()
    _register_permission_gate_subscriptions(orch)

    bound = ag.register_tool_gate("t-2", session_id="session-A")
    orch.event_bus.handlers["tool.permission_denied"]({"tool_id": "t-2"})
    assert not bound.is_set()
    assert ag.is_tool_pending("t-2")

    orch.event_bus.handlers["tool.permission_denied"](
        {"tool_id": "t-2", "session_id": "session-A"}
    )
    assert bound.is_set()
    assert not ag.is_tool_pending("t-2")


def test_mismatched_action_digest_cannot_release_tool_gate() -> None:
    orch = _FakeOrchestrator()
    _register_permission_gate_subscriptions(orch)
    orch._permission_gate = ag.AsyncGate()

    bound = ag.register_tool_gate("td-1", session_id="session-A", action_digest="d-ok")
    orch.event_bus.handlers["tool.permission_granted"](
        {"tool_id": "td-1", "session_id": "session-A", "action_digest": "d-forged"}
    )
    assert not bound.is_set()
    assert ag.is_tool_pending("td-1")
    assert orch._permission_granted is False

    orch.event_bus.handlers["tool.permission_granted"](
        {"tool_id": "td-1", "session_id": "session-A", "action_digest": "d-ok"}
    )
    assert bound.is_set()
    assert not ag.is_tool_pending("td-1")
    assert orch._permission_granted is True


def test_missing_action_digest_cannot_release_digest_bound_gate() -> None:
    orch = _FakeOrchestrator()
    _register_bash_approval_subscriptions(orch)

    bound = ag.register_bash_gate("bd-1", session_id="session-A", action_digest="d-ok")
    orch.event_bus.handlers["bash.approval_denied"](
        {"tool_id": "bd-1", "session_id": "session-A"}
    )
    assert not bound.is_set()
    assert ag.is_bash_pending("bd-1")


def test_digest_bound_denial_is_not_visible_to_another_action() -> None:
    orch = _FakeOrchestrator()
    _register_bash_approval_subscriptions(orch)

    bound = ag.register_bash_gate("bd-2", session_id="session-A", action_digest="d-ok")
    orch.event_bus.handlers["bash.approval_denied"](
        {"tool_id": "bd-2", "session_id": "session-A", "action_digest": "d-ok"}
    )
    assert bound.is_set()
    assert ag.is_bash_denied(
        "bd-2", session_id="session-A", action_digest="d-ok"
    )
    assert not ag.is_bash_denied(
        "bd-2", session_id="session-A", action_digest="d-other"
    )


def test_denial_feedback_reaches_model_context_and_injection_buffer() -> None:
    """2026-11-03 roadmap SPEC-P2.4 (Nov 3 TUI audit §4): operator denial
    feedback must be routed into the model context (msg_mgr) and into the
    mid-run injection buffer — not dropped on a nonexistent orch.state.
    Added under the Nov 3/Nov 9 DP-10 revalidation (2027-01-02): the
    mechanism carried an explicit ``# SPEC-P2.4`` tag but had no dedicated
    regression test.
    """

    class _RecordingMsgMgr:
        def __init__(self) -> None:
            self.appended: list[tuple[str, str]] = []

        def append(self, role: str, content: str) -> None:
            self.appended.append((role, content))

    class _InjectionSource:
        def __init__(self) -> None:
            self._pending_injections: list[str] = []

    class _FakeOrchWithMsgMgr:
        def __init__(self) -> None:
            self.event_bus = _CapturingBus()
            self._permission_gate: Any = None
            self._permission_granted = False
            self.msg_mgr = _RecordingMsgMgr()
            self._injection_source = _InjectionSource()

    orch = _FakeOrchWithMsgMgr()
    _register_permission_gate_subscriptions(orch)

    orch.event_bus.handlers["tool.denial_feedback"](
        {"tool_id": "write_file", "feedback": "prefer the sandboxed path"}
    )

    expected = "Tool permission denied. Reason: prefer the sandboxed path"
    assert ("user", expected) in orch.msg_mgr.appended
    assert expected in orch._injection_source._pending_injections

    # Empty feedback is a no-op — the model is not notified.
    orch.event_bus.handlers["tool.denial_feedback"](
        {"tool_id": "write_file", "feedback": ""}
    )
    assert orch.msg_mgr.appended == [("user", expected)]

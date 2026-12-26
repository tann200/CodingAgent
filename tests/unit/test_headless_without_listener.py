"""HL-2: a headless run must not wait for an answer that cannot come.

Named test for the card (docs/TASKLIST.md, HL-2 — "Do not wait for
nobody"): when nobody can answer, the approval gate and ``ask_user``
refuse at once (< 2 s) with the true reason — who was missing and which
option would allow it — and "denied by the user" stays reserved for a
real denial.  The caller declares whether answers are possible (the TUI
yes, ``--task`` no); guessing from event-bus subscribers is not the
mechanism.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.core.orchestration import tool_execution_pipeline as pipe
from src.core.orchestration.permission_policy import (
    Behavior,
    PermissionPolicy,
    PermissionRule,
    reset_permission_policy,
)


@pytest.fixture(autouse=True)
def _isolated_policy():
    # Hermetic policy: the host machine's permissions.json must not leak in.
    reset_permission_policy(PermissionPolicy(rules=[]))
    yield
    reset_permission_policy(None)


class _GrantedEvent:
    def wait(self, timeout=None):
        return True


class _NeverEvent:
    def wait(self, timeout=None):
        return False


def _orch(**overrides):
    """Minimal orchestrator stub for the gate path (explicit attributes only —
    a MagicMock would fabricate truthy answers_possible/permission_policy)."""
    orch = SimpleNamespace(
        working_dir="/tmp/proj",
        event_bus=SimpleNamespace(publish_typed=lambda ev: None),
        _current_task_id="sess-hl2",
        permission_policy=None,
        active_agent=None,
    )
    for k, v in overrides.items():
        setattr(orch, k, v)
    return orch


def _blocking_gate_dance(orch, tool_call_id):
    """Run the gate on a worker thread against a gate that blocks until released.

    The fake gate signals entry, then waits for ``release``; the test asserts
    the call is still pending before any answer could arrive, releases it as
    granted, and returns the gate's result list.
    """
    gate_entered = threading.Event()
    release = threading.Event()

    class _BlockingGate:
        def wait(self, timeout=None):
            gate_entered.set()
            return release.wait(timeout=5.0)

    results: list = []

    def _call():
        try:
            results.append(
                pipe._run_permission_gate(
                    orch, "write_file", {"path": "x.py"}, tool_call_id, needs_gate=True
                )
            )
        except BaseException as exc:  # surface thread failures in the assert
            results.append(exc)

    def _rec(tool_id, session_id="", action_digest=""):
        return _BlockingGate()

    with (
        patch.object(pipe, "register_tool_gate", _rec),
        patch.object(pipe, "is_tool_denied", lambda *a, **k: False),
        patch.object(pipe, "discard_tool_denied", lambda *a, **k: None),
        patch("src.tools.tools_config.is_autonomous", return_value=False),
    ):
        t = threading.Thread(target=_call)
        t.start()
        assert gate_entered.wait(2.0), "the gate never reached the wait"
        assert results == [], "the gate returned before an answer could come"
        release.set()  # the answer arrives: granted
        t.join(5.0)
    return results


# ---------------------------------------------------------------------------
# Card test, part 1: a refused command returns in under 2 s with the true reason
# ---------------------------------------------------------------------------


def test_bash_gate_refuses_at_once_without_listener():
    registered: list = []

    def _rec(tool_id, session_id="", action_digest=""):
        registered.append(tool_id)
        return _GrantedEvent()

    orch = _orch(answers_possible=False)
    with (
        patch.object(pipe, "register_tool_gate", _rec),
        patch.object(pipe, "is_tool_denied", lambda *a, **k: False),
        patch.object(pipe, "discard_tool_denied", lambda *a, **k: None),
        patch("src.tools.tools_config.is_autonomous", return_value=False),
    ):
        t0 = time.monotonic()
        res = pipe._run_permission_gate(
            orch, "bash", {"command": "rm -rf build"}, "tc-hl2-bash", needs_gate=True
        )
        elapsed = time.monotonic() - t0

    assert elapsed < 2.0, f"the gate waited {elapsed:.1f}s for an answer that cannot come"
    assert res is not None and res["ok"] is False
    err = res["error"].lower()
    assert "nobody" in err or "no listener" in err, "the reason must say who was missing"
    assert "--autonomous-approve-bash" in res["error"], "the reason must name the allowing option"
    assert registered == [], "the refusal must not register or wait at the gate"


def test_tool_gate_refuses_at_once_without_listener():
    registered: list = []

    def _rec(tool_id, session_id="", action_digest=""):
        registered.append(tool_id)
        return _GrantedEvent()

    orch = _orch(answers_possible=False)
    with (
        patch.object(pipe, "register_tool_gate", _rec),
        patch.object(pipe, "is_tool_denied", lambda *a, **k: False),
        patch.object(pipe, "discard_tool_denied", lambda *a, **k: None),
        patch("src.tools.tools_config.is_autonomous", return_value=False),
    ):
        t0 = time.monotonic()
        res = pipe._run_permission_gate(
            orch, "write_file", {"path": "x.py"}, "tc-hl2-tool", needs_gate=True
        )
        elapsed = time.monotonic() - t0

    assert elapsed < 2.0, f"the gate waited {elapsed:.1f}s for an answer that cannot come"
    assert res is not None and res["ok"] is False
    err = res["error"].lower()
    assert "nobody" in err or "no listener" in err, "the reason must say who was missing"
    assert "--autonomous-approve write_file" in res["error"], "the reason must name the allowing option"
    assert registered == []


# ---------------------------------------------------------------------------
# Card test, part 2: the question returns in under 2 s with the true reason
# ---------------------------------------------------------------------------


def test_ask_user_refuses_at_once_without_listener():
    from src.tools import guardrails as guardrails_mod
    from src.tools.interaction_tools import ask_user

    # A bus WITHOUT subscribers: the old subscriber guess happened to fail
    # fast here, but the mechanism is the caller's declaration, not the guess.
    responder_bus = SimpleNamespace(
        has_subscribers=lambda name: False,
        subscribe=lambda *a: None,
        unsubscribe=lambda *a: None,
        publish=lambda *a: None,
    )
    token = guardrails_mod._ACTIVE_ORCHESTRATOR_VAR.set(
        SimpleNamespace(answers_possible=False, cancel_event=threading.Event())
    )
    try:
        with (
            patch("src.core.orchestration.event_bus.get_event_bus", return_value=responder_bus),
            patch("src.tools.tools_config.is_autonomous", return_value=False),
        ):
            t0 = time.monotonic()
            res = ask_user("Which approach should the fix take?")
            elapsed = time.monotonic() - t0
    finally:
        guardrails_mod._ACTIVE_ORCHESTRATOR_VAR.reset(token)

    assert elapsed < 2.0, f"ask_user waited {elapsed:.1f}s for an answer that cannot come"
    assert res["status"] == "error"
    err = res["error"].lower()
    assert "nobody" in err or "no listener" in err, "the reason must say who was missing"


# ---------------------------------------------------------------------------
# Card test, part 3: the TUI still waits
# ---------------------------------------------------------------------------


def test_tui_gate_still_waits_for_the_answer():
    """A run whose caller declared answers possible registers and waits."""
    results = _blocking_gate_dance(_orch(answers_possible=True), "tc-hl2-wait")
    assert results == [None], "the granted answer must be honoured after the wait"


def test_undeclared_run_keeps_waiting_for_answers():
    """An orchestrator that never declared keeps the legacy interactive wait."""
    results = _blocking_gate_dance(_orch(), "tc-hl2-default")
    assert results == [None], "the granted answer must be honoured after the wait"


# ---------------------------------------------------------------------------
# Trap pins: real denials keep their wording; timeouts do not borrow it;
# the approval rules themselves are untouched by the no-listener refusal.
# ---------------------------------------------------------------------------


def test_real_denial_keeps_denied_by_the_user_wording():
    registered: list = []

    def _rec(tool_id, session_id="", action_digest=""):
        registered.append(tool_id)
        return _GrantedEvent()

    orch = _orch(answers_possible=True)
    with (
        patch.object(pipe, "register_tool_gate", _rec),
        patch.object(pipe, "is_tool_denied", lambda *a, **k: True),
        patch.object(pipe, "discard_tool_denied", lambda *a, **k: None),
        patch("src.tools.tools_config.is_autonomous", return_value=False),
    ):
        res = pipe._run_permission_gate(
            orch, "write_file", {"path": "x.py"}, "tc-hl2-deny", needs_gate=True
        )

    assert res is not None and res["ok"] is False
    assert res["error"] == "Tool 'write_file' was denied by the user."
    assert registered == ["tc-hl2-deny"]


def test_gate_timeout_does_not_blame_the_user():
    orch = _orch(answers_possible=True)
    with (
        patch.object(pipe, "APPROVAL_TIMEOUT_SECONDS", 0.2),
        patch.object(pipe, "register_tool_gate", lambda *a, **k: _NeverEvent()),
        patch.object(pipe, "is_tool_denied", lambda *a, **k: False),
        patch.object(pipe, "discard_tool_denied", lambda *a, **k: None),
        patch("src.tools.tools_config.is_autonomous", return_value=False),
    ):
        res = pipe._run_permission_gate(
            orch, "write_file", {"path": "x.py"}, "tc-hl2-timeout", needs_gate=True
        )

    assert res is not None and res["ok"] is False
    assert "denied by the user" not in res["error"], "a timeout is not a real denial"
    assert "not approved" in res["error"]


def test_autonomous_allowlist_still_wins_without_listener():
    """The no-listener refusal must not touch the autonomous approval rules."""
    orch = _orch(answers_possible=False)
    with (
        patch.object(
            pipe, "register_tool_gate", lambda *a, **k: pytest.fail("must not register")
        ),
        patch("src.tools.tools_config.is_autonomous", return_value=True),
        patch("src.tools.tools_config.autonomous_command_allowed", return_value=True),
    ):
        res = pipe._run_permission_gate(
            orch, "bash", {"command": "ls"}, "tc-hl2-auto", needs_gate=True
        )
    assert res is None, "an allowlisted autonomous command must still run"


def test_policy_allow_rule_still_wins_without_listener():
    """A permissions.json Allow rule must still skip the gate."""
    reset_permission_policy(
        PermissionPolicy(rules=[PermissionRule(pattern="git_commit", behavior=Behavior.ALLOW)])
    )
    orch = _orch(answers_possible=False)
    with patch.object(
        pipe, "register_tool_gate", lambda *a, **k: pytest.fail("must not register")
    ):
        res = pipe._run_permission_gate(
            orch, "git_commit", {}, "tc-hl2-allow", needs_gate=True
        )
    assert res is None, "an explicit Allow rule must still skip the prompt"


# ---------------------------------------------------------------------------
# The declaration wiring: --task says no, the TUI says yes.
# ---------------------------------------------------------------------------


def test_headless_task_declares_no_listener(tmp_path):
    """run_headless (--task) declares that nobody can answer."""
    from src.cli.headless_runner import run_headless

    captured: dict = {}
    orch = MagicMock()
    orch.event_bus = MagicMock()
    orch.get_current_task_id.return_value = "hl2-wiring"
    orch._usage_buffer = {"input_tokens": 1, "output_tokens": 1}
    orch.run_agent_once.return_value = {
        "status": "completed",
        "assistant_message": "done",
        "work_summary": "summary",
        "receipt": {"outcome": "success", "summary_line": "ok"},
    }

    def _ctor(**kwargs):
        captured.update(kwargs)
        return orch

    with patch("src.core.orchestration.orchestrator.Orchestrator", side_effect=_ctor):
        rc = run_headless(
            task="hl2 wiring check",
            output_format="json",
            workdir=str(tmp_path),
            private=True,
        )

    assert captured.get("answers_possible") is False, "--task must declare no listener"
    assert rc == 0


def test_tui_bridge_declares_answers_possible(tmp_path):
    """The TUI bridge declares that the listener can answer."""
    from tui.tui_src.ui.core_bridge import _make_orchestrator

    captured: dict = {}

    def _ctor(**kwargs):
        captured.update(kwargs)
        return MagicMock()

    with patch("src.core.orchestration.orchestrator.Orchestrator", side_effect=_ctor):
        _make_orchestrator(working_dir=tmp_path, event_bus=MagicMock(), trusted=True)

    assert captured.get("answers_possible") is True, "the TUI must declare an answerable run"

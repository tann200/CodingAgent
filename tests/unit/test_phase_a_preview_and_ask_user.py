"""Regression tests for Phase A Step 2:
- A2: PREV-1 diff preview requires_confirmation propagation, SideBySideDiff &
  InlineDiff Accept/Reject round-trips, InlineDiff CSS rules.
- A6: ask_user request_id correlation, cancellation unblocking, AgentBridge
  subscription, and QuestionPromptBar TUI Pilot interaction.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from src.core.messaging.event_types import AgentWaitingForUser, FileDiffPreview
from src.core.orchestration.event_bus import EventBus
from src.tools._diff_gate import _publish_diff_preview, reset_preview_gate
from src.tools.interaction_tools import ask_user
from tui.tui_src.ui._bridge_subscriptions import TYPED_EVENT_ROUTING
from tui.tui_src.ui.components.question_bar import PendingQuestion, QuestionPromptBar


# ---------------------------------------------------------------------------
# A2: PREV-1 Diff Preview Confirmation & InlineDiff CSS
# ---------------------------------------------------------------------------


def test_file_diff_preview_event_includes_requires_confirmation():
    ev = FileDiffPreview(
        path="foo.py", diff="--- a\n+++ b\n", is_new_file=True, requires_confirmation=True
    )
    d = ev.to_dict()
    assert d["requires_confirmation"] is True


def test_publish_diff_preview_forwards_requires_confirmation():
    bus = EventBus()
    received: List[Dict[str, Any]] = []
    bus.subscribe("file.diff.preview", lambda p: received.append(p))

    with patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus):
        _publish_diff_preview(
            "demo.py", "+hello\n", is_new_file=True, requires_confirmation=True
        )

    assert len(received) == 1
    assert received[0]["requires_confirmation"] is True
    assert received[0]["path"] == "demo.py"
    assert received[0]["preview_truncated"] is False
    assert received[0]["preview_redacted"] is False


def test_publish_diff_preview_redacts_and_bounds_large_diffs(monkeypatch):
    from src.tools import _diff_gate

    published: Dict[str, Any] = {}

    class _Bus:
        def publish(self, name: str, payload: Dict[str, Any]) -> None:
            published["name"] = name
            published["payload"] = payload

    monkeypatch.setattr(_diff_gate, "_MAX_PREVIEW_DIFF_CHARS", 40)
    secret = "ghp_" + "A" * 36
    diff = "prefix " + secret + " " + ("y" * 80)
    with patch("src.core.orchestration.event_bus.get_event_bus", return_value=_Bus()):
        assert _diff_gate._publish_diff_preview("/tmp/demo.txt", diff, requires_confirmation=True) is True

    payload = published["payload"]
    assert payload["preview_truncated"] is True
    assert payload["preview_redacted"] is True
    assert secret not in payload["diff"]
    assert "truncated" in payload["diff"].lower()
    assert "redacted" in payload["diff"].lower()


def test_write_file_preview_confirmation_accept_does_not_deadlock(tmp_path: Path):
    from src.tools._diff_gate import resolve_preview_gate
    from src.tools._file_io import write_file

    reset_preview_gate()
    bus = EventBus()
    seen_payloads: List[Dict[str, Any]] = []

    def _auto_accept(payload: Dict[str, Any]) -> None:
        seen_payloads.append(payload)
        assert payload.get("requires_confirmation") is True
        resolve_preview_gate(payload["preview_id"], approved=True)

    bus.subscribe("file.diff.preview", _auto_accept)

    with (
        patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus),
        patch("src.tools._file_io._run_formatter", side_effect=AssertionError("must not format approved bytes")) as formatter,
        patch("src.tools.tools_config.requires_preview_confirmation", return_value=True),
    ):
        res = write_file("hello.py", "print('hi')\n", workdir=tmp_path)

    assert res["status"] == "ok"
    assert (tmp_path / "hello.py").read_text(encoding="utf-8") == "print('hi')\n"
    assert len(seen_payloads) == 1
    assert seen_payloads[0]["requires_confirmation"] is True
    assert "+print('hi')" in seen_payloads[0]["diff"]
    formatter.assert_not_called()
    reset_preview_gate()


def test_inline_diff_has_css_rules_in_app_tcss():
    css_path = Path("tui/tui_src/ui/styles/app.tcss")
    css = css_path.read_text(encoding="utf-8")
    assert "InlineDiff" in css
    assert "InlineDiff .sbs_actions" in css


def test_delete_file_preview_confirmation_accept(tmp_path: Path):
    from src.tools._diff_gate import resolve_preview_gate
    from src.tools._file_io import delete_file
    from src.tools.guardrails import mark_file_read

    target = tmp_path / "gone.txt"
    target.write_text("bye\n", encoding="utf-8")
    mark_file_read(str(target))
    reset_preview_gate()
    bus = EventBus()
    seen: List[Dict[str, Any]] = []

    def _auto_accept(payload: Dict[str, Any]) -> None:
        seen.append(payload)
        resolve_preview_gate(payload["preview_id"], approved=True)

    bus.subscribe("file.diff.preview", _auto_accept)
    with (
        patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus),
        patch("src.tools.tools_config.requires_preview_confirmation", return_value=True),
    ):
        res = delete_file("gone.txt", workdir=tmp_path)

    assert res["status"] == "ok"
    assert not target.exists()
    assert seen and "DELETE" in seen[0]["diff"]
    reset_preview_gate()


def test_rename_file_preview_confirmation_reject(tmp_path: Path):
    from src.tools._diff_gate import resolve_preview_gate
    from src.tools._file_io import rename_file
    from src.tools.guardrails import mark_file_read

    src = tmp_path / "a.txt"
    src.write_text("a\n", encoding="utf-8")
    mark_file_read(str(src))
    reset_preview_gate()
    bus = EventBus()

    def _auto_reject(payload: Dict[str, Any]) -> None:
        resolve_preview_gate(payload["preview_id"], approved=False)

    bus.subscribe("file.diff.preview", _auto_reject)
    with (
        patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus),
        patch("src.tools.tools_config.requires_preview_confirmation", return_value=True),
    ):
        res = rename_file("a.txt", "b.txt", workdir=tmp_path)

    assert res["status"] == "rejected"
    assert src.exists()
    assert not (tmp_path / "b.txt").exists()
    reset_preview_gate()


def test_apply_patch_preview_confirmation_accept(tmp_path: Path):
    """DP-7: apply_patch routes through the preview gate; approved bytes land at dispatch."""
    from src.tools._diff_gate import resolve_preview_gate
    from src.tools.guardrails import mark_file_read
    from src.tools.patch_tools import apply_patch

    source = tmp_path / "source.txt"
    source.write_text("before\n", encoding="utf-8")
    mark_file_read(str(source))
    reset_preview_gate()
    bus = EventBus()
    seen: List[Dict[str, Any]] = []

    def _auto_accept(payload: Dict[str, Any]) -> None:
        seen.append(payload)
        assert payload.get("requires_confirmation") is True
        resolve_preview_gate(payload["preview_id"], approved=True)

    bus.subscribe("file.diff.preview", _auto_accept)
    patch_text = "--- a/source.txt\n+++ b/source.txt\n@@ -1 +1 @@\n-before\n+after\n"
    with (
        patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus),
        patch("src.tools.tools_config.requires_preview_confirmation", return_value=True),
    ):
        res = apply_patch("source.txt", patch_text, workdir=tmp_path)

    assert res["status"] == "ok"
    assert source.read_text(encoding="utf-8") == "after\n"
    assert seen and "after" in seen[0]["diff"]
    reset_preview_gate()


def test_rename_file_preview_confirmation_accept(tmp_path: Path):
    """DP-7: rename_file commits the move only after the preview gate approves it."""
    from src.tools._diff_gate import resolve_preview_gate
    from src.tools._file_io import rename_file
    from src.tools.guardrails import mark_file_read

    src = tmp_path / "a.txt"
    src.write_text("a\n", encoding="utf-8")
    mark_file_read(str(src))
    reset_preview_gate()
    bus = EventBus()
    seen: List[Dict[str, Any]] = []

    def _auto_accept(payload: Dict[str, Any]) -> None:
        seen.append(payload)
        assert payload.get("requires_confirmation") is True
        resolve_preview_gate(payload["preview_id"], approved=True)

    bus.subscribe("file.diff.preview", _auto_accept)
    with (
        patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus),
        patch("src.tools.tools_config.requires_preview_confirmation", return_value=True),
    ):
        res = rename_file("a.txt", "b.txt", workdir=tmp_path)

    assert res["status"] == "ok"
    assert res.get("renamed")
    assert not src.exists()
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "a\n"
    assert seen and "RENAME" in seen[0]["diff"]
    reset_preview_gate()


# ---------------------------------------------------------------------------
# A6: ask_user correlation, cancellation & QuestionPromptBar TUI Pilot
# ---------------------------------------------------------------------------


def test_agent_waiting_for_user_is_routed_in_tui_bridge():
    assert ("AgentWaitingForUser", "_on_waiting_for_user") in TYPED_EVENT_ROUTING
    ev = AgentWaitingForUser(question="Proceed?", choices=["Yes", "No"], request_id="abc123")
    assert ev.to_dict()["request_id"] == "abc123"


def test_waiting_for_user_typed_event_keeps_the_raw_question():
    """The question tool publishes raw_question next to the display question (whose
    text carries the choices).  The typed event the TUI question bar is fed must carry
    raw_question: an unknown key in the payload killed the typed build, so the bar
    never opened for a model question.  Bug-hunt probe: _build_typed_event -> None."""
    from src.core.orchestration.event_bus import _build_typed_event

    ev = _build_typed_event(
        "agent.waiting_for_user",
        {
            "request_id": "r1",
            "question": "Proceed?\n\nOptions:\n  1. Yes\n  2. No",
            "raw_question": "Proceed?",
            "choices": ["Yes", "No"],
        },
    )
    assert ev is not None, "the typed event must build from the published payload"
    assert ev.raw_question == "Proceed?"
    assert ev.to_dict().get("raw_question") == "Proceed?"


def test_ask_user_correlates_request_id_and_handles_cancel():
    bus = EventBus()
    captured: List[Dict[str, Any]] = []

    def _on_wait(payload: Dict[str, Any]) -> None:
        captured.append(payload)
        # Send wrong request_id first (must be ignored), then the matching one
        bus.publish("user.response", {"request_id": "wrong-id", "answer": "wrong"})
        bus.publish(
            "user.response",
            {"request_id": payload["request_id"], "answer": "2"},
        )

    bus.subscribe("agent.waiting_for_user", _on_wait)
    with (
        patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus),
        patch("src.tools.tools_config.is_autonomous", return_value=False),
    ):
        res = ask_user("Choose test runner", choices=["pytest", "unittest"])

    assert res["status"] == "ok"
    assert res["answer"] == "unittest"
    assert res["choice_index"] == 1
    assert captured and captured[0]["request_id"]


def test_ask_user_unblocks_on_cancel_event():
    bus = EventBus()
    bus.subscribe("agent.waiting_for_user", lambda p: None)

    cancel_ev = threading.Event()
    cancel_ev.set()

    class _FakeOrch:
        cancel_event = cancel_ev

    with (
        patch("src.core.orchestration.event_bus.get_event_bus", return_value=bus),
        patch("src.tools.tools_config.is_autonomous", return_value=False),
        patch("src.tools.guardrails._ACTIVE_ORCHESTRATOR_VAR") as mock_var,
    ):
        mock_var.get.return_value = _FakeOrch()
        res = ask_user("Should we continue?")

    assert res["status"] == "cancelled"


@pytest.mark.asyncio
async def test_question_prompt_bar_choice_and_cancel_pilot():
    from textual.app import App, ComposeResult

    answers: List[tuple[str, str, bool]] = []

    class _HostApp(App):
        def compose(self) -> ComposeResult:
            yield QuestionPromptBar(id="qbar")

        def on_question_prompt_bar_answered(self, event: QuestionPromptBar.Answered) -> None:
            answers.append((event.request_id, event.answer, event.cancelled))

    app = _HostApp()
    async with app.run_test() as pilot:
        bar = app.query_one("#qbar", QuestionPromptBar)
        bar.enqueue(PendingQuestion(request_id="q1", question="Pick one", choices=["Alpha", "Beta"]))
        await pilot.pause()
        assert bar.has_class("visible")

        await pilot.click("#question_choice_1")
        await pilot.pause()
        assert answers == [("q1", "Beta", False)]
        assert not bar.has_class("visible")

        # Test Esc cancel
        bar.enqueue(PendingQuestion(request_id="q2", question="Free text?"))
        await pilot.pause()
        bar.focus()
        await pilot.press("escape")
        await pilot.pause()
        assert answers[-1] == ("q2", "", True)

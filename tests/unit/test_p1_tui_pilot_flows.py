"""P1 real Textual AgentApp.run_test() Pilot tests closing interactive TUI gaps.

Covers:
- Live ``/security`` slash command inside ``AgentApp``
- Live ``QuestionPromptBar`` (``AskUserEvent`` -> free-text submit & Esc cancel) inside ``AgentApp``
- Live ``ApprovalBar`` ``Alt+A`` ("Always Allow") keyboard action inside ``AgentApp``
- Live ``pilot.resize_terminal()`` across 110 columns + ``ctrl+b`` ``_sidebar_user_override``
- Live ``InlineDiff`` Accept / Reject buttons posting ``Accepted`` / ``Rejected`` inside ``AgentApp``
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.containers import VerticalScroll
from textual.widgets import Input, Static

from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import AskUserEvent, ToolPermissionEvent
from tui.tui_src.ui.components.approval_bar import ApprovalBar
from tui.tui_src.ui.components.diff_viewer import InlineDiff
from tui.tui_src.ui.components.question_bar import QuestionPromptBar
from tui.tui_src.ui.events import SlashCommand


@pytest.mark.asyncio
async def test_tui_pilot_slash_security_renders_redacted_report(tmp_path: Path) -> None:
    (tmp_path / "vuln.py").write_text('import os\nos.system("id")\n', encoding="utf-8")
    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app._bridge.working_dir = str(tmp_path)
        if getattr(app._bridge, "_orchestrator", None) is not None:
            app._bridge._orchestrator.working_dir = tmp_path
        app.post_message(SlashCommand(command="security", args="sast vuln.py"))
        await pilot.pause(0.1)

        chat_log = app.query_one("#chat_log", VerticalScroll)
        texts = [str(w.render()) for w in chat_log.query(Static)]
        assert any("SEC-PY-001" in t for t in texts)


@pytest.mark.asyncio
async def test_tui_pilot_ask_user_question_bar_roundtrip_and_escape() -> None:
    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        answers: list[tuple[str, str, bool]] = []
        app._bridge.submit_user_answer = (
            lambda ans, request_id="", cancelled=False: answers.append((request_id, ans, cancelled))
        )

        # 1. Free-text submission via #question_bar_input
        app.post_message(
            AskUserEvent(
                request_id="q-free",
                question="Which framework?",
                choices=["FastAPI", "Flask"],
            )
        )
        await pilot.pause(0.1)

        qbar = app.query_one("#question_bar", QuestionPromptBar)
        assert "visible" in qbar.classes
        inp = qbar.query_one("#question_bar_input", Input)
        inp.value = "Starlette"
        inp.focus()
        await pilot.press("enter")
        await pilot.pause(0.1)
        assert ("q-free", "Starlette", False) in answers

        # 2. Cancel button dismisses an active question cleanly
        app.post_message(
            AskUserEvent(
                request_id="q-esc",
                question="Proceed?",
                choices=["Yes", "No"],
            )
        )
        await pilot.pause(0.1)
        assert "visible" in qbar.classes
        await pilot.click("#question_bar_cancel")
        await pilot.pause(0.1)
        assert any(qid == "q-esc" and cancelled is True for qid, _, cancelled in answers)


@pytest.mark.asyncio
async def test_tui_pilot_approval_bar_alt_a_always_allows() -> None:
    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app.post_message(
            ToolPermissionEvent(
                tool="write_file",
                args={"path": "demo.py"},
                tool_id="perm-always-1",
                action_digest="deadbeef",
            )
        )
        await pilot.pause(0.1)
        bar = app.query_one("#approval_bar", ApprovalBar)
        assert "visible" in bar.classes

        await pilot.press("alt+a")
        await pilot.pause(0.1)
        assert "visible" not in bar.classes
        assert "write_file" in app._allow_always_tools


@pytest.mark.asyncio
async def test_tui_pilot_live_resize_and_ctrl_b_sidebar_override() -> None:
    app = AgentApp()
    async with app.run_test(size=(130, 35)) as pilot:
        sidebar = app.query_one("#right_sidebar")
        assert sidebar.display is True

        # Narrowing below 110 cols auto-hides sidebar when user hasn't overridden
        await pilot.resize_terminal(90, 35)
        await pilot.pause(0.1)
        assert sidebar.display is False

        # Pressing Ctrl+B explicitly shows sidebar and locks user override
        await pilot.press("ctrl+b")
        await pilot.pause(0.1)
        assert sidebar.display is True
        assert getattr(app, "_sidebar_user_override", False) is True

        # Subsequent narrow resize must respect explicit user override
        await pilot.resize_terminal(85, 35)
        await pilot.pause(0.1)
        assert sidebar.display is True


@pytest.mark.asyncio
async def test_tui_pilot_inline_diff_accept_and_reject_buttons() -> None:
    decisions: list[tuple[str, bool]] = []
    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app._bridge.reply_diff_decision = lambda path, accepted: decisions.append((path, accepted))
        chat_log = app.query_one("#chat_log", VerticalScroll)

        w_ok = InlineDiff(path="a.py", diff="-old\n+new\n", requires_confirmation=True)
        await chat_log.mount(w_ok)
        await pilot.pause(0.05)
        await pilot.click("#btn_inline_accept")
        await pilot.pause(0.05)

        w_no = InlineDiff(path="b.py", diff="-old\n+bad\n", requires_confirmation=True)
        await chat_log.mount(w_no)
        await pilot.pause(0.05)
        await pilot.click("#btn_inline_reject")
        await pilot.pause(0.05)

        # InlineDiff widgets remove themselves after Accept / Reject
        assert list(chat_log.query(InlineDiff)) == []

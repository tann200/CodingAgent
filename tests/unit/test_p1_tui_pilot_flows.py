"""P1 real Textual AgentApp.run_test() Pilot tests closing interactive TUI gaps.

Covers:
- Live ``/security`` slash command inside ``AgentApp``
- Live ``QuestionPromptBar`` (``AskUserEvent`` -> free-text submit & Esc cancel) inside ``AgentApp``
- Live ``ApprovalBar`` ``Alt+A`` ("Always Allow") keyboard action inside ``AgentApp``
- Live ``pilot.resize_terminal()`` across 110 columns + ``ctrl+b`` ``_sidebar_user_override``
- Live ``InlineDiff`` Accept / Reject buttons posting ``Accepted`` / ``Rejected`` inside ``AgentApp``
- Live ``/revert`` conflict-preview journey (preview -> refusal -> ``--force`` restore)
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.containers import VerticalScroll
from textual.widgets import Input, Static

from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import AskUserEvent, DiffPreviewEvent, ToolPermissionEvent
from tui.tui_src.ui.components.approval_bar import ApprovalBar
from tui.tui_src.ui.components.diff_viewer import InlineDiff
from tui.tui_src.ui.components.question_bar import QuestionPromptBar
from tui.tui_src.ui.events import SlashCommand
from tui.tui_src.ui.start_view import show_start_view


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
        show_start_view(app, False)  # the sidebar belongs to a conversation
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
    decisions: list[tuple[str, str, bool]] = []
    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app._settings.set("diff_style", "inline")
        app._bridge._bus.subscribe(
            "preview.confirmed", lambda p: decisions.append((p["path"], p["preview_id"], True)),
        )
        app._bridge._bus.subscribe(
            "preview.rejected", lambda p: decisions.append((p["path"], p["preview_id"], False)),
        )
        chat_log = app.query_one("#chat_log", VerticalScroll)

        app.post_message(DiffPreviewEvent("a.py", "-old\n+new\n", requires_confirmation=True, preview_id="file-preview:a"))
        await pilot.pause(0.05)
        await pilot.click("#btn_inline_accept")
        await pilot.pause(0.05)

        app.post_message(DiffPreviewEvent("a.py", "-new\n+bad\n", requires_confirmation=True, preview_id="file-preview:b"))
        await pilot.pause(0.05)
        await pilot.click("#btn_inline_reject")
        await pilot.pause(0.05)

        assert list(chat_log.query(InlineDiff)) == []
        assert decisions == [
            ("a.py", "file-preview:a", True), ("a.py", "file-preview:b", False),
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("style", ["inline", "side-by-side"])
async def test_tui_pilot_required_diff_displays_tail_and_preview_limitations(style: str) -> None:
    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app._settings.set("diff_style", style)
        diff = "+line\n" * 110 + "+tail-of-preview\n"
        app.post_message(DiffPreviewEvent(
            "a.txt", diff, requires_confirmation=True, preview_id="file-preview:large",
            truncated=True, redacted=True,
        ))
        await pilot.pause()
        chat_log = app.query_one("#chat_log", VerticalScroll)
        rendered = " ".join(str(w.render()) for w in chat_log.query(Static))
        assert "tail-of-preview" in rendered
        assert "full content not shown" in rendered
        assert "sensitive values redacted" in rendered


@pytest.mark.asyncio
async def test_tui_pilot_slash_revert_by_snapshot_id_and_unknown_id(tmp_path: Path) -> None:
    from src.core.orchestration.rollback_manager import RollbackManager

    target = tmp_path / "demo.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    rm = RollbackManager(tmp_path)
    snap_id = rm.snapshot_files([str(target)], snapshot_id="snap_revert_ok")
    target.write_text("VALUE = 999\n", encoding="utf-8")

    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app._bridge.working_dir = str(tmp_path)
        if getattr(app._bridge, "_orchestrator", None) is not None:
            app._bridge._orchestrator.working_dir = tmp_path

        # Valid snapshot ID restores file on disk
        app.post_message(SlashCommand(command="revert", args=snap_id))
        await pilot.pause(0.1)
        assert target.read_text(encoding="utf-8") == "VALUE = 1\n"

        # Unknown snapshot ID mounts a clear error message
        app.post_message(SlashCommand(command="revert", args="nonexistent_snap_99"))
        await pilot.pause(0.1)
        chat_log = app.query_one("#chat_log", VerticalScroll)
        texts = [str(w.render()) for w in chat_log.query(Static)]
        assert any("Revert failed" in t for t in texts)


@pytest.mark.asyncio
async def test_tui_pilot_slash_revert_conflict_preview_journey(tmp_path: Path) -> None:
    from src.core.orchestration.rollback_manager import RollbackManager

    target = tmp_path / "demo.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    rm = RollbackManager(tmp_path)
    snap_id = rm.capture_preimages(
        ["demo.py"], snapshot_id="snap_conflict_journey",
        expected_revision=1, step_id="journey",
    )
    # The agent's edit lands and its post-edit state is journaled...
    target.write_text("VALUE = 2\n", encoding="utf-8")
    assert rm.record_snapshot_post_state(snap_id, tracked_paths=["demo.py"], revision=1) is True
    # ...then an external change diverges the target after the snapshot.
    target.write_text("VALUE = 999\n", encoding="utf-8")

    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app._bridge.working_dir = str(tmp_path)
        if getattr(app._bridge, "_orchestrator", None) is not None:
            app._bridge._orchestrator.working_dir = tmp_path

        # 1) Plain /revert previews the conflict, refuses, changed target survives.
        app.post_message(SlashCommand(command="revert", args=snap_id))
        chat_log = app.query_one("#chat_log", VerticalScroll)
        for _ in range(40):
            await pilot.pause(0.05)
            texts = [str(w.render()) for w in chat_log.query(Static)]
            if any("Revert blocked" in t for t in texts):
                break
        texts = [str(w.render()) for w in chat_log.query(Static)]
        assert any("Conflicts (changed since snapshot): 1" in t for t in texts)
        assert any("Revert blocked for changed target(s)" in t for t in texts)
        assert target.read_text(encoding="utf-8") == "VALUE = 999\n"

        # 2) Explicit --force override restores the captured preimage.
        app.post_message(SlashCommand(command="revert", args=f"{snap_id} --force"))
        for _ in range(40):
            await pilot.pause(0.05)
            if target.read_text(encoding="utf-8") == "VALUE = 1\n":
                break
        assert target.read_text(encoding="utf-8") == "VALUE = 1\n"
        texts = [str(w.render()) for w in chat_log.query(Static)]
        assert any("Reverted snapshot" in t for t in texts)


@pytest.mark.asyncio
async def test_tui_pilot_slash_interrupt_reasoning_mcp_and_skill_commands(tmp_path: Path) -> None:
    app = AgentApp()
    async with app.run_test(size=(120, 35)) as pilot:
        app._bridge.working_dir = str(tmp_path)
        if getattr(app._bridge, "_orchestrator", None) is not None:
            app._bridge._orchestrator.working_dir = tmp_path

        interrupted = {"count": 0}
        app._bridge.force_interrupt = lambda: interrupted.__setitem__("count", interrupted["count"] + 1)

        app.post_message(SlashCommand(command="interrupt", args=""))
        app.post_message(SlashCommand(command="reasoning", args="status"))
        app.post_message(SlashCommand(command="mcp", args="list"))
        app.post_message(SlashCommand(command="skills", args="quality-engineering"))
        await pilot.pause(0.15)

        assert interrupted["count"] == 1
        chat_log = app.query_one("#chat_log", VerticalScroll)
        joined = "\n".join(str(w.render()) for w in chat_log.query(Static))
        assert "Reasoning" in joined or "reasoning" in joined.lower()
        assert "quality-engineering" in joined

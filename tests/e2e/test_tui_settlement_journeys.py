"""Mounted approval gates and failed edits, from keyboard input to disk."""
import pytest

from src.core.orchestration import approval_gate as gates
from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components import ApprovalBar

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("failure", [False, True])
async def test_failed_edit_receipt_matches_disk(workspace, monkeypatch, failure):  # noqa: F811
    monkeypatch.setenv("CODINGAGENT_ON_FAILURE", "undo")  # the strict mode; "keep" is the default (FA26-63)
    app = AgentApp(working_dir=workspace, trusted=True)
    orch = app._bridge._orchestrator
    path = workspace / "calc.py"
    original = path.read_text()
    _bind_scripted_llm(monkeypatch, app, [
        "```yaml\nname: read_file\narguments:\n  path: calc.py\n```",
        "```yaml\nname: edit_file_atomic\narguments:\n  path: calc.py\n"
        "  old_string: a - b\n  new_string: a * b\n```",
        "Changed the operator.",
    ] + ["I could not fix the failing check."] * 8)
    snapshots = []
    rollback = orch.rollback_manager.rollback

    # FA26-21: the step-rollback chokepoint passes a ``reason`` keyword;
    # the fake accepts it and forwards it to the real rollback.
    def restore(snapshot, reason=""):
        snapshots.append((snapshot, path.read_text()))
        if failure:
            return {"ok": False, "failed_files": ["calc.py"]}
        return rollback(snapshot, reason=reason)

    monkeypatch.setattr(orch.rollback_manager, "rollback", restore)
    async with app.run_test(size=(155, 60)) as pilot:
        await pilot.press(*"fix", "space", *"addition", "enter")
        assert await _wait_until(pilot, lambda: len(app.query(".task_receipt_card")) == 1
                                 and not app.agent_running, timeout=25)
        receipt = app._latest_receipt
        assert snapshots and "a * b" in snapshots[0][1]
        assert "tests" in receipt["checks_failed"], receipt
        assert receipt["outcome"] == ("recovery-required" if failure else "blocked")
        assert receipt["settlement"] == ("rollback_failed" if failure else "rolled_back")
        assert path.read_text() == (snapshots[0][1] if failure else original)
        if failure:
            assert orch._step_snapshot_id == snapshots[0][0]
            assert "calc.py" in str(receipt["residual_files"])
        else:
            assert not orch._step_snapshot_id
        jump = app.query_one("#jump_to_latest_btn")
        if jump.display:
            assert await pilot.click(jump)
        assert await _wait_until(pilot, lambda: bool(app.query(".task_receipt_evidence CollapsibleTitle")), timeout=3)
        title = app.query_one(".task_receipt_evidence CollapsibleTitle")
        title.scroll_visible(animate=False)
        await pilot.pause()
        assert await pilot.click(title)
        assert await _wait_until(pilot, lambda: "Checks & Evidence:" in screen_text(app), timeout=3)
        assert receipt["settlement"] in screen_text(app)
        assert await pilot.click("#user_input")
        await pilot.press(*"/diff", "enter")
        assert await _wait_until(pilot, lambda: "Working-directory diff" in screen_text(app), timeout=4)
        current_diff = screen_text(app).split("Working-directory diff", 1)[1]
        assert ("+    return a * b" in current_diff) == failure
        assert ("no unstaged changes" in current_diff) != failure


@pytest.mark.parametrize("interrupt", ["escape", "ctrl+q"])
async def test_pending_gate_interrupt_and_other_session(workspace, monkeypatch, interrupt):  # noqa: F811
    first = AgentApp(working_dir=workspace, trusted=True)
    other_dir = workspace.parent / "other"
    other_dir.mkdir()
    # S8 item 2: an empty folder asks before its first task; this test is
    # about the gate interrupt, so the questions are already skipped.
    from src.core.security.change_review.setup_questions import skip_setup_questions

    skip_setup_questions(other_dir)
    second = AgentApp(working_dir=other_dir, trusted=True)
    for app in (first, second):
        app.active_role = "operational"
        app._bridge.set_active_role("operational")
    command = (
        "```yaml\nname: bash\narguments:\n"
        "  command: python3 -c \"from pathlib import Path; Path('count.txt').open('a').write('x')\"\n```"
    )
    async with second.run_test(size=(140, 50)) as b:
        async with first.run_test(size=(140, 50)) as a:
            bars = [app.query_one("#approval_bar", ApprovalBar) for app in (first, second)]
            for app, pilot, bar in zip((first, second), (a, b), bars):
                _bind_scripted_llm(monkeypatch, app, [command, "Finished the request."])
                await pilot.press(*"append", "space", *"count", "enter")
                assert await _wait_until(pilot, lambda: bar.pending_count == 1, timeout=10)
            ids = [bar.active_item.raw_tid for bar in bars]
            assert ids[0] != ids[1] and all(gates.is_tool_pending(tid) for tid in ids)
            sessions = [app._bridge.current_session_id() for app in (first, second)]
            assert sessions[0] != sessions[1]
            digest = bars[1].active_item.action_digest
            assert digest and not gates.resolve_tool_gate(ids[1], True, sessions[0], digest)
            assert not gates.resolve_tool_gate(ids[1], True, sessions[1], "wrong")
            assert bars[1].pending_count == 1 and gates.is_tool_pending(ids[1])
            if interrupt == "escape":
                await a.press("escape", "escape")
                assert await _wait_until(a, lambda: not first.agent_running, timeout=5)
                assert first._latest_receipt["outcome"] == "cancelled"
                # FA26-24: the UI cleanup lags the state flip under load; wait
                # with the same predicates instead of bare assertions.
                assert await _wait_until(a, lambda: not bars[0].pending_count, timeout=5)
                assert await _wait_until(a, lambda: not first.query(".approval_row"), timeout=5)
                assert await _wait_until(a, lambda: "Approvals:" not in screen_text(first), timeout=5)
            else:
                await a.press("ctrl+q")
        assert not gates.is_tool_pending(ids[0]) and not (workspace / "count.txt").exists()
        assert gates.is_tool_pending(ids[1]) and not (other_dir / "count.txt").exists()
        await b.press("alt+y")
        assert await _wait_until(b, lambda: not second.agent_running, timeout=12)
        assert not gates.is_tool_pending(ids[1])
        assert (other_dir / "count.txt").read_text() == "x"
        assert not (workspace / "count.txt").exists()

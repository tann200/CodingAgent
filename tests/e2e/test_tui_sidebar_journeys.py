"""DP-13e: compare the mounted sidebar with requests and session state."""
import pytest

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.messaging.event_types import TaskQueueUpdated
from tests.e2e.test_tui_user_journeys import (
    _wait_until, chat_endpoint, screen_text, workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.start_view import show_start_view

pytestmark = pytest.mark.asyncio


def _in_and_out(app) -> str:
    """Counted, but only shown by /status (TUI-33)."""
    return str(app.query_one("#sb_context").render())


async def test_sidebar_breakpoint_override_and_queue(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(121, 55)) as pilot:
        show_start_view(app, False)  # the sidebar belongs to a conversation
        panel = app.query_one("#right_sidebar")
        for width in (121, 120, 119, 120):
            await pilot.resize_terminal(width, 55)
            assert panel.display == (width >= 120)
            assert ("CONTEXT" in screen_text(app)) == panel.display
        await pilot.press("ctrl+b")
        for width in (119, 121):
            await pilot.resize_terminal(width, 55)
            assert not panel.display
        await pilot.press("ctrl+b")
        await pilot.resize_terminal(119, 55)
        assert panel.display and "CONTEXT" in screen_text(app)
        # A separate backend queue reports via the scoped typed bus. Exercise
        # composition with user-entered prompts and discard foreign sessions.
        bus = app._bridge._bus
        bus.publish_typed(TaskQueueUpdated(pending_tasks=2, queue_size=3, session_id=app._session_id))
        assert await _wait_until(pilot, lambda: "Pending: 2 | Queue: 3" in screen_text(app), timeout=3)
        bus.publish_typed(TaskQueueUpdated(pending_tasks=8, queue_size=7, session_id="other"))
        for command, count in (("one", 1), ("two", 2), ("pop", 1), ("clear", 0), ("three", 1)):
            await pilot.press(*"/queue", "space", *command, "enter")
            assert len(app._queued_messages) == count
            assert f"Pending: 2 | Queue: {3 + count}" in screen_text(app)
        await pilot.press(*"/new", "enter")
        assert not app._queued_messages
        assert "Queue:" not in screen_text(app)


async def test_sidebar_provider_usage_and_new_session(workspace, chat_endpoint):  # noqa: F811
    endpoint, turns, release, models = chat_endpoint
    app = AgentApp(working_dir=workspace, trusted=True)
    orch = app._bridge._orchestrator
    orch.adapter = OpenAICompatibleAdapter(base_url=endpoint, default_model="local-chat")
    orch._provider_name = "openai_compat"
    async with app.run_test(size=(150, 60)) as pilot:
        try:
            await pilot.press(*"number", "enter")
            # Cold-start budget: the first prompt pays bridge-worker warmup +
            # graph lazy-imports, which measured ~4-7s under full-suite load
            # (observed e2e flake: the 5s window expired before the first
            # request reached the fake endpoint). 12s matches the server-side
            # hold budget and keeps the per-test total far inside --timeout.
            assert await _wait_until(pilot, lambda: bool(turns), timeout=12)
            assert "Working" in screen_text(app)
        finally:
            release.set()
        assert await _wait_until(pilot, lambda: "Phase: success" in str(app.query_one("#sb_task_status").render()), timeout=8)
        assert "In: 23 | Out: 7" in _in_and_out(app) and "Out: 7" not in screen_text(app)
        _totals = orch.cost_tracker.token_totals()
        assert _totals["input_tokens"] == 23
        assert _totals["output_tokens"] == 7
        # TG-16: economy-telemetry keys ride along (exact values depend on
        # the fake endpoint's usage reporting).
        assert {"cache_read_tokens", "cache_creation_tokens", "llm_calls", "cache_hit_rate"} <= set(_totals)
        assert f"${orch.cost_tracker.session_cost_usd:.4f}" in screen_text(app)
        assert models[0] in str(app.query_one("#sb_model_info").render())
        assert "openai_compat" in str(app.query_one("#sb_provider").render())
        assert str(workspace) == str(app.query_one("#sb_workdir").render())
        size, source = app._bridge.context_in_use("openai_compat", models[0])  # TUI-23: not the table of models
        assert f"/ {size:,}" in screen_text(app) and source in screen_text(app)
        await pilot.press(*"/queue", "space", *"later", "enter")
        await pilot.press(*"second", "enter")
        assert await _wait_until(pilot, lambda: len(app.query(".task_receipt_card")) == 3, timeout=8)
        # TG-9: turns[i] holds the user-message contents; the last is the
        # trailing <turn_state> reminder, so scan all user messages.
        assert len(turns) == 3 and any("later" in c for c in turns[2])
        assert "Queue:" not in screen_text(app)
        assert "In: 69 | Out: 21" in _in_and_out(app)
        await pilot.press(*"/new", "enter")
        assert "Phase: success" not in str(app.query_one("#sb_task_status").render())
        show_start_view(app, False)  # the sidebar belongs to a conversation
        await pilot.pause()
        assert "In: — | Out: —" in _in_and_out(app)
        assert not app._session_cost
        await pilot.press(*"/queue", "space", *"discard", "enter")
        await pilot.press("ctrl+r")
        assert await _wait_until(pilot, lambda: "number" in screen_text(app), timeout=3)
        await pilot.press("down", "enter")
        assert await _wait_until(pilot, lambda: "forty two" in screen_text(app), timeout=3)
        assert not app._queued_messages and "Queue:" not in screen_text(app)
        assert "Phase: success" not in str(app.query_one("#sb_task_status").render())


@pytest.mark.parametrize(("chat_endpoint", "expected"), [
    (None, "In: — | Out: —"),
    ((0, 0), "In: 0 | Out: 0"),
], indirect=["chat_endpoint"])
async def test_usage_absent_or_zero(workspace, chat_endpoint, expected):  # noqa: F811
    endpoint, _, release, _ = chat_endpoint
    release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    orch = app._bridge._orchestrator
    orch.adapter = OpenAICompatibleAdapter(base_url=endpoint, default_model="local-chat")
    orch._provider_name = "openai_compat"
    async with app.run_test(size=(150, 55)) as pilot:
        await pilot.press(*"number", "enter")
        assert await _wait_until(pilot, lambda: bool(app.query(".task_receipt_card")), timeout=8)
        assert expected in _in_and_out(app)
        assert "Est. cost" not in screen_text(app)

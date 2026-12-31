"""TUI-30: an answer that a check sent back is one line with the reason; only the last answer stays whole."""
from __future__ import annotations

import pytest

from src.core.messaging.event_types import AgentGoesOn, ResponseStreamChunk
from src.core.orchestration.graph.goes_on import WORDS, check_words
from src.core.orchestration.graph.quality_steps import _MOST_REQUESTS
from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import AgentFinalResponse, StreamChunkEvent, TaskReceiptEvent
from tui.tui_src.ui.components.stream_view import StreamView
from tui.tui_src.ui.components.task_receipt import short_receipt
from tui.tui_src.ui.components.try_view import TryView

READ = "```yaml\nname: read_file\narguments:\n  path: calc.py\n```"
EDIT = "```yaml\nname: edit_file_atomic\narguments:\n  path: calc.py\n  old_string: a - b\n  new_string: a * b\n```"


def test_every_step_has_words_and_nothing_else_gets_in():
    assert set(_MOST_REQUESTS) <= set(WORDS)
    assert check_words(["tests", "js_tests"]) == "the tests fail"
    assert check_words(["go vet", "[red]x[/] \x1b"]) == "the check go vet fails, a check fails"


def test_the_end_card_has_no_words_of_the_engine():
    failed = short_receipt({"outcome": "blocked", "checks_failed": ["tests"], "reason": "Run ended with status=failed"})
    assert "tests" in failed and "status=" not in failed and "Reason" not in failed
    bare = short_receipt({"outcome": "blocked", "reason": "unverified_text_only_completion"})
    assert "does not meet the task" in bare and "unverified" not in bare
    assert "disk is full" in short_receipt({"outcome": "blocked", "reason": "The disk is full: disk is full"})


@pytest.mark.asyncio
async def test_two_tries_are_two_lines_and_one_answer(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    answers = [READ, EDIT] + [f"Everything is done, answer {n}." for n in range(1, 9)]

    def streamed(call: int) -> None:
        if call > 2:
            app._bridge._bus.publish_typed(ResponseStreamChunk(chunk=answers[call - 1], is_reasoning=False))

    _bind_scripted_llm(monkeypatch, app, answers, on_call=streamed)
    async with app.run_test(size=(130, 60)) as pilot:
        await pilot.press(*"fix", "space", *"addition", "enter")
        assert await _wait_until(pilot, lambda: len(app.query(".task_receipt_card")) == 1 and not app.agent_running, timeout=40)
        await pilot.pause(0.3)
        text = screen_text(app)
        tries = list(app.query(TryView))
        assert len(tries) >= 2 and text.count("↻ Goes on: ") == len(tries), text
        assert "the tests fail" in text, text
        assert text.count("Everything is done, answer") == 1, text
        assert f"answer {len(tries) + 1}." in text, text
        assert "status=" not in text and "deferred" not in text, text
        assert tries[0].text == "Everything is done, answer 1."
        await pilot.click(tries[0].query_one("CollapsibleTitle"))
        assert await _wait_until(pilot, lambda: "answer 1." in screen_text(app), timeout=3), screen_text(app)


@pytest.mark.asyncio
async def test_text_before_a_tool_stays_and_a_stop_opens_the_last_try(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 45)) as pilot:
        await pilot.press("escape")
        bus = app._bridge._bus
        app.post_message(StreamChunkEvent(chunk="First I look around.", is_partial=True))
        await pilot.pause(0.1)
        app._end_stream_part()
        bus.publish_typed(AgentGoesOn(step="tests", reason=WORDS["tests"]))
        assert await _wait_until(pilot, lambda: "no test covers the change yet" in screen_text(app), timeout=3)
        assert "First I look around." in screen_text(app) and len(app.query(StreamView)) == 1
        app.post_message(StreamChunkEvent(chunk="All is well.", is_partial=True))
        await pilot.pause(0.1)
        bus.publish_typed(AgentGoesOn(step="check", reason=WORDS["check"]))
        assert await _wait_until(pilot, lambda: "nothing was run" in screen_text(app), timeout=3)
        assert "All is well." not in screen_text(app)
        app.post_message(TaskReceiptEvent({"outcome": "cancelled", "run_seq": 5}, run_seq=5))
        assert await _wait_until(pilot, lambda: "All is well." in screen_text(app), timeout=3), screen_text(app)


@pytest.mark.asyncio
async def test_an_answer_after_the_try_leaves_it_closed(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 45)) as pilot:
        await pilot.press("escape")
        app.post_message(StreamChunkEvent(chunk="All is well.", is_partial=True))
        await pilot.pause(0.1)
        app._bridge._bus.publish_typed(AgentGoesOn(step="check", reason=WORDS["check"]))
        app.post_message(AgentFinalResponse(content="It does not work."))
        app.post_message(TaskReceiptEvent({"outcome": "blocked", "run_seq": 5}, run_seq=5))
        assert await _wait_until(pilot, lambda: "Not finished" in screen_text(app), timeout=3)
        await pilot.pause(0.2)
        assert "It does not work." in screen_text(app) and "All is well." not in screen_text(app)

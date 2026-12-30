"""S8 owner review, point 2 (P1): the setup questions ask only before the
first message of a new conversation.

``_maybe_ask_project_setup`` used to hold the user's answer to a question of
the model ("Skip test_a") behind its own questions: the message was kept and
the setup questions went to the bar instead.  The owner's reproduction is
``test_tui_answers_and_choices.py::test_question_written_as_text_gets_options``
(passes on f8ff6b9, fails on adb67cc7); the gates, as tests:

- not after an answer of the model;
- not for a picked option;
- not in a resumed session;
- not after the first message — and the first message of a new folder still
  asks (the feature itself is not broken away).
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import AgentFinalResponse, SessionHydratedEvent
from tui.tui_src.ui.components.question_bar import QuestionPromptBar

ASKED = "I found two causes.\n\n1. Fix the **parser**\n2. Skip `test_a`\n\nWhich one should I do?"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("HOME", "USERPROFILE", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", tmp_path / "home.json")
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    monkeypatch.delenv("CODINGAGENT_ON_FAILURE", raising=False)


async def _wait_for_detection(app: AgentApp, pilot, timeout: float = 20.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if getattr(app, "_project_detection_done", False):
            return
        await pilot.pause(0.05)
    raise AssertionError("the background detection did not finish")


def _fresh(tmp_path: Path) -> Path:
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    return fresh


def _stub_send(app: AgentApp, sent: list[str]) -> None:
    app._bridge.send_prompt = lambda text: sent.append(text) or True  # type: ignore[method-assign]


@pytest.mark.asyncio
async def test_after_an_answer_of_the_model_nothing_is_asked(tmp_path: Path) -> None:
    """The model answered, its written question got options, and the user
    types the answer: it is the next message — the setup questions do not
    hold it."""
    fresh = _fresh(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(100, 32)) as pilot:
        await _wait_for_detection(app, pilot)
        _stub_send(app, sent)
        app.post_message(AgentFinalResponse(content=ASKED))
        await pilot.pause(0.4)
        assert "visible" in app.query_one("#question_bar", QuestionPromptBar).classes
        await pilot.press(*"Skip test_a", "enter")
        await pilot.pause(0.4)
        assert app._pending_setup is None
        assert sent == ["Skip test_a"]


@pytest.mark.asyncio
async def test_a_picked_option_is_the_next_message_and_is_not_held(tmp_path: Path) -> None:
    """A pick from the question bar is the next message of the conversation —
    not a first task that the setup questions hold.  This is the owner's
    reproduction, made deterministic by waiting for the detection."""
    fresh = _fresh(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(100, 32)) as pilot:
        await _wait_for_detection(app, pilot)
        _stub_send(app, sent)
        app.post_message(AgentFinalResponse(content=ASKED))
        await pilot.pause(0.4)
        await pilot.press("2")
        await pilot.pause(0.4)
        assert app._pending_setup is None
        assert sent == ["Skip test_a"]


@pytest.mark.asyncio
async def test_a_resumed_session_asks_nothing(tmp_path: Path) -> None:
    """A session restored with its history is not a new conversation: the
    first message goes without the setup questions."""
    fresh = _fresh(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(100, 32)) as pilot:
        await _wait_for_detection(app, pilot)
        _stub_send(app, sent)
        app.post_message(
            SessionHydratedEvent(
                session_id="old-session",
                messages=[{"role": "user", "content": "earlier work"}],
                working_dir=str(fresh),
            )
        )
        await pilot.pause(0.4)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause(0.4)
        assert app._pending_setup is None
        assert sent == ["build me a todo app"]


@pytest.mark.asyncio
async def test_the_second_message_is_not_asked_again(tmp_path: Path) -> None:
    """The questions ask before the first message only: a message after the
    conversation started is never held by them."""
    fresh = _fresh(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(100, 32)) as pilot:
        await _wait_for_detection(app, pilot)
        _stub_send(app, sent)
        await pilot.press(*"hello", "enter")
        await pilot.pause(0.4)
        assert sent == ["hello"]  # chat in an empty folder asks nothing
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause(0.4)
        assert app._pending_setup is None
        assert sent == ["hello", "build me a todo app"]


@pytest.mark.asyncio
async def test_the_first_message_of_a_new_folder_still_asks(tmp_path: Path) -> None:
    """The gate must not break the feature: the first message of an empty
    folder that creates a project is still held by the setup questions."""
    fresh = _fresh(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(100, 32)) as pilot:
        await _wait_for_detection(app, pilot)
        _stub_send(app, sent)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause(0.4)
        assert app._pending_setup is not None
        assert sent == []
        assert app.query_one("#question_bar", QuestionPromptBar).pending_count == 3

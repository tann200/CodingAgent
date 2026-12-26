"""TUI usability: choices are visible and pickable, answers can be copied."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, List, Tuple

import pytest

from tui.tui_src.ui import clipboard
from tui.tui_src.ui.answer_text import answer_options, code_blocks
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import AgentFinalResponse, AskUserEvent
from tui.tui_src.ui.components.question_bar import QuestionPromptBar
from tui.tui_src.ui.events import SlashCommand

LONG = [
    "Keep the current behaviour and only document it in the README",
    "Fix it in the parser and add a regression test (recommended)",
    "Rewrite the module so that both callers share one implementation, then remove "
    "the old helper and update every place that still imports it directly",
    "Stop here [red]now[/red]",
]


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


def _app(tmp_path: Path) -> Tuple[AgentApp, List[str], List[str]]:
    app = AgentApp(working_dir=tmp_path)
    answers: List[str] = []
    prompts: List[str] = []

    def answer(text: str, request_id: str = "", cancelled: bool = False) -> None:
        answers.append("<cancelled>" if cancelled else text)

    def prompt(text: str) -> bool:
        prompts.append(text)
        return True

    app._bridge.submit_user_answer = answer  # type: ignore[method-assign]
    app._bridge.send_prompt = prompt  # type: ignore[method-assign]
    return app, answers, prompts


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(140, 40), (100, 32), (80, 24)])
async def test_every_option_fits_the_screen(tmp_path: Path, size: Tuple[int, int]) -> None:
    app, _, _ = _app(tmp_path)
    async with app.run_test(size=size) as pilot:
        app.post_message(AskUserEvent(question="Which way?", choices=LONG, request_id="q"))
        await pilot.pause(0.3)
        buttons = list(app.query("#question_bar_choices Button"))
        assert len(buttons) == 4
        for button, label in zip(buttons, LONG, strict=True):
            assert button.region.right <= size[0]
            assert button.region.bottom <= size[1]
            shown = " ".join(
                "".join(s.text for s in button.render_line(y)).strip() for y in range(button.size.height))
            assert "".join(label.split()) in "".join(shown.split()), shown


@pytest.mark.asyncio
@pytest.mark.parametrize(("keys", "expected"), [
    (["2"], LONG[1]),
    (["down", "down", "enter"], LONG[2]),
    (["enter"], LONG[0]),
    (["escape"], "<cancelled>"),
    (["9", "enter"], "9"),
    (["o", "2", "enter"], "o2"),
])
async def test_options_work_from_the_keyboard(
    tmp_path: Path, keys: List[str], expected: str
) -> None:
    app, answers, _ = _app(tmp_path)
    async with app.run_test(size=(100, 32)) as pilot:
        app.post_message(AskUserEvent(question="Which way?", choices=LONG, request_id="q"))
        await pilot.pause(0.3)
        for key in keys:
            await pilot.press(key)
            await pilot.pause(0.1)
        await pilot.pause(0.2)
        assert answers == [expected]


ASKED = "I found two causes.\n\n1. Fix the **parser**\n2. Skip `test_a`\n\nWhich one should I do?"


@pytest.mark.asyncio
async def test_question_written_as_text_gets_options(tmp_path: Path) -> None:
    app, answers, prompts = _app(tmp_path)
    async with app.run_test(size=(100, 32)) as pilot:
        app.post_message(AgentFinalResponse(content=ASKED))
        await pilot.pause(0.4)
        assert "visible" in app.query_one("#question_bar", QuestionPromptBar).classes
        await pilot.press("2")
        await pilot.pause(0.4)
        assert prompts == ["Skip test_a"]
        assert answers == [], "no tool call is waiting for this answer"


@pytest.mark.asyncio
async def test_own_message_ends_the_offer(tmp_path: Path) -> None:
    app, _, prompts = _app(tmp_path)
    async with app.run_test(size=(100, 32)) as pilot:
        app.post_message(AgentFinalResponse(content=ASKED))
        await pilot.pause(0.4)
        app.query_one("#user_input").focus()
        await pilot.press("h", "i", "enter")
        await pilot.pause(0.4)
        assert prompts == ["hi"]
        assert "visible" not in app.query_one("#question_bar", QuestionPromptBar).classes


@pytest.mark.parametrize("text", [
    "Done:\n\n1. Fixed the parser\n2. Added a test",
    "Why did it fail?\n\nThe import was missing.\n\nSteps:\n\n1. Run it\n2. Check it",
    "1. One option only\n\nOk?",
    "```\n1. a\n2. b\n```\nIs this right?",
    "1. a\n2. b\n\nx\n\ny\n\nz\n\nIs the last line far away?",
])
def test_ordinary_lists_offer_nothing(text: str) -> None:
    assert answer_options(text) == []


def test_options_with_details_and_bold_numbers() -> None:
    text = "Which one?\n\n**1.** First\n   more about it\n**2.** Second\n"
    assert answer_options(text) == ["First", "Second"]


ANSWER = "Run:\n\n```bash\npython a.py\n```\n\nthen\n\n```python\nx = 1\n\ny = 2\n```\n"


def test_code_blocks() -> None:
    assert code_blocks(ANSWER) == ["python a.py", "x = 1\n\ny = 2"]


@pytest.mark.asyncio
async def test_copy_commands(tmp_path: Path) -> None:
    app, _, _ = _app(tmp_path)
    async with app.run_test(size=(100, 32)) as pilot:
        await pilot.press("alt+c")
        assert app.clipboard == ""
        app.post_message(AgentFinalResponse(content=ANSWER))
        await pilot.pause(0.4)
        app.post_message(AgentFinalResponse(content="No code here."))
        await pilot.pause(0.4)
        for args, expected in (
            ("", "No code here."), ("code", "x = 1\n\ny = 2"), ("code 1", "python a.py"),
        ):
            app.post_message(SlashCommand(command="copy", args=args))
            await pilot.pause(0.2)
            assert app.clipboard == expected
        await pilot.press("alt+c")
        await pilot.pause(0.1)
        assert app.clipboard == "No code here."
        await app.run_action("copy_code(1, 1)")
        assert app.clipboard == "python a.py"


@pytest.mark.asyncio
async def test_typing_mistake_does_not_start_a_run(tmp_path: Path) -> None:
    app, _, prompts = _app(tmp_path)
    notes: List[str] = []
    async with app.run_test(size=(100, 32)) as pilot:
        app.notify = lambda message, **_: notes.append(message)  # type: ignore[method-assign]
        app.post_message(SlashCommand(command="modle", args=""))
        await pilot.pause(0.2)
        assert prompts == []
        assert any("/model" in note for note in notes)
        app.post_message(SlashCommand(command="home/me/file.py", args="explain"))
        await pilot.pause(0.2)
        assert prompts == ["/home/me/file.py explain"]


@pytest.mark.asyncio
async def test_footer_fits_a_small_terminal(tmp_path: Path) -> None:
    app, _, _ = _app(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.2)
        assert app.query_one("#status_right").region.right <= 80


# -- system clipboard --------------------------------------------------------


@pytest.mark.parametrize(("platform", "program", "encoding"), [
    ("win32", "clip.exe", "utf-16"), ("darwin", "/usr/bin/pbcopy", "utf-8"),
])
def test_text_reaches_the_clipboard_program(
    monkeypatch: pytest.MonkeyPatch, platform: str, program: str, encoding: str
) -> None:
    calls: List[Tuple[List[str], bytes]] = []

    def run(argv: List[str], *, input: bytes, **_: Any) -> "subprocess.CompletedProcess[bytes]":
        calls.append((argv, input))
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(clipboard.sys, "platform", platform)
    monkeypatch.setattr(clipboard.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(clipboard.subprocess, "run", run)
    assert clipboard.copy_with_system_tool("žluťoučký ✓ $(whoami)") is True
    argv, data = calls[0]
    assert argv[0].endswith(program) and len(argv) == 1
    assert data.decode(encoding) == "žluťoučký ✓ $(whoami)"


def test_missing_clipboard_program_is_no_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clipboard, "_command", lambda: (["/nonexistent/clip"], "utf-8"))
    assert clipboard.copy_with_system_tool("x") is False

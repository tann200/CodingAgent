"""Copy answers and code, and answer written questions with one key."""

from __future__ import annotations

from typing import List

from textual import work
from textual.widgets import Static

from ._app_protocol import AgentAppProtocol
from .answer_text import answer_options, code_blocks
from .components.question_bar import PendingQuestion, QuestionPromptBar

#: Marks a question that the model wrote as text.  Nobody waits for the reply:
#: it is sent as the next message instead.
REPLY_PREFIX = "reply:"
_MAX_ANSWERS = 100


class AppAnswerActionsMixin(AgentAppProtocol):
    """Expects the host class to provide the chat log, the bridge and the input."""

    def _answers(self) -> List[str]:
        answers = getattr(self, "_answer_texts", None)
        if not isinstance(answers, list):
            answers = []
            self._answer_texts = answers
        return answers

    @work(thread=True, group="clipboard", exclusive=True)
    def _copy_with_system_tool(self, text: str) -> None:
        from .clipboard import copy_with_system_tool

        if text:
            copy_with_system_tool(text)

    async def _add_answer_actions(self, content: str) -> None:
        """Called when an answer is complete: copy links and reply options."""
        if not content.strip():
            return
        answers = self._answers()
        answers.append(content)
        del answers[:-_MAX_ANSWERS]
        self._answer_count = number = int(getattr(self, "_answer_count", 0)) + 1
        links = [f"[@click=app.copy_answer({number})]Copy answer[/]"]
        blocks = code_blocks(content)
        links += [
            f"[@click=app.copy_code({number}, {index})]Copy code{f' {index}' if len(blocks) > 1 else ''}[/]"
            for index in range(1, min(len(blocks), 5) + 1)
        ]
        actions = "  ".join(links) + "  [dim]Alt+C[/]"
        line = Static(actions, classes="answer_actions end_line", markup=True)
        self._end_line = (line, actions)  # the end of the task adds mode, model and seconds
        await self._mount_chat_widget(line)
        self._offer_reply_options(content, number)

    def _answer(self, number: int) -> str:
        """Answer *number* (counted from 1 for the whole session), or ""."""
        answers = self._answers()
        index = number - (int(getattr(self, "_answer_count", 0)) - len(answers)) - 1
        return answers[index] if 0 <= index < len(answers) else ""

    def _copy(self, text: str, what: str) -> None:
        if not text:
            self.notify(f"No {what} to copy", severity="warning")
            return
        self.copy_to_clipboard(text)  # type: ignore[attr-defined]
        self.notify(f"Copied {what} ({len(text):,} characters)")

    def action_copy_answer(self, number: int = 0) -> None:
        self._copy(self._answer(number or int(getattr(self, "_answer_count", 0))), "answer")

    def action_copy_code(self, number: int, index: int) -> None:
        blocks = code_blocks(self._answer(number))
        self._copy(blocks[index - 1] if 0 < index <= len(blocks) else "", "code")

    async def _slash_copy(self, args: str) -> None:
        """/copy [code [N] | all]"""
        words = args.lower().split()
        if not words:
            self.action_copy_answer()
        elif words[0] == "all":
            await self._slash_share()
        elif words[0] == "code" and (len(words) == 1 or words[1].isdigit()):
            # The latest answer that has code, not only the very last one.
            blocks = next((b for text in reversed(self._answers()) if (b := code_blocks(text))), [])
            index = int(words[1]) if len(words) > 1 else len(blocks)
            self._copy(blocks[index - 1] if 0 < index <= len(blocks) else "", "code")
        else:
            self.notify("Usage: /copy, /copy code [number] or /copy all", severity="warning")

    # -- questions written as text ------------------------------------------

    def _offer_reply_options(self, content: str, number: int) -> None:
        options = answer_options(content)
        self._drop_reply_options()
        if not options:
            return
        bar = self.query_one("#question_bar", QuestionPromptBar)
        bar.enqueue(PendingQuestion(
            request_id=f"{REPLY_PREFIX}{number}", question="Pick a reply", choices=options))
        if not str(getattr(self.query_one("#user_input"), "text", "")).strip():
            bar.query_one("#question_bar_input").focus()

    def _drop_reply_options(self) -> None:
        """The user wrote a message, or a new answer came: the offer is over."""
        self.query_one("#question_bar", QuestionPromptBar).discard(REPLY_PREFIX)

    async def _send_reply_option(self, answer: str) -> None:
        from .components.chat_input import ChatTextArea

        area = self.query_one("#user_input", ChatTextArea)
        # S8 review point 2: a picked option is the next message — the
        # conversation has begun; the setup questions never hold it.
        self._conversation_started = True
        self.post_message(ChatTextArea.Submitted(answer, area))


__all__ = ["AppAnswerActionsMixin", "REPLY_PREFIX"]

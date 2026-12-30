"""QuestionPromptBar — docked, keyboard-first prompt bar for ``ask_user`` tool calls.

Modeled on OpenCode's ``question`` / Claude Code's ``AskUserQuestion`` UX:
- Docked above ``#user_input`` so pending questions are never scrolled off-screen.
- Supports both multiple-choice questions (numbered buttons + ``Up``/``Down``/``1-9``
  selection + custom free-text fallback) and open-ended text questions.
- ``Esc`` cancels cleanly (``cancelled=True``) so ``ask_user`` never hangs waiting.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import List, Literal, Optional

from rich.markup import escape
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.events import Key
from textual.message import Message
from textual.widgets import Button, Input, Static

from ..terminal_sanitize import strip_terminal_controls


@dataclass
class PendingQuestion:
    """A queued ``ask_user`` request waiting for operator input."""

    request_id: str
    question: str
    choices: List[str] = field(default_factory=list)


class _AnswerInput(Input):
    """An empty field gives 1-9 to the options instead of typing the number."""

    async def _on_key(self, event: Key) -> None:
        bar = next((node for node in self.ancestors if isinstance(node, QuestionPromptBar)), None)
        if not self.value and bar is not None and bar.pick(event.character):
            event.stop()
            event.prevent_default()
            return
        await super()._on_key(event)


class QuestionPromptBar(Vertical):
    """Docked question prompt bar shown above ``#user_input`` when ``ask_user`` runs."""

    can_focus = True

    DEFAULT_CSS = """
    QuestionPromptBar {
        display: none;
        height: auto;
        background: $panel;
        border: round $primary;
        padding: 0 1;
        margin: 0 0 1 0;
    }
    QuestionPromptBar.visible {
        display: block;
    }
    #question_bar_title {
        height: auto;
        color: $text;
        margin-bottom: 0;
    }
    #question_bar_choices {
        height: auto;
        max-height: 12;
        margin-top: 0;
    }
    #question_bar_choices Button {
        border: none;
        height: auto;
        min-height: 1;
        width: 100%;
        padding: 0 1;
        margin: 0;
        content-align: left middle;
        text-align: left;
        text-wrap: wrap;
    }
    #question_bar_input_row {
        height: auto;
        margin-top: 0;
        align: left middle;
    }
    #question_bar_input {
        width: 1fr;
        height: 3;
    }
    #question_bar_input_row Button {
        border: none;
        height: 3;
        padding: 0 2;
        margin: 0 0 0 1;
        min-width: 9;
    }
    #question_bar_hint {
        height: 1;
        color: $text-muted;
    }
    """

    class Answered(Message):
        """Posted when the user answers or cancels the active question.  The
        question text and its choices travel with it, so the app can put a
        question back (S8: a command typed on the bar is not an answer)."""

        def __init__(
            self,
            request_id: str,
            answer: str,
            cancelled: bool = False,
            question: str = "",
            choices: Optional[List[str]] = None,
        ) -> None:
            self.request_id = request_id
            self.answer = answer
            self.cancelled = cancelled
            self.question = question
            self.choices = list(choices or [])
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._queue: deque[PendingQuestion] = deque()
        self._selected_index: int = 0
        self._render_seq: int = 0

    def compose(self) -> ComposeResult:
        yield Static("", id="question_bar_title", markup=True)
        yield VerticalScroll(id="question_bar_choices", can_focus=False)
        with Horizontal(id="question_bar_input_row"):
            yield _AnswerInput(
                placeholder="Type an answer (or custom response) and press Enter…",
                id="question_bar_input",
            )
            yield Button("Send", id="question_bar_submit", variant="primary")
            yield Button("Cancel", id="question_bar_cancel", variant="error")
        yield Static("", id="question_bar_hint", markup=True)

    @property
    def active_item(self) -> Optional[PendingQuestion]:
        return self._queue[0] if self._queue else None

    @property
    def pending_count(self) -> int:
        return len(self._queue)

    def enqueue(self, item: PendingQuestion) -> None:
        """Add *item* to the pending question queue and display the bar."""
        for existing in self._queue:
            if item.request_id and existing.request_id == item.request_id:
                self._refresh_view()
                return
        self._queue.append(item)
        if len(self._queue) == 1:
            self._selected_index = 0
        self._refresh_view()

    def submit_answer(self, answer: str, *, cancelled: bool = False) -> bool:
        """Resolve the active question and emit :class:`Answered`."""
        item = self.active_item
        if item is None:
            return False
        self._queue.popleft()
        self._selected_index = 0
        self._refresh_view()
        self.post_message(
            self.Answered(
                request_id=item.request_id,
                answer=answer,
                cancelled=cancelled,
                question=item.question,
                choices=item.choices,
            )
        )
        return True

    def push_front(self, item: PendingQuestion) -> None:
        """Put an answered question back in front (S8 item 2): a command
        typed on the bar runs as a command, and the question stands."""
        self._queue.appendleft(item)
        self._selected_index = 0
        self._refresh_view()

    def discard(self, prefix: str) -> None:
        """Remove questions whose id starts with *prefix*; nobody is told."""
        kept = [item for item in self._queue if not item.request_id.startswith(prefix)]
        if len(kept) != len(self._queue):
            self._queue = deque(kept)
            self._selected_index = 0
            self._refresh_view()

    def pick(self, character: Optional[str]) -> bool:
        """Answer with option 1-9.  False when *character* is not an option."""
        item = self.active_item
        if item is None or not character or character not in "123456789":
            return False
        index = int(character) - 1
        return index < len(item.choices) and self.submit_answer(item.choices[index])

    def cancel_all(self) -> None:
        """Cancel every queued question (e.g. on TUI shutdown)."""
        while self._queue:
            self.submit_answer("", cancelled=True)

    def _refresh_view(self) -> None:
        item = self.active_item
        if item is None:
            self.remove_class("visible")
            try:
                self.query_one("#question_bar_input", Input).value = ""
            except Exception:
                pass
            return

        self.add_class("visible")
        total = len(self._queue)
        queue_tag = f" [dim](1 of {total})[/]" if total > 1 else ""
        # Strip appended "Options:\n..." suffix when choices are rendered as buttons
        display_q = item.question.split("\n\nOptions:\n", 1)[0].strip() if item.choices else item.question.strip()

        try:
            self.query_one("#question_bar_title", Static).update(
                f"[bold $accent]? Question{queue_tag}:[/] {escape(display_q)}"
            )
            choices_box = self.query_one("#question_bar_choices", VerticalScroll)
            existing_ids = {w.id for w in choices_box.children if w.id}
            choices_box.remove_children()
            self._render_seq += 1
            if item.choices:
                choices_box.display = True
                for idx, label in enumerate(item.choices):
                    variant: Literal["success", "default"] = (
                        "success" if idx == self._selected_index else "default"
                    )
                    base_id = f"question_choice_{idx}"
                    btn_id = f"{base_id}_r{self._render_seq}" if base_id in existing_ids else base_id
                    button = Button(
                        # Content: the model's text must not be read as markup.
                        Content(f"{idx + 1}. {strip_terminal_controls(label)}"),
                        id=btn_id,
                        variant=variant,
                    )
                    button.can_focus = False  # keys stay in the text field
                    choices_box.mount(button)
                    if idx == self._selected_index:
                        self.call_after_refresh(button.scroll_visible, animate=False)
                hint = "[dim]1–9 or click to pick · ↑/↓ then Enter · or type your own · Esc cancel[/]"
                self.query_one("#question_bar_input", Input).placeholder = (
                    "Or type a custom answer and press Enter…"
                )
            else:
                choices_box.display = False
                hint = "[dim]Type answer and press Enter · Esc cancel[/]"
                self.query_one("#question_bar_input", Input).placeholder = (
                    "Type your answer and press Enter…"
                )
            self.query_one("#question_bar_input", Input).value = ""
            self.query_one("#question_bar_hint", Static).update(hint)
        except Exception:
            pass

    @on(Button.Pressed)
    def _on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "question_bar_cancel":
            event.stop()
            self.submit_answer("", cancelled=True)
            return
        if bid == "question_bar_submit":
            event.stop()
            self._submit_from_input_or_selection()
            return
        if bid.startswith("question_choice_"):
            event.stop()
            item = self.active_item
            if item is None:
                return
            try:
                idx = int(bid.removeprefix("question_choice_").split("_", 1)[0])
                if 0 <= idx < len(item.choices):
                    self.submit_answer(item.choices[idx])
            except ValueError:
                pass

    @on(Input.Submitted, "#question_bar_input")
    def _on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._submit_from_input_or_selection()

    def _submit_from_input_or_selection(self) -> None:
        item = self.active_item
        if item is None:
            return
        try:
            typed = self.query_one("#question_bar_input", Input).value.strip()
        except Exception:
            typed = ""
        if typed:
            self.submit_answer(typed)
        elif item.choices and 0 <= self._selected_index < len(item.choices):
            self.submit_answer(item.choices[self._selected_index])

    def on_key(self, event: Key) -> None:
        item = self.active_item
        if item is None:
            return
        if event.key == "escape":
            event.stop()
            self.submit_answer("", cancelled=True)
            return
        if not item.choices:
            return
        if self.pick(event.character):
            event.stop()
            return
        if event.key in ("left", "up"):
            event.stop()
            self._selected_index = (self._selected_index - 1) % len(item.choices)
            self._refresh_view()
        elif event.key in ("right", "down"):
            event.stop()
            self._selected_index = (self._selected_index + 1) % len(item.choices)
            self._refresh_view()

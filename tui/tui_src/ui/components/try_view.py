"""One line for an answer that a check sent back (TUI-30). The text stays readable, one click away."""

from __future__ import annotations

from typing import Any, Iterable

from rich.markup import escape
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Collapsible, Markdown, Static


class TryView(Vertical):
    DEFAULT_CSS = """
    TryView { height: auto; margin: 0; padding: 0 1; }
    TryView Collapsible { background: transparent; border: none; padding: 0; }
    TryView CollapsibleTitle, TryView .try_line { color: $warning; }
    TryView Markdown { color: $text-muted; background: transparent; padding: 0 1; }
    """

    def __init__(self, text: str, reason: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.text = text.strip()
        self.words = f"↻ Goes on: {escape(reason or 'a step is missing')}"

    def compose(self) -> ComposeResult:
        if not self.text:
            yield Static(self.words, classes="try_line")
            return
        yield Collapsible(Markdown(self.text), title=self.words, collapsed=True)

    def open(self) -> None:
        for part in self.query(Collapsible):
            part.collapsed = False


def open_the_last_try(children: Iterable[Any]) -> None:
    """The run ended and no answer came after the last try: that text is the last thing the model said."""
    for widget in reversed(list(children)):
        if getattr(widget, "_detached", False):
            continue
        if isinstance(widget, TryView):
            widget.open()
            return
        if widget.has_class("stream_msg") or getattr(widget, "kind", "") == "answer":
            return

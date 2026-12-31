"""Long pasted texts in the message box: a short mark stands for them (TUI-35)."""

from __future__ import annotations

import re

LINES, LETTERS = 6, 1_000


class PastedTexts:
    """The texts behind the marks. A mark that was changed by hand is plain text."""

    def __init__(self) -> None:
        self._texts: dict[str, str] = {}
        self._number = 0

    def mark_for(self, text: str) -> str:
        """The mark that goes into the box, or ``""`` when *text* is short enough to stand there itself."""
        lines = text.count("\n") + (not text.endswith("\n"))
        if lines < LINES and len(text) < LETTERS:
            return ""
        self._number += 1
        size = f"{lines} lines" if lines > 1 else f"{len(text):,} characters"
        mark = f"[Pasted {size} #{self._number}]"
        self._texts[mark] = text
        return mark

    def whole(self, text: str) -> str:
        """*text* with what was pasted; in one pass, so a text that contains a mark stays as it is."""
        if not self._texts:
            return text
        return re.sub("|".join(map(re.escape, self._texts)), lambda found: self._texts[found.group()], text)

    def ends_with_mark(self, text: str) -> int:
        """The length of the mark at the end of *text*, or 0."""
        return next((len(mark) for mark in self._texts if text.endswith(mark)), 0)

    def starts_with_mark(self, text: str) -> int:
        return next((len(mark) for mark in self._texts if text.startswith(mark)), 0)

    def forget(self) -> None:
        self._texts, self._number = {}, 0

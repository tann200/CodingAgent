"""
SideBySideDiff — two-column diff viewer with Accept / Reject buttons.
InlineDiff     — single-column unified diff viewer with +/- markers.

Parses a unified diff string and renders it in a Horizontal layout:
  left panel  = old content  (removed lines highlighted red)
  right panel = new content  (added lines highlighted green)

Context lines appear on both sides.  Removed/added blocks are paired so rows
stay aligned within each hunk.  Emits SideBySideDiff.Accepted or .Rejected
then removes itself.
"""

from __future__ import annotations

import re

import rich.markup as _markup
from textual.widget import Widget
from textual.widgets import Static, Button
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual import on


def _body_lines(diff: str) -> list[str]:
    """The lines without file headers.

    A removed SQL comment looks like a header, ``--- note``.  Headers stand before the
    first hunk, or later as a pair that a new hunk follows.
    """
    lines = diff.splitlines()
    body: list[str] = []
    in_hunk = False
    i = 0
    while i < len(lines):
        pair = lines[i].startswith("--- ") and lines[i + 1 : i + 2] and lines[i + 1].startswith("+++ ")
        if pair and (not in_hunk or "".join(lines[i + 2 : i + 3]).startswith("@@")):
            i += 2
            in_hunk = False
            continue
        if not in_hunk and lines[i].startswith(("---", "+++")):
            i += 1
            continue
        in_hunk = in_hunk or lines[i].startswith("@@")
        body.append(lines[i])
        i += 1
    return body


_Row = tuple[str, int, int, str]  # sign, number in the old file, number in the new one, text


def _rows(diff: str) -> list[_Row]:
    """Each line with its number; a gap between two places is one row with the sign ``@``."""
    rows: list[_Row] = []
    old = new = 1
    for line in _body_lines(diff):
        if line.startswith("@@"):
            if found := re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line):
                old, new = int(found[1]) or 1, int(found[2]) or 1
            if rows:
                rows.append(("@", 0, 0, ""))
        elif line.startswith("\\"):
            continue  # "No newline at end of file"
        elif line.startswith("-"):
            rows.append(("-", old, 0, line[1:]))
            old += 1
        elif line.startswith("+"):
            rows.append(("+", 0, new, line[1:]))
            new += 1
        else:
            rows.append((" ", old, new, line[1:] if line.startswith(" ") else line))
            old, new = old + 1, new + 1
    return rows


def _width(rows: list[_Row]) -> int:
    return max([3, *(len(str(max(row[1], row[2]))) for row in rows)])


def _parse_sidebyside(diff: str) -> tuple[list[str], list[str]]:
    """Two columns of equal length: a removed line stands beside the added one, a shorter side is filled up."""
    rows = _rows(diff)
    wide = _width(rows)
    left: list[str] = []
    right: list[str] = []
    empty = "[dim]  [/]"
    i = 0
    while i < len(rows):
        sign, old, new, text = rows[i]
        if sign in ("-", "+"):
            block = []
            while i < len(rows) and rows[i][0] in ("-", "+"):
                block.append(rows[i])
                i += 1
            removed = [f"[dim]{row[1]:>{wide}}[/] [on #3d0000]{_markup.escape(row[3])} [/]" for row in block if row[0] == "-"]
            added = [f"[dim]{row[2]:>{wide}}[/] [on #003d00]{_markup.escape(row[3])} [/]" for row in block if row[0] == "+"]
            most = max(len(removed), len(added))
            left += removed + [empty] * (most - len(removed))
            right += added + [empty] * (most - len(added))
            continue
        left.append("[dim]⋯[/]" if sign == "@" else f"[dim]{old:>{wide}}[/] {_markup.escape(text)}")
        right.append("[dim]⋯[/]" if sign == "@" else f"[dim]{new:>{wide}}[/] {_markup.escape(text)}")
        i += 1
    return left, right


class SideBySideDiff(Widget):
    """
    Side-by-side diff viewer with per-file Accept / Reject buttons.

    Posts SideBySideDiff.Accepted or SideBySideDiff.Rejected to the app,
    then removes itself from the DOM.
    """

    class Accepted(Message):
        """User accepted the diff — write should proceed."""

        def __init__(self, path: str, preview_id: str = "") -> None:
            self.path = path
            self.preview_id = preview_id
            super().__init__()

    class Rejected(Message):
        """User rejected the diff — write should be skipped."""

        def __init__(self, path: str, preview_id: str = "") -> None:
            self.path = path
            self.preview_id = preview_id
            super().__init__()

    def __init__(
        self,
        path: str,
        diff: str,
        is_new_file: bool = False,
        requires_confirmation: bool = False,
        preview_id: str = "",
        truncated: bool = False,
        redacted: bool = False,
    ) -> None:
        super().__init__()
        self._path = path
        self._diff = diff
        self._is_new_file = is_new_file
        self._requires_confirmation = requires_confirmation
        self._preview_id = preview_id
        self._truncated = truncated
        self._redacted = redacted

    def compose(self):
        action = "NEW FILE" if self._is_new_file else "DIFF"
        header = Static(f"[bold]{action}:[/] {_markup.escape(self._path)}", classes="sbs_header", markup=True)
        header.display = self._requires_confirmation  # else the row of the call names the file
        yield header

        left_lines, right_lines = _parse_sidebyside(self._diff)

        # Required reviews show all lines supplied by the bounded backend preview.
        cap = 50
        if not self._requires_confirmation and len(left_lines) > cap:
            left_lines = left_lines[:cap] + [
                f"[dim]… {len(left_lines) - cap} more lines[/]"
            ]
            right_lines = right_lines[:cap] + [""]

        with Horizontal(classes="sbs_panels"):
            with Vertical(classes="sbs_col sbs_col_old"):
                if self._requires_confirmation:
                    yield Static("OLD", classes="sbs_col_label")
                yield Static(
                    "\n".join(left_lines) if left_lines else "[dim](empty)[/]",
                    classes="sbs_content",
                    markup=True,
                )
            with Vertical(classes="sbs_col"):
                if self._requires_confirmation:
                    yield Static("NEW", classes="sbs_col_label")
                yield Static(
                    "\n".join(right_lines) if right_lines else "[dim](empty)[/]",
                    classes="sbs_content",
                    markup=True,
                )

        notes = []
        if self._truncated:
            notes.append("preview truncated; full content not shown")
        if self._redacted:
            notes.append("sensitive values redacted in preview")
        if notes:
            yield Static("[dim]" + _markup.escape("Note: " + "; ".join(notes)) + "[/]", classes="sbs_prompt", markup=True)

        if self._requires_confirmation:
            with Horizontal(classes="sbs_actions"):
                yield Static("Apply changes?  ", classes="sbs_prompt")
                yield Button("Accept", variant="success", id="btn_sbs_accept")
                yield Button("Reject", variant="error", id="btn_sbs_reject")

    @on(Button.Pressed, "#btn_sbs_accept")
    def _on_accept(self, event: Button.Pressed) -> None:
        event.stop()
        self.post_message(self.Accepted(self._path, self._preview_id))
        self.remove()

    @on(Button.Pressed, "#btn_sbs_reject")
    def _on_reject(self, event: Button.Pressed) -> None:
        event.stop()
        self.post_message(self.Rejected(self._path, self._preview_id))
        self.remove()


def _render_inline(diff: str) -> list[str]:
    """One column: the number, the sign and the line."""
    rows = _rows(diff)
    wide = _width(rows)
    lines: list[str] = []
    for sign, old, new, text in rows:
        said = _markup.escape(text)
        if sign == "@":
            lines.append("[dim]⋯[/]")
        elif sign == "-":
            lines.append(f"[dim]{old:>{wide}}[/] [on #3d0000]- {said}[/]")
        elif sign == "+":
            lines.append(f"[dim]{new:>{wide}}[/] [on #003d00]+ {said}[/]")
        else:
            lines.append(f"[dim]{new:>{wide}}[/]   {said}")
    return lines


class InlineDiff(Widget):
    """
    Single-column inline diff viewer with Accept / Reject buttons.

    Posts the same SideBySideDiff.Accepted / .Rejected messages so the
    handler in app.py works for both styles without change.
    """

    # Re-use SideBySideDiff message types so handlers are shared.
    Accepted = SideBySideDiff.Accepted
    Rejected = SideBySideDiff.Rejected

    def __init__(
        self,
        path: str,
        diff: str,
        is_new_file: bool = False,
        requires_confirmation: bool = False,
        preview_id: str = "",
        truncated: bool = False,
        redacted: bool = False,
    ) -> None:
        super().__init__()
        self._path = path
        self._diff = diff
        self._is_new_file = is_new_file
        self._requires_confirmation = requires_confirmation
        self._preview_id = preview_id
        self._truncated = truncated
        self._redacted = redacted

    def compose(self):
        action = "NEW FILE" if self._is_new_file else "DIFF"
        header = Static(f"[bold]{action}:[/] {_markup.escape(self._path)}", classes="sbs_header", markup=True)
        header.display = self._requires_confirmation  # else the row of the call names the file
        yield header

        inline_lines = _render_inline(self._diff)
        cap = 100
        if not self._requires_confirmation and len(inline_lines) > cap:
            inline_lines = inline_lines[:cap] + [
                f"[dim]… {len(inline_lines) - cap} more lines[/]"
            ]

        yield Static(
            "\n".join(inline_lines) if inline_lines else "[dim](empty)[/]",
            classes="sbs_content",
            markup=True,
        )

        notes = []
        if self._truncated:
            notes.append("preview truncated; full content not shown")
        if self._redacted:
            notes.append("sensitive values redacted in preview")
        if notes:
            yield Static("[dim]" + _markup.escape("Note: " + "; ".join(notes)) + "[/]", classes="sbs_prompt", markup=True)

        if self._requires_confirmation:
            with Horizontal(classes="sbs_actions"):
                yield Static("Apply changes?  ", classes="sbs_prompt")
                yield Button("Accept", variant="success", id="btn_inline_accept")
                yield Button("Reject", variant="error", id="btn_inline_reject")


    @on(Button.Pressed, "#btn_inline_accept")
    def _on_accept(self, event: Button.Pressed) -> None:
        event.stop()
        self.post_message(self.Accepted(self._path, self._preview_id))
        self.remove()

    @on(Button.Pressed, "#btn_inline_reject")
    def _on_reject(self, event: Button.Pressed) -> None:
        event.stop()
        self.post_message(self.Rejected(self._path, self._preview_id))
        self.remove()

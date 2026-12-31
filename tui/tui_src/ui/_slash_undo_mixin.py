"""``/undo`` and ``/redo``: the last prompt with its files, and what the window shows of it (TUI-34)."""

from __future__ import annotations

import asyncio
from typing import Any

from textual.widgets import Label, Static

from ._app_protocol import AgentAppProtocol
from .calm_view import refresh
from .components.chat_input import ChatTextArea
from .logging import get_logger

logger = get_logger("app_undo")


def _names(names: list[str], most: int = 8) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def undo_words(result: Any, again: bool = False) -> str:
    """What happened to the files, by name."""
    if result.done:
        lines = [f"{'↷ Done again' if again else '↩ Taken back, the files are as before'}: {_names(result.done)}"]
    elif result.lost:
        lines = ["↩ The message is taken back. The files stay: there is no copy from before."]
    elif again:
        lines = ["↷ The message is back."]
    else:
        lines = ["↩ The message is taken back. It changed no file that can be returned." if result.outside or result.left
                 else "↩ The message is taken back. It changed no file."]
    if not again and not (result.lost and not result.run_seq):
        lines[0] += "  ·  /redo brings it again"
    for title, names in (
        ("Not touched, because somebody changed it since then", result.left),
        ("Could not be written", result.failed),
        ("Changed by a command, stays as it is now", result.outside),
    ):
        if names:
            lines.append(f"  {title}: {_names(names)}")
    return "\n".join(lines)


class _SlashUndoMixin(AgentAppProtocol):
    # ── Which row of the chat belongs to which run ────────────────────────

    def _mark_the_turn(self: AgentAppProtocol) -> None:
        """A run starts: its prompt is the last row of the user, or the first of those that waited."""
        for widget in self.query(".undone, .undo_line"):
            widget.remove()
        self._hidden_turns = {}
        row, self._next_turn_row = getattr(self, "_next_turn_row", None), None
        if row is None or not row.is_mounted:
            rows = list(self.query("#chat_log > .user_msg"))
            row = rows[-1] if rows else None
        if row is not None:
            row.run_seq = int(getattr(self._bridge, "_run_seq", 0) or 0)
            row.files_then = (list(self._modified_files), dict(self._line_counts))

    def _hide_the_turn(self: AgentAppProtocol, run_seq: int, left: list[str]) -> str:
        """Hide everything from the prompt on; returns what the user had typed."""
        children = list(self.query_one("#chat_log").children)
        start = next((n for n, widget in enumerate(children) if run_seq and getattr(widget, "run_seq", None) == run_seq), None)
        if start is None:
            return ""
        row, hidden = children[start], []
        typed = [self._typed_in(widget) for widget in children[start:] if widget.has_class("user_msg") and not widget.has_class("undone")]
        for widget in children[start:]:
            if not widget.has_class("undone"):
                hidden.append((widget, bool(widget.display)))
                widget.add_class("undone")
                widget.display = False
        self._hidden_turns[run_seq] = (hidden, (list(self._modified_files), dict(self._line_counts)))
        files, counts = row.files_then  # type: ignore[attr-defined]
        still = [name for name in self._modified_files if name not in files and any(name.replace("\\", "/").endswith(path) for path in left)]
        self._modified_files[:] = files + still
        self._line_counts = {**counts, **{path: self._line_counts[path] for path in left if path in self._line_counts}}
        self._show_modified_files()
        return "\n\n".join(words for words in typed if words)

    def _show_the_turn(self: AgentAppProtocol, run_seq: int) -> None:
        hidden, (files, counts) = self._hidden_turns.pop(run_seq, ((), (None, None)))
        for widget, shown in hidden:
            widget.remove_class("undone")
            widget.display = shown
        if files is not None:
            self._modified_files[:], self._line_counts = files, counts
            self._show_modified_files()

    @staticmethod
    def _typed_in(widget: Any) -> str:
        typed = getattr(widget, "typed_text", None)
        if typed is not None:
            return str(typed)
        return str(widget.render()) if isinstance(widget, (Label, Static)) else ""

    # ── Commands ──────────────────────────────────────────────────────────

    async def _slash_undo(self: AgentAppProtocol) -> None:
        result = await self._undo_or_redo(self._bridge.undo_turn)
        if result is None:
            return
        words = self._hide_the_turn(result.run_seq, result.left + result.failed) or result.prompt
        box = self.query_one("#user_input", ChatTextArea)
        box.load_text(f"{words}\n\n{box.text}" if box.text.strip() else words)
        box.move_cursor(box.document.end)
        self._put_back_in_box = words
        await self._say_undo(undo_words(result))

    async def _slash_redo(self: AgentAppProtocol) -> None:
        result = await self._undo_or_redo(self._bridge.redo_turn)
        if result is None:
            return
        self._show_the_turn(result.run_seq)
        box = self.query_one("#user_input", ChatTextArea)
        if box.text == getattr(self, "_put_back_in_box", None):
            box.load_text("")
        self._put_back_in_box = None
        await self._say_undo(undo_words(result, again=True))

    async def _undo_or_redo(self: AgentAppProtocol, call: Any) -> Any:
        if self.agent_running:
            self.notify("The agent works. Esc twice stops it.", severity="warning")
            return None
        try:
            result = await asyncio.to_thread(call)
        except Exception as exc:
            logger.error("undo: %s", type(exc).__name__)
            self.notify("That did not work. The files are named in /diff.", severity="error")
            return None
        if not result.ok:
            self.notify(result.problem, severity="warning")
            return None
        self._save_session_snapshot()
        return result

    async def _say_undo(self: AgentAppProtocol, words: str) -> None:
        for line in self.query(".undo_line"):
            line.remove()
        await self._mount_chat_widget(Static(words, classes="system_msg undo_line", markup=False))
        refresh(self)


__all__ = ["undo_words"]

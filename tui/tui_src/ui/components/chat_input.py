"""
ChatTextArea — multi-line prompt input with history navigation and slash-command autocomplete.

Enter submits; Shift+Enter, Ctrl+J or a backslash before Enter inserts a real newline.
Up/Down navigates frecency history only when cursor is on first/last line.
Tab cycles slash-command completions when text starts with '/'.
When the command palette or file picker is active, Up/Down/Enter/Tab are routed
to the app via duck-typed attribute access so this widget stays decoupled from app.

No src.core imports — this widget is purely UI.
"""

from __future__ import annotations

import time
from typing import Any

from textual.message import Message
from textual.widgets import TextArea
from textual import events

from ..logging import get_logger
from .pasted import PastedTexts

logger = get_logger("chat_input")

ESC_DOUBLE_TAP_MS: int = 500

SLASH_COMMANDS: list[str] = [
    "/help",
    "/clear",
    "/new",
    "/reset",
    "/compact",
    "/undo",
    "/redo",
    "/continue",
    "/unfinished",
    "/interrupt",
    "/status",
    "/doctor",
    "/security",
    "/security-review",
    "/skills",
    "/skill",
    "/theme",
    "/queue",
    "/fast",
    "/reasoning",
    "/effort",
    "/thinking",
    "/thoughts",
    "/tasks",
    "/turbo",
    "/project",
    "/provider",
    "/model",
    "/models",
    "/settings",
    "/setup",
    "/sessions",
    "/timeline",
    "/diff",
    "/notes",
    "/revert",
    "/fork",
    "/rename",
    "/copy",
    "/export",
    "/share",
    "/worktree",
    "/mcp",
    "/quit",
    "/exit",
]

#: They work, but take a line of the list only when they are typed.
SECOND_NAMES = frozenset({"/reset", "/skill", "/effort", "/thinking", "/models", "/share", "/exit"})

SLASH_COMMAND_DESCRIPTIONS: dict[str, str] = {
    "/help": "show this list",
    "/copy": "copy the last answer (or: code, all)",
    "/clear": "clear chat output",
    "/new": "start a new session",
    "/reset": "reset session (alias for /new)",
    "/compact": "compact conversation context",
    "/undo": "take the last message back, with the files that it changed",
    "/redo": "bring back what /undo took, until the next message",
    "/continue": "restore & re-run previous task",
    "/unfinished": "list unfinished work, or go on with one",
    "/interrupt": "cancel running agent",
    "/status": "show agent/provider/model status",
    "/doctor": "run local environment & provider health checks",
    "/security": "scan workspace security",
    "/security-review": "review this project or a folder (S1 to S3, read-only)",
    "/skills": "list available workspace and bundled skills",
    "/skill": "alias for /skills",
    "/theme": "list or switch built-in Textual dark/light themes",
    "/queue": "inspect, pop, clear, or enqueue follow-up prompts",
    "/fast": "switch to fastest/smallest model (NANO tier)",
    "/reasoning": "set thinking/reasoning budget (off|low|medium|high|unset|status)",
    "/effort": "alias for /reasoning",
    "/thinking": "alias for /reasoning",
    "/thoughts": "show or hide the thoughts of the model",
    "/tasks": "show the to-do list of the agent",
    "/turbo": "run commands without asking, until you switch it off",
    "/project": "the setup of this project, or open another project",
    "/provider": "list or switch provider",
    "/model": "list or switch model",
    "/models": "alias for /model",
    "/settings": "open settings screen",
    "/setup": "guided first-run local runtime setup",
    "/sessions": "browse saved sessions",
    "/timeline": "view session message timeline",
    "/diff": "show working-directory diff since last snapshot",
    "/notes": "show the test notes of the last run",
    "/revert": "revert working directory to previous snapshot",
    "/fork": "fork current session to a new independent copy",
    "/rename": "rename the current session",
    "/export": "export a redacted Markdown transcript",
    "/share": "export a redacted shareable session transcript",
    "/worktree": "manage isolated git worktrees for tasks",
    "/mcp": "open the MCP server screen (or: list | add <name> <cmd…> | status | approve)",
    "/quit": "exit the application",
    "/exit": "alias for /quit",
}


def commands_for(text: str) -> list[str]:
    """The commands that *text* can become. A path, a sentence and an unknown word have none."""
    typed = text.lower()
    if not typed.startswith("/"):
        return []
    fits = [name for name in SLASH_COMMANDS if name.startswith(typed)]
    return [name for name in fits if name not in SECOND_NAMES or name == typed] or fits


class ChatTextArea(TextArea):
    """Multi-line prompt input with history navigation and slash-command autocomplete.

    Enter submits the prompt; Shift+Enter inserts a real newline.
    Up/Down arrow navigates history only when the cursor is on the first/last line.
    Tab cycles through slash-command completions when the text starts with '/'.
    When the command palette is visible (app._palette_active), Up/Down/Enter/Tab
    are routed to the palette instead.
    When the file picker is visible (app._at_picker_active), Up/Down/Enter/Tab
    are routed to the file picker instead.
    """

    class Submitted(Message):
        """Posted when the user presses Enter to submit the prompt."""

        def __init__(self, text: str, text_area: "ChatTextArea") -> None:
            super().__init__()
            self.text = text
            self.text_area = text_area

    class TextChanged(Message):
        """Posted on every text change (used to drive command palette and file picker)."""

        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    class InterruptSignal(Message):
        """Posted when the user double-taps Escape to interrupt the running agent."""

        pass

    def __init__(self, placeholder: str = "", **kwargs: Any) -> None:
        # Disable syntax highlighting and line numbers — plain prompt input
        kwargs.setdefault("language", None)
        kwargs.setdefault("show_line_numbers", False)
        if placeholder:
            kwargs.setdefault("placeholder", placeholder)
        super().__init__(**kwargs)
        self._prompt_history: list[str] = []
        self.history_index: int = -1
        self._tab_matches: list[str] = []
        self._tab_index: int = -1
        self._placeholder = placeholder
        self._last_esc_time: float = 0.0
        self.pasted = PastedTexts()

    def on_paste(self, event: events.Paste) -> None:
        text = event.text.replace("\r\n", "\n").replace("\r", "\n")
        if mark := self.pasted.mark_for(text):
            self.replace(mark, *self.selection)
            event.prevent_default()
            event.stop()

    def action_delete_left(self) -> None:
        if not self._removes_a_mark("backspace"):
            super().action_delete_left()

    def action_delete_right(self) -> None:
        if not self._removes_a_mark("delete"):
            super().action_delete_right()

    def _removes_a_mark(self, key: str) -> bool:
        """A mark goes as a whole, with one key."""
        row, column = self.cursor_location
        line = self.document.get_line(row)
        if not self.selection.is_empty:
            return False
        if key == "backspace" and (length := self.pasted.ends_with_mark(line[:column])):
            self.replace("", (row, column - length), (row, column))
            return True
        if key == "delete" and (length := self.pasted.starts_with_mark(line[column:])):
            self.replace("", (row, column), (row, column + length))
            return True
        return False

    # ── Relay TextArea.Changed so the app can update palette / picker ─────

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        """Relay built-in TextArea.Changed as our own TextChanged message."""
        self.post_message(self.TextChanged(text=self.text))

    def tab_list(self) -> tuple[list[str], int]:
        """The commands that Tab is going through, while the text is still one of them."""
        at = self._tab_index
        current = 0 <= at < len(self._tab_matches) and self._tab_matches[at] == self.text
        return (self._tab_matches, at) if current else ([], 0)

    def is_from_history(self) -> bool:
        """An earlier prompt that Up brought back, not something being typed."""
        at = self.history_index
        return 0 <= at < len(self._prompt_history) and self._prompt_history[at] == self.text

    # ── Key routing ───────────────────────────────────────────────────────

    def on_key(self, event: events.Key) -> None:  # type: ignore[override]
        key = event.key
        # The list may still be the one of the letter before: then it does not answer for this text.
        matches = commands_for(self.text)
        palette_active: bool = bool(getattr(self.app, "_palette_active", False)) and (
            not matches or getattr(self.app, "_palette_matches", None) in (None, matches, self._tab_matches)
        )
        at_picker_active: bool = bool(getattr(self.app, "_at_picker_active", False))

        # ── Escape: dismiss file picker first, then palette ───────────────
        if key == "escape" and at_picker_active:
            _hide = getattr(self.app, "_at_picker_hide", None)
            if callable(_hide):
                _hide()
            event.prevent_default()
            return

        # ── File picker navigation ────────────────────────────────────────
        if at_picker_active:
            if key in ("up", "down"):
                _nav = getattr(self.app, "_at_picker_navigate", None)
                if callable(_nav):
                    _nav(key)
                event.prevent_default()
                return
            if key in ("enter", "tab"):
                event.stop()
                _complete = getattr(self.app, "_at_picker_complete", None)
                if callable(_complete):
                    _complete()
                event.prevent_default()
                return

        # ── Escape: dismiss palette if active ─────────────────────────────
        if key == "escape" and palette_active:
            self.post_message(self.TextChanged(text=""))  # signal hide
            event.prevent_default()
            return

        # ── Escape: double-Esc interrupt guard when no overlay active ─────
        if key == "escape":
            now = time.monotonic()
            if (now - self._last_esc_time) < (ESC_DOUBLE_TAP_MS / 1000.0):
                self._last_esc_time = 0.0
                self.post_message(self.InterruptSignal())
            else:
                self._last_esc_time = now
            event.prevent_default()
            return

        # ── Palette navigation ────────────────────────────────────────────
        if palette_active:
            if key in ("up", "down"):
                _nav = getattr(self.app, "_palette_navigate", None)
                if callable(_nav):
                    _nav(key)
                event.prevent_default()
                return
            taken = getattr(self.app, "_palette_chosen", "")
            if key == "tab" and isinstance(taken, str) and taken and taken != self.text:
                # Take the marked one; the list stays, and Tab again goes to the next one (below).
                self._tab_matches, self._tab_index = list(self.app._palette_matches), self.app._palette_index  # type: ignore[attr-defined]
                self.load_text(taken)
                self.move_cursor(self.document.end)
                event.stop()
                event.prevent_default()
                return
            if key == "enter":
                # TASK-37: If text is already a complete slash command or has args,
                # submit immediately instead of trapping Enter in a completion loop.
                raw_stripped = self.text.strip()
                chosen = getattr(self.app, "_palette_chosen", None)
                other = isinstance(chosen, str) and chosen != raw_stripped.lower()
                if " " in raw_stripped or not matches or (raw_stripped.lower() in SLASH_COMMANDS and not other):
                    _complete = getattr(self.app, "_palette_complete", None)
                    if callable(_complete):
                        _complete()
                    self.post_message(self.Submitted(text=self.text.rstrip("\n"), text_area=self))
                    event.prevent_default()
                    return
                _complete = getattr(self.app, "_palette_complete", None)
                completed_enter: str = str(_complete()) if callable(_complete) else ""
                if completed_enter:
                    self.load_text(completed_enter)
                    self.move_cursor(self.document.end)
                event.prevent_default()
                return

        # ── Enter → submit ────────────────────────────────────────────────
        if key == "enter":
            row, column = self.cursor_location
            if self.document.get_line(row)[:column].endswith("\\"):  # works in every terminal
                self.replace("\n", (row, column - 1), (row, column))
                event.prevent_default()
                return
            text = self.text.rstrip("\n")
            if text.strip():
                self.post_message(self.Submitted(text=text, text_area=self))
            event.prevent_default()
            return

        # ── New line. Many terminals send the same for Shift+Enter as for Enter; Ctrl+J is known everywhere ──
        if key in ("shift+enter", "ctrl+j", "alt+enter", "ctrl+enter"):
            self.insert("\n")
            event.prevent_default()
            return

        # ── Tab → slash-command autocomplete cycle ────────────────────────
        if key == "tab":
            current = self.text.rstrip("\n")
            if current.startswith("/"):
                # Keep the original prefix's candidates across consecutive Tabs.
                matches = self._tab_matches
                if not matches or current != matches[self._tab_index]:
                    matches = commands_for(current)
                    self._tab_index = -1
                if matches:
                    self._tab_matches = matches
                    self._tab_index = (self._tab_index + 1) % len(matches)
                    self.load_text(self._tab_matches[self._tab_index])
                    self.move_cursor(self.document.end)
                # An unmatched prefix is still a completion attempt, not focus traversal.
                event.stop()
                event.prevent_default()
                return
            self._tab_matches = []
            self._tab_index = -1
            return

        # ── Reset tab state on any other key ─────────────────────────────
        if key != "shift+tab":
            self._tab_matches = []
            self._tab_index = -1

        # ── Up → history (descending frecency: index 0 = most frequent/recent)
        if key == "up" and self.cursor_at_first_line and not palette_active:
            if (
                self._prompt_history
                and self.history_index < len(self._prompt_history) - 1
            ):
                self.history_index += 1
                self.load_text(self._prompt_history[self.history_index])
                self.move_cursor(self.document.end)
                event.prevent_default()
            return

        # ── Down → history (back toward most frequent/recent, then clear) ─
        if key == "down" and self.cursor_at_last_line and not palette_active:
            if self.history_index > 0:
                self.history_index -= 1
                self.load_text(self._prompt_history[self.history_index])
                self.move_cursor(self.document.end)
                event.prevent_default()
            elif self.history_index == 0:
                self.history_index = -1
                self.clear()
                event.prevent_default()
            return

"""SessionListScreen — browse, resume, and delete saved sessions.

Sessions live in the sessions directory returned by ``src.core.paths.get_sessions_dir()``.
For historical/dev-mode compatibility a legacy per-user fallback (``~/.coding_agent/sessions``) is honoured when the core helpers are unavailable.
No src.core imports — communicates only via self.app methods.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import List, Tuple, Any, Dict

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static
from textual.events import Key
from rich.markup import escape

_log = logging.getLogger(__name__)


class DeleteSessionScreen(ModalScreen[bool]):
    DEFAULT_CSS = """
    DeleteSessionScreen { align: center middle; }
    DeleteSessionScreen Container { width: 58; height: auto; padding: 1 2; background: $surface; }
    """
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title_text = title

    def compose(self) -> ComposeResult:
        with Container():
            yield Label(f"Delete session {self.title_text[:60]}?\nRemove stored history and move the snapshot to trash.", markup=False)
            yield Button("Cancel", id="cancel_delete")
            yield Button("Delete", id="confirm_delete", variant="error")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm_delete")


class SessionListScreen(ModalScreen[None]):
    """Browse, resume, and delete saved sessions."""

    BINDINGS = [
        ("escape", "close_sessions", "Close"),
        Binding("ctrl+n", "new_session", "New", priority=True),
        Binding("ctrl+d", "delete_session", "Delete", priority=True),
        ("n", "new_session", "New"),
    ]

    DEFAULT_CSS = """
    SessionListScreen {
        align: center middle;
    }
    #sessions_dialog {
        width: 72;
        height: auto;
        max-height: 100vh;
        background: #252526;
        border: tall #007acc;
        padding: 1 2;
    }
    #sessions_title {
        text-style: bold;
        color: #4fc1ff;
        margin-bottom: 1;
    }
    #sessions_search {
        border: tall #555555;
        background: #1e1e1e;
        margin-bottom: 1;
    }
    #sessions_list {
        height: auto;
        max-height: 20;
        text-wrap: nowrap;
        background: #252526;
    }
    #sessions_hint {
        color: #808080;
        height: 1;
        margin-top: 1;
    }
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        # list of (path, payload) sorted newest-first
        self._all_sessions: List[Tuple[Path, Dict[str, Any]]] = []
        self._filtered: List[Tuple[Path, Dict[str, Any]]] = []
        self._selected: int = 0
        self._show_new_session: bool = True

    def compose(self) -> ComposeResult:
        with Container(id="sessions_dialog"):
            yield Label("Sessions", id="sessions_title")
            yield Input(placeholder="Search sessions...", id="sessions_search")
            yield Static("", id="sessions_list")
            yield Static(
                "↑/↓ navigate  Enter resume  n new session  d delete  Esc close",
                id="sessions_hint",
            )

    async def on_mount(self) -> None:
        try:
            title = self.query_one("#sessions_title", Label)
            title.update("Sessions")
        except Exception:
            pass
        try:
            self.query_one("#sessions_search", Input).focus()
        except Exception:
            pass
        # Render initial placeholder while loading
        self._render_list()
        # Offload file scanning and parsing to background thread (SPEC-P3.3)
        await self._load_sessions_async()
        self._render_list()

    def _scan_sessions(self) -> list[Tuple[Path, Dict[str, Any]]]:
        """Read and parse session JSON files on a worker thread."""
        try:
            app = getattr(self, "app", None) or getattr(self, "_app", None)
            _get_sessions_dir = getattr(app, "_get_sessions_dir", None)
            if _get_sessions_dir is None:
                _log.warning("app has no _get_sessions_dir — session list will be empty")
                return []
            sessions_dir: Any = _get_sessions_dir()
            if not sessions_dir:
                return []
            files = list(Path(sessions_dir).glob("session_*.json"))
            res: list[Tuple[Path, Dict[str, Any]]] = []
            for f in files:
                try:
                    if f.is_symlink() or not f.is_file():
                        continue
                    payload: Dict[str, Any] = json.loads(f.read_text(encoding="utf-8"))
                    if not isinstance(payload, dict) or not isinstance(payload.get("task_name"), str):
                        continue
                    if not isinstance(payload.get("messages", []), list):
                        continue
                    if not isinstance(payload.get("timestamp", 0), (int, float)):
                        continue
                    time.localtime(payload.get("timestamp", 0))
                    res.append((f, payload))
                except Exception as _parse_err:
                    _log.warning("skipping corrupt session file %s: %s", f.name, _parse_err)
            # Sort by actual timestamp descending (fallback to file mtime) so
            # forked sessions (`session_fork_<ts>.json`) sort chronologically.
            def _sort_key(item: Tuple[Path, Dict[str, Any]]) -> float:
                p, data = item
                ts = data.get("timestamp")
                if isinstance(ts, (int, float)):
                    return float(ts)
                try:
                    return p.stat().st_mtime
                except OSError:
                    return 0.0

            res.sort(key=_sort_key, reverse=True)
            return res[:100]
        except Exception:
            return []

    async def _load_sessions_async(self) -> None:
        """Asynchronously scan session files without blocking the UI thread."""
        import asyncio

        sessions = await asyncio.to_thread(self._scan_sessions)
        self._all_sessions = sessions
        self._filtered = list(self._all_sessions)

    def _load_sessions(self) -> None:
        self._all_sessions = self._scan_sessions()
        self._filtered = list(self._all_sessions)

    def _filter(self, query: str) -> None:
        q = query.lower()
        self._filtered = [
            (p, data)
            for p, data in self._all_sessions
            if not q
            or q in data.get("task_name", "").lower()
            or q in p.name.lower()
            or q in str(data.get("role", "")).lower()
        ]
        # Hide "new session" entry when actively searching
        self._show_new_session = not q
        self._selected = 0

    def _render_list(self) -> None:
        lines = []
        # Account for the title, search, buttons, hints, padding and borders.
        rows = max(1, min(20, self.size.height - 16))
        offset = int(self._show_new_session)
        first = max(0, self._selected - rows + 1)
        if self._show_new_session and first == 0:
            if self._selected == 0:
                lines.append("[bold white on #005f87]  ➕ Start new session [/bold white on #005f87]")
            else:
                lines.append("[bold #4fc1ff]  ➕ Start new session [/bold #4fc1ff]")
        if not self._filtered:
            lines.append("[dim]No sessions found.[/dim]")
        start = max(0, first - offset)
        end = first + rows - offset
        for i, (_, data) in enumerate(self._filtered[start:end], start=start):
            ts = data.get("timestamp", 0)
            date_str = (
                time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "?"
            )
            task = escape(str(data.get("task_name", "?"))[:36])
            msgs = escape(str(data.get("message_count", 0)))
            # GAP-FOOTER-3: annotate child (subagent) sessions with role + status
            is_child = bool(data.get("parent_session_id"))
            role_tag = ""
            ok_tag = ""
            if is_child:
                role = escape(str(data.get("role", "subagent")))
                ok = data.get("ok", True)
                ok_tag = " [bold #22c55e]✓[/]" if ok else " [bold #ff5555]✗[/]"
                role_tag = f"[dim #a78bfa] ↳ {role}[/] "
            indent = "  " if is_child else ""
            if i + offset == self._selected:
                lines.append(
                    f"[bold white on #005f87]{indent}{role_tag}{date_str}  {task:<36} {msgs}m{ok_tag}[/bold white on #005f87]"
                )
            else:
                lines.append(
                    f"{indent}{role_tag}[dim]{date_str}[/dim]  [cyan]{task:<36}[/cyan] [dim]{msgs}m[/dim]{ok_tag}"
                )
        try:
            self.query_one("#sessions_list", Static).update("\n".join(lines))
        except Exception:
            pass

    def on_input_changed(self, event: Input.Changed) -> None:
        self._filter(event.value)
        self._render_list()

    def on_resize(self) -> None:
        self._render_list()

    def action_delete_session(self) -> None:
        self._delete_selected()

    def on_key(self, event: Key) -> None:
        from textual.widgets import Input

        if event.key == "ctrl+d":
            self._delete_selected()
            event.prevent_default()
            return
        if event.key == "ctrl+n":
            self._start_new_session()
            event.prevent_default()
            return
        if isinstance(self.focused, Input) and event.key not in ("escape", "down", "up", "enter"):
            return
        if not self._filtered:
            if getattr(self, "_show_new_session", False) and event.key in ("enter", "n"):
                self._start_new_session()
                event.prevent_default()
            return
        if event.key == "up":
            self._selected = max(0, self._selected - 1)
            self._render_list()
            event.prevent_default()
        elif event.key == "down":
            _max = len(self._filtered) + (1 if self._show_new_session else 0) - 1
            self._selected = min(max(0, _max), self._selected + 1)
            self._render_list()
            event.prevent_default()
        elif event.key == "enter":
            self._open_selected()
            event.prevent_default()
        elif event.key == "d":
            self._delete_selected()
        elif event.key == "n":
            self._start_new_session()

    def _start_new_session(self) -> None:
        """Signal the app to start a new session and close this modal."""
        try:
            from tui.tui_src.ui.events import SlashCommand
            self.app.post_message(SlashCommand("new"))
        except Exception:
            pass
        self.dismiss()

    def _open_selected(self) -> None:
        """Resume the selected session."""
        if not self._filtered:
            return
        # "Start new session" entry selected
        if self._show_new_session and self._selected == 0:
            self._start_new_session()
            return
        self._resume_selected()

    def _resume_selected(self) -> None:
        if not self._filtered:
            return
        if self._show_new_session and self._selected == 0:
            self._start_new_session()
            return
        _offset = 1 if self._show_new_session else 0
        idx = self._selected - _offset
        if idx < 0 or idx >= len(self._filtered):
            return
        path, data = self._filtered[idx]
        working_dir = data.get("working_dir", "")
        try:
            app: Any = self.app
            bridge = app._bridge
            messages = bridge.saved_messages(path, data)
            if not messages:
                raise ValueError("Missing session history")
            if bridge.history and app._session_id != data["session_id"] and not app._save_session_snapshot():
                raise ValueError("Current session could not be saved")
            bridge.resume_session(data["session_id"], messages, working_dir)
            task = str(data.get("task_name", "session"))
            app._session_custom_title = task
            self.app.sub_title = task
            self.app.notify(f"Session resumed: {escape(task[:40])}")
        except Exception:
            self.query_one("#sessions_list", Static).update(
                "Failed to resume. Check the workspace and saved session, then reopen the list."
            )
            return
        self.dismiss()

    def _delete_selected(self) -> None:
        if not self._filtered:
            return
        if self._show_new_session and self._selected == 0:
            return
        _offset = 1 if self._show_new_session else 0
        idx = self._selected - _offset
        if idx < 0 or idx >= len(self._filtered):
            return
        path, data = self._filtered[idx]

        def finish(confirmed: bool | None) -> None:
            if not confirmed:
                return
            try:
                app: Any = self.app
                app._bridge.delete_saved(path, data)
            except Exception as exc:
                self.app.notify(f"Delete failed: {exc}", severity="error")
                return
            self._filtered = [(p, d) for p, d in self._filtered if p != path]
            self._all_sessions = [(p, d) for p, d in self._all_sessions if p != path]
            _max = len(self._filtered) + (1 if self._show_new_session else 0) - 1
            self._selected = min(self._selected, max(0, _max))
            self._render_list()
            self.app.notify("Session deleted; snapshot moved to trash.")

        self.app.push_screen(DeleteSessionScreen(str(data.get("task_name", ""))), finish)

    def action_close_sessions(self) -> None:
        self.dismiss()

    def action_new_session(self) -> None:
        self._start_new_session()

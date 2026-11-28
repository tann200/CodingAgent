"""SessionScreen — session browser with fork, revert, and resume actions (P2-2 / P3-2).

Extends ``SessionListScreen`` with additional actions surfaced in the UI:
- **Fork** (`f`): create an independent copy of the selected session
- **Revert** (`r`): restore the working directory to the selected session's git snapshot
  - Requires confirmation via a modal dialog (``RevertConfirmScreen``) before running
    the destructive ``git stash`` + ``git checkout`` commands.
- **Resume** (Enter): load the selected session's history and restart (existing behaviour
  from ``SessionListScreen._resume_selected()``)

This screen is used by:
- P3-2: ``Ctrl+R`` binding in ``AgentApp`` → ``push_screen(SessionScreen())``
- P2-2: ``/fork`` and ``/revert`` slash commands (wired in builtin_commands.py)

Architecture
------------
``SessionScreen`` is a drop-in replacement for ``SessionListScreen`` in all
``push_screen()`` call sites — it is backward-compatible (same constructor
signature and ``dismiss()`` contract).  The added keybindings (``f``, ``r``)
are additive and do not interfere with the parent's bindings.
"""

from __future__ import annotations

import logging
import subprocess
import time
import uuid
from pathlib import Path
from typing import Optional

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from .session_list import SessionListScreen

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Confirmation dialog (P2-2)
# ---------------------------------------------------------------------------


class RevertConfirmScreen(ModalScreen[bool]):
    """Modal confirmation dialog before running a destructive git-revert.

    Returns ``True`` when the user confirms; ``False`` (or ``None``) on cancel.
    """

    DEFAULT_CSS = """
    RevertConfirmScreen {
        align: center middle;
    }
    #confirm_dialog {
        background: $surface;
        border: tall $primary;
        padding: 1 2;
        width: 60;
        height: auto;
    }
    #confirm_message {
        margin-bottom: 1;
    }
    #confirm_buttons {
        align: right middle;
        height: auto;
    }
    Button {
        margin-left: 1;
    }
    """

    def __init__(self, sha: str, working_dir: str) -> None:
        super().__init__()
        self._sha = sha
        self._working_dir = working_dir

    def compose(self) -> ComposeResult:
        with Container(id="confirm_dialog"):
            yield Label(
                f"⚠ Revert working directory to git snapshot {self._sha[:12]}?\n\n"
                f"  Directory: {self._working_dir}\n\n"
                "  Uncommitted changes will be stashed. This cannot be undone easily.",
                id="confirm_message",
                markup=False,
            )
            with Horizontal(id="confirm_buttons"):
                yield Button("Revert", id="btn_confirm", variant="error")
                yield Button("Cancel", id="btn_cancel", variant="default")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "btn_confirm")

    def on_key(self, event: Key) -> None:
        if event.key == "escape":
            self.dismiss(False)
            event.prevent_default()
        elif event.key == "enter":
            self.dismiss(True)
            event.prevent_default()


# ---------------------------------------------------------------------------
# SessionScreen
# ---------------------------------------------------------------------------


class SessionScreen(SessionListScreen):
    """Session browser with fork, revert, and resume (P2-2 / P3-2).

    Keybindings (additive to parent):
    - ``f``: fork selected session → new independent session snapshot
    - ``r``: revert working directory to selected session's git snapshot
      (shows ``RevertConfirmScreen`` confirmation dialog first)
    - ``Enter``: resume selected session (inherited)
    - ``d``: delete/trash selected session (inherited)
    - ``Esc``: close (inherited)
    """

    BINDINGS = [
        ("escape", "close_sessions", "Close"),
        Binding("ctrl+f", "fork_session", "Fork", priority=True),
        Binding("ctrl+r", "revert_session", "Revert", priority=True),
        Binding("ctrl+d", "delete_session", "Delete", priority=True),
        Binding("ctrl+n", "new_session", "New", priority=True),
        ("f", "fork_session", "Fork"),
        ("r", "revert_session", "Revert"),
    ]

    # Override hint text to show new keybindings
    _HINT_TEXT = "↑/↓ navigate  Enter resume  Ctrl+F fork  Ctrl+R revert  Ctrl+D delete  Ctrl+N new  Esc close"

    def compose(self) -> ComposeResult:
        with Container(id="sessions_dialog"):
            yield Label("Sessions", id="sessions_title")
            yield Input(placeholder="Search sessions...", id="sessions_search")
            yield Static("", id="sessions_list")
            with Horizontal(id="sessions_actions"):
                yield Button("Resume", id="btn_session_resume", variant="primary")
                yield Button("Fork", id="btn_session_fork")
                yield Button("Revert", id="btn_session_revert", variant="warning")
                yield Button("Delete", id="btn_session_delete", variant="error")
                yield Button("New", id="btn_session_new")
            yield Static(self._HINT_TEXT, id="sessions_hint")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "btn_session_resume":
            self._open_selected()
        elif bid == "btn_session_fork":
            self.action_fork_session()
        elif bid == "btn_session_revert":
            self.action_revert_session()
        elif bid == "btn_session_delete":
            self._delete_selected()
        elif bid == "btn_session_new":
            self._start_new_session()

    # ------------------------------------------------------------------
    # Fork action
    # ------------------------------------------------------------------

    def action_fork_session(self) -> None:
        """Fork the selected session into a new independent session snapshot."""
        _offset = 1 if getattr(self, "_show_new_session", False) else 0
        idx = self._selected - _offset
        if idx < 0:
            self.app.notify("Cannot fork the 'Start new session' item.", severity="warning")
            return
        if not self._filtered or idx >= len(self._filtered):
            self.app.notify("No session selected.", severity="warning")
            return
        path, data = self._filtered[idx]
        try:
            sessions_dir = getattr(self.app, "_get_sessions_dir", lambda: None)()
            if not sessions_dir:
                raise RuntimeError("sessions directory unavailable")
            ts = int(time.time())
            fork_name = f"session_fork_{ts}.json"
            fork_path = Path(sessions_dir) / fork_name
            from src.core.session_snapshot import StoredSession, save_session

            fork_session_id = str(uuid.uuid4())
            fork_snapshot = StoredSession(
                version=int(data.get("version", 1)),
                session_id=fork_session_id,
                task_name=f"[fork] {data.get('task_name', 'session')}",
                working_dir=str(data.get("working_dir", "")),
                messages=list(data.get("messages") or []),
                message_count=int(data.get("message_count") or len(data.get("messages") or [])),
                turn_count=int(data.get("turn_count") or 0),
                input_tokens=int(data.get("input_tokens") or 0),
                output_tokens=int(data.get("output_tokens") or 0),
                created_at=str(data.get("created_at") or ""),
                timestamp=float(ts),
                git_sha=data.get("git_sha"),
                forked_from=str(path.name),
            )
            save_session(fork_snapshot, path=fork_path)
            self.app.notify(f"Session forked → {fork_name}")
            self._load_sessions()
            self._render_list()
        except Exception as exc:
            self.app.notify(f"Fork failed: {exc}", severity="error")

    # ------------------------------------------------------------------
    # Revert action (with confirmation dialog)
    # ------------------------------------------------------------------

    def action_revert_session(self) -> None:
        """Prompt for confirmation then revert the working directory.

        Shows ``RevertConfirmScreen`` and only proceeds with the destructive
        ``git stash + git checkout`` if the user confirms.
        """
        _offset = 1 if getattr(self, "_show_new_session", False) else 0
        idx = self._selected - _offset
        if idx < 0:
            self.app.notify("Cannot revert the 'Start new session' item.", severity="warning")
            return
        if not self._filtered or idx >= len(self._filtered):
            self.app.notify("No session selected.", severity="warning")
            return
        _, data = self._filtered[idx]
        git_sha: Optional[str] = data.get("git_sha") or data.get("snapshot_sha")
        working_dir: str = data.get("working_dir", "")
        if not git_sha:
            self.app.notify(
                "No git snapshot stored for this session.", severity="warning"
            )
            return
        if not working_dir:
            self.app.notify("No working directory recorded.", severity="warning")
            return

        def _on_confirm(confirmed: bool | None) -> None:
            if not confirmed:
                return
            self._do_revert(git_sha, working_dir)

        self.app.push_screen(RevertConfirmScreen(git_sha, working_dir), _on_confirm)

    def _do_revert(self, git_sha: str, working_dir: str) -> None:
        """Execute the git revert after user confirmation."""
        import re
        import threading

        if not re.match(r"^[0-9a-fA-F]{4,40}$", git_sha):
            self.app.notify("Invalid git SHA format.", severity="error")
            return

        def _worker() -> None:
            try:
                cwd = Path(working_dir)
                if not cwd.is_dir():
                    raise RuntimeError(f"Working directory not found: {working_dir}")
                # Stash any local changes first so the checkout doesn't fail
                stash_result = subprocess.run(
                    ["git", "stash", "--include-untracked"],
                    cwd=str(cwd),
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if stash_result.returncode != 0:
                    stash_err = (stash_result.stderr or "").strip()[:120]
                    _log.warning("git stash failed (proceeding anyway): %s", stash_err)
                result = subprocess.run(
                    ["git", "checkout", git_sha],
                    cwd=str(cwd),
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if result.returncode == 0:
                    try:
                        self.app.call_from_thread(self.app.notify, f"Reverted to snapshot {git_sha[:8]}")
                    except Exception:
                        pass
                else:
                    err = (result.stderr or "").strip()[:120]
                    try:
                        self.app.call_from_thread(self.app.notify, f"git checkout failed: {err}", severity="error")
                    except Exception:
                        pass
            except FileNotFoundError:
                try:
                    self.app.call_from_thread(self.app.notify, "git not found in PATH.", severity="error")
                except Exception:
                    pass
            except Exception as exc:
                try:
                    self.app.call_from_thread(self.app.notify, f"Revert failed: {exc}", severity="error")
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()
        self.dismiss()

    # ------------------------------------------------------------------
    # Key handler — extends parent
    # ------------------------------------------------------------------

    def on_key(self, event: Key) -> None:
        """Route fork/revert keys; delegate everything else to parent."""
        from textual.widgets import Input

        if event.key == "ctrl+f":
            self.action_fork_session()
            event.prevent_default()
            return
        if event.key == "ctrl+r":
            self.action_revert_session()
            event.prevent_default()
            return
        if isinstance(self.focused, Input) and event.key not in ("escape", "down", "up", "enter"):
            return
        if event.key == "f":
            self.action_fork_session()
            event.prevent_default()
        elif event.key == "r":
            self.action_revert_session()
            event.prevent_default()
        else:
            super().on_key(event)

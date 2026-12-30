"""AppSessionMixin — session lifecycle methods for AgentApp.

Extracted from ``tui/src/ui/app.py`` (lines 676–816) to reduce AgentApp
to a ≤400-line core.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from rich.markup import escape
from textual import on
from textual.containers import VerticalScroll
from textual.widgets import Static

from .bus import SessionHydratedEvent
from .logging import get_logger

from ._app_protocol import AgentAppProtocol
from .calm_view import refresh, topic_of

logger = get_logger("app_session")


def _same_workspace_dir(ev_wd: str, own_wd: str) -> bool:
    """Whether two working-directory strings name the same directory.

    A sync helper — the ASYNC240 pattern of ``_resolved_workdir`` in lsp_tools:
    ``handle_session_hydrated`` must not yield between reading the event and
    deciding.  The anyio version of this comparison added a yield exactly
    there, which changed the event interleaving the message-queue drain
    depends on: ``test_tui_slash_queue_command`` failed 5 of 5 with it and
    passes 5 of 5 without.
    """
    try:
        return Path(ev_wd).resolve() == Path(own_wd).resolve()
    except Exception:
        return ev_wd == own_wd


class AppSessionMixin(AgentAppProtocol):
    """Session lifecycle helpers — snapshot, new session, sidebar reset.

    Expects the host class to expose:
    - ``self._bridge`` (AgentBridge instance)
    - ``self._session_id`` (str)
    - ``self._modified_files`` (list[str])
    - ``self.total_tokens``, ``self.pending_tasks``, ``self.queue_size`` (reactive ints)
    - ``self._tool_call_count``, ``self._session_input_tokens``,
      ``self._session_output_tokens`` (int)
    - ``self.query_one(selector, type)`` — Textual standard
    - ``self._update_status_bar()`` — from StatusBarMixin
    - ``self._clear_chat_panel()`` — from ChatDisplayMixin
    """

    # ── Session snapshot ──────────────────────────────────────────────────

    def action_open_sessions(self: AgentAppProtocol) -> None:
        from .screens.session_screen import SessionScreen

        if getattr(self._bridge, "private_session", lambda: False)():
            self.notify("Saved sessions unavailable in private mode", severity="warning")
            return
        self.push_screen(SessionScreen())

    def _get_sessions_dir(self: AgentAppProtocol) -> Path:
        # Cross-platform sessions directory, resolved through the bridge layer.
        from ._bridge_ui_services import BridgeUiServicesMixin

        d = BridgeUiServicesMixin.get_sessions_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save_session_snapshot(self: AgentAppProtocol) -> bool:
        """Snapshot current session to the sessions directory returned by
        ``src.core.paths.get_sessions_dir()`` (fallback to ~/.coding_agent/sessions
        in TUI dev mode).

        TASK-05: enriched payload includes version, session_id, turn_count,
        input_tokens, output_tokens for SessionListScreen + resumption.
        """
        from ._bridge_ui_services import BridgeUiServicesMixin

        if getattr(self._bridge, "private_session", lambda: False)():
            return False
        try:
            with self._bridge._history_lock:
                history = list(self._bridge.history)
            if not history:
                return False
            first_user = next(
                (text[:60] for role, text in history if role == "user"), ""
            )
            task_name = getattr(self, "_session_custom_title", None) or first_user
            turn_count = self._bridge.get_turn_count()
            input_tokens, output_tokens = self._bridge.get_usage_totals()
            created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            wd_str = self._bridge.working_dir or str(os.getcwd())
            git_sha: str | None = None
            try:
                import subprocess

                res = subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    cwd=wd_str,
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
                if res.returncode == 0 and res.stdout.strip():
                    git_sha = res.stdout.strip()
            except Exception:
                pass
            path = BridgeUiServicesMixin.save_session_snapshot(
                session_id=str(self._session_id),
                task_name=task_name,
                working_dir=wd_str,
                messages=[{"role": role, "content": text} for role, text in history],
                message_count=len(history),
                turn_count=turn_count,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                created_at=created_at,
                timestamp=time.time(),
                git_sha=git_sha,
                path=self._get_sessions_dir() / f"session_{self._session_id}.json",
            )
            logger.info("Session snapshot written atomically: %s", path)
            return True
        except Exception as exc:
            logger.error("Session snapshot save failed: %s", exc)
            return False

    # ── §10.3 New session ─────────────────────────────────────────────────

    def _handle_session_new(self: AgentAppProtocol) -> None:
        """Called from bridge when session.new fires."""
        self._clear_chat_panel()
        self._reset_sidebar()

    @on(SessionHydratedEvent)
    async def handle_session_hydrated(self: AgentAppProtocol, event: SessionHydratedEvent) -> None:
        """Mount restored session history into the chat log when a session is resumed."""
        if not getattr(self, "is_running", True):
            return
        # Ignore hydration responses emitted by an orchestrator for a different workspace.
        ev_wd = str(getattr(event, "working_dir", "") or "").strip()
        own_wd = str(getattr(self._bridge, "_working_dir", "") or "").strip()
        if not own_wd:
            _orch = getattr(self._bridge, "_orchestrator", None)
            if _orch is not None and getattr(_orch, "working_dir", None):
                own_wd = str(_orch.working_dir)
        if ev_wd and own_wd and not _same_workspace_dir(ev_wd, own_wd):
            return
        if event.session_id and event.session_id != "default" and event.session_id != self._session_id:
            self._reset_sidebar()
        if not event.messages:
            if event.session_id and event.session_id != "default":
                self._session_id = event.session_id
            return
        try:
            self.query_one("#chat_log", VerticalScroll)
        except Exception:
            return
        self._clear_chat_panel()
        self._session_id = event.session_id
        # S8 review point 2: a resumed session is not a new conversation —
        # the setup questions do not ask into it.
        self._conversation_started = True
        from tui.tui_src.ui.components.artifact import AgentArtifact

        for msg in event.messages:
            if not isinstance(msg, dict):
                continue
            role = msg.get("role", "")
            content = msg.get("content", "")
            if not content:
                continue
            if not getattr(self, "is_running", True):
                return
            try:
                if role == "user":
                    self._topic = self._topic or topic_of(str(content))
                    w = Static(
                        f"{escape(str(content))}",
                        classes="user_msg",
                        markup=True,
                    )
                    await self._mount_chat_widget(w)
                elif role == "assistant":
                    art = AgentArtifact(content=content, title="Response", kind="answer")
                    await self._mount_chat_widget(art)
            except Exception:
                return
        refresh(self)
        self.notify(f"Session restored ({len(event.messages)} messages)")

    def _reset_sidebar(self: AgentAppProtocol) -> None:
        self._modified_files.clear()
        self._line_counts.clear()
        self.total_tokens = 0
        self.pending_tasks = 0
        self._queued_messages.clear()
        self._backend_queue_size = 0
        self._pending_perm_count = 0
        self._tool_call_count = 0
        self._session_input_tokens = 0
        self._session_output_tokens = 0
        self._session_cost = 0.0
        self._last_task_text = ""
        self._continue_state = None
        self._latest_receipt = {}
        self._latest_status_line = ""
        try:
            self._show_tasks([])
            self.query_one("#sb_task_status", Static).update("idle")
            self.query_one("#sb_plan_bar", Static).update("—")
            self.query_one("#sb_plan_desc", Static).update("")
            self._topic = ""
            self.query_one("#sb_tool_activity", Static).update("—")
            self._update_perm_badge()
            self.query_one("#sb_workdir", Static).update(str(self._bridge.working_dir or "."))
            limit = getattr(self, "context_window", 32000) or 32000
            self.query_one("#sb_tokens", Static).update(f"0 / {limit:,}  (0.0%)")
            self.query_one("#sb_context", Static).update("In: — | Out: —")
            self.query_one("#sb_cost", Static).update("Est. cost: —")
            self.query_one("#sb_tool_count", Static).update("0")
            self.query_one("#sb_files", Static).update("None")
            self.query_one("#sb_status", Static).update("Status: idle")
            self._say_status("idle")
            self._update_status_bar()
        except Exception as e:
            logger.error(f"Error resetting sidebar: {e}")

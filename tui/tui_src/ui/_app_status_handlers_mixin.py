"""AppStatusHandlersMixin — token, context, provider, notification handlers.

Extracted from ``tui/src/ui/app.py`` (lines 1613–1822) to reduce AgentApp
to a ≤400-line core.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on
from textual.widgets import Label, Static

from .bus import (
    ContextCompactedEvent,
    ContextDegradedEvent,
    FileModifiedEvent,
    GitBranchEvent,
    NotificationEvent,
    ProviderModelsListEvent,
    ProviderStatusChangeEvent,
    RetryAttemptEvent,
    RetryFailedEvent,
    RetrySucceededEvent,
    RoleTransitionEvent,
    SessionHealthEvent,
    StatusUpdate,
    TaskEscalatedEvent,
    TaskLifecycleEvent,
    TaskQueueUpdatedEvent,
    TaskReceiptEvent,
    TokenBudgetEvent,
    TokenUsageEvent,
)
from .components import SideBySideDiff
from .calm_view import answer_is_known, end_words, is_in_use, learn_from_the_run, refresh, show_mcp_servers
from .components.approval_bar import ApprovalBar
from .components.task_receipt import TaskReceiptCard, settlement_words, went_quietly
from .logging import get_logger

from ._app_protocol import AgentAppProtocol
from .start_view import add_start_view, show_branch
from .tool_view import inner, lines_changed, short_path

if TYPE_CHECKING:
    from textual.notifications import SeverityLevel

logger = get_logger("app_status")


def _budget_color(percent: float) -> str:
    if percent >= 86:
        return "#ff5555"
    if percent >= 61:
        return "#facc15"
    return "#22c55e"

class AppStatusHandlersMixin(AgentAppProtocol):
    """Token budget, git, notification, role, provider, file, task, and retry handlers.

    Expects the host class to expose:
    - ``self.total_tokens``, ``self.context_window`` (reactive ints)
    - ``self.pending_tasks``, ``self.queue_size`` (reactive ints)
    - ``self.active_role`` (reactive str)
    - ``self._session_input_tokens``, ``self._session_output_tokens`` (int)
    - ``self._modified_files`` (list[str])
    - ``self._bridge`` (AgentBridge)
    - ``self._settings`` (SettingsStore)
    - ``self._update_status_bar``, ``self._update_role_display``
    - ``self._update_provider_status_widgets``, ``self._finalize_stream``
    - ``self._update_status_text``
    - ``self._mount_chat_widget``, ``self._chat_handle_*`` delegate methods
    - ``self.query_one``, ``self.notify``
    """

    # ── Token budget (§12.4) ──────────────────────────────────────────────

    @on(TokenBudgetEvent)
    def handle_token_budget(self: AgentAppProtocol, event) -> None:
        color = _budget_color(event.percent)
        self.total_tokens = event.used
        self.context_window = event.limit
        try:
            self.query_one("#sb_tokens", Static).update(
                f"[bold {color}]{event.used:,} / {event.limit:,}  ({event.percent:.1f}%)[/]"
            )
        except Exception:
            pass
        # The event comes after every tool call; one message is enough until there is room again.
        warned = getattr(self, "_budget_warned", False)
        setattr(self, "_budget_warned", bool(event.warning))  # noqa: B010 -- not in the protocol
        if event.warning and not warned:
            self.notify(
                f"Token budget at {event.percent:.0f}% — consider /compact",
                severity="warning",
                timeout=6,
            )
        self._update_status_bar()

    # ── Git branch (T_SIDEBAR) ─────────────────────────────────────────────

    @on(GitBranchEvent)
    def handle_git_branch(self: AgentAppProtocol, event) -> None:
        dirty_mark = " [bold #facc15]*[/]" if event.dirty else ""
        ahead_behind = ""
        if event.ahead:
            ahead_behind += f" ↑{event.ahead}"
        if event.behind:
            ahead_behind += f" ↓{event.behind}"
        dot = "[bold #22c55e]●[/]" if event.branch else "[dim]○[/]"
        try:
            self.query_one("#sb_git", Static).update(
                f"{dot} {escape(event.branch or '')}{ahead_behind}{dirty_mark}",
            )
        except Exception:
            pass

    # ── Old token usage (backwards compat) ────────────────────────────────

    @on(TokenUsageEvent)
    def handle_token_usage(self: AgentAppProtocol, event) -> None:
        self.total_tokens = event.total or event.total_tokens
        self.context_window = event.model_window or 32000
        used_pct = (
            (self.total_tokens / self.context_window * 100)
            if self.context_window
            else 0
        )
        color = _budget_color(used_pct)
        # Context occupancy is not provider-billed session usage.
        try:
            self.query_one("#sb_tokens", Static).update(
                f"[bold {color}]{self.total_tokens:,} / {self.context_window:,}  ({used_pct:.1f}%)[/]"
            )
            self._update_status_bar()
        except Exception as e:
            logger.error(f"Error updating token display: {e}")

    # ── Notifications (§4.5 ui.notification) ─────────────────────────────

    @on(NotificationEvent)
    def handle_notification(self: AgentAppProtocol, event) -> None:
        severity_map = {
            "success": "information",
            "error": "error",
            "warning": "warning",
            "info": "information",
        }
        sev = severity_map.get(event.level, "information")
        self.notify(str(event.message), severity=cast("SeverityLevel", sev), timeout=5, markup=False)

    # ── Session health ────────────────────────────────────────────────────

    @on(SessionHealthEvent)
    async def handle_session_health(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_session_health(event)

    # ── Status + role ─────────────────────────────────────────────────────

    @on(StatusUpdate)
    def handle_status(self: AgentAppProtocol, event) -> None:
        logger.info(f"Status: {event.message}")
        self._update_status_text(event.message)
        self._say_status(str(event.message))
        self.notify(str(event.message), timeout=3, markup=False)

    @on(RoleTransitionEvent)
    async def handle_role_transition(self: AgentAppProtocol, event) -> None:
        self._finalize_stream()
        self.active_role = event.to_role
        self._update_role_display(event.to_role)
        self._update_status_bar()
        if hasattr(self, "_bridge") and self._bridge is not None:
            try:
                self._bridge.set_active_role(event.to_role)
            except Exception:
                pass
        logger.info(f"Role transition: {event.from_role} → {event.to_role}")
        from .components.status_bar import ROLE_COLORS, ROLE_LABELS

        color = ROLE_COLORS.get(event.to_role, "#888888")
        label = ROLE_LABELS.get(event.to_role, event.to_role.upper().replace("_", " "))
        from_label = ROLE_LABELS.get(
            event.from_role, event.from_role.upper().replace("_", " ")
        )
        widget = Static(
            f"[bold {color}]>> {from_label} → {label}[/]",
            classes="system_msg",
            markup=True,
        )
        await self._mount_chat_widget(widget)

    @on(ProviderModelsListEvent)
    def handle_provider_models_list(
        self: AgentAppProtocol, event: ProviderModelsListEvent
    ) -> None:
        """Feed a live-discovered model list into the in-memory settings store.

        In-memory only — the bundled providers.json catalog is never rewritten.
        """
        if not event.provider or not event.models:
            return
        try:
            self._settings.update_provider_models(event.provider, event.models)
        except Exception:
            pass

    @on(ProviderStatusChangeEvent)
    def handle_provider_status(self: AgentAppProtocol, event) -> None:
        logger.info(
            f"Provider {event.provider}: {event.old_status} → {event.new_status}"
        )
        if not is_in_use(self, str(event.provider)):
            return  # every known server is asked in the background; the line shows the one in use
        if event.new_status in ("checking", "initializing") and answer_is_known(self, str(event.provider)):
            return  # the note that a question starts can come after its answer
        self._update_provider_status_widgets(event.provider, event.new_status)
        try:
            banner = self.query_one("#provider_banner", Static)
            banner.remove_class("connected", "error")
            if event.new_status in ("connected", "model_ready"):
                banner.add_class("connected")
            elif event.new_status in ("error", "failed"):
                banner.add_class("error")
        except Exception:
            pass

    @on(TaskQueueUpdatedEvent)
    def handle_task_queue(self: AgentAppProtocol, event) -> None:
        if event.run_id and event.run_id not in {"default", self._session_id}:
            return
        self.pending_tasks = event.pending_count
        self._backend_queue_size = event.queue_size
        self._update_queue_display()

    @on(TaskLifecycleEvent)
    def handle_task_lifecycle(self: AgentAppProtocol, event) -> None:
        """Update the single live lifecycle status line, dropping stale events."""
        seq = int(getattr(event, "run_seq", 0) or 0)
        latest = int(getattr(self, "_latest_lifecycle_seq", 0) or 0)
        if seq > 0 and seq < latest:
            return
        if seq > latest:
            self._latest_lifecycle_seq = seq
        secs = max(0.0, float(getattr(event, "elapsed_ms", 0.0) or 0.0) / 1000.0)
        phase = str(getattr(event, "phase", "") or "idle")
        prog = str(getattr(event, "last_progress", "") or "—")[:80]
        act = str(getattr(event, "action", "") or "Ready")
        # The card in the chat shows the outcome in full; here it would be cut off.
        last = "" if prog.startswith("Outcome:") else f" | Last: {prog}"
        line = f"Phase: {phase} | {secs:.1f}s{last} | Action: {act}"
        self._latest_status_line = line
        self._run_clock(phase == "starting")
        try:
            self.query_one("#sb_task_status", Static).update(escape(line))
        except Exception:
            pass

    def _start_display(self: AgentAppProtocol) -> None:
        self._show_tasks([])
        self._show_thoughts = bool(self._settings.get("show_thoughts", True))
        self.query_one("#chat_log").anchor()  # follow new output until the user scrolls up
        line = Static("", id="working_line", markup=False)
        line.display = False
        self.mount(line, before="#user_input")
        self._topic, self._end_line = "", None
        self.mount(Static("", id="mode_line"), after="#user_input")
        add_start_view(self)
        show_mcp_servers(self)
        refresh(self)
        show_branch(self)

    def _run_clock(self: AgentAppProtocol, running: bool) -> None:
        """Show at once, and then every second, that the task goes on, and with what."""
        timer, going = getattr(self, "_clock_timer", None), getattr(self, "_clock_started", None)
        if running and timer is not None and going is not None and not self.agent_running:
            return  # the clock of this task runs since the message was sent
        if timer is not None:
            timer.stop()
        self._clock_timer = None
        if (driver := getattr(self, "_driver", None)) is not None:
            driver.write("\x1b[?25l")  # a program that ran can bring the cursor of the Windows console back
        for line in self.query("#working_line"):
            line.display = running
        if not running:
            show_branch(self)
            return
        self._now_doing, self._status_words, started = "", "", going if going is not None and timer is not None else time.monotonic()
        self._clock_started, calls = started, self._tool_call_count

        def tick() -> None:
            seconds = int(time.monotonic() - started)
            waiting = "the model thinks"
            if self._tool_call_count == calls and seconds >= 5:
                waiting = "the model reads your message; the first answer takes the longest"
            if "not connected" in str(self.query_one("#sb_provider", Static).render()):
                waiting = "the server does not answer; trying again"
            asked = any(bar.pending_count for bar in self.query("#approval_bar").results(ApprovalBar))
            doing = "waits for your Allow or Deny" if asked else self._now_doing or getattr(self, "_status_words", "") or waiting
            for line in self.query("#working_line"):
                cast("Static", line).update(f"{'●' if seconds % 2 == 0 else '○'} Working {seconds} s: {doing}   (Esc twice stops)")
            self.query_one("#sb_task_status", Static).update(escape(f"Phase: working {seconds} s | {doing} | Esc to cancel"))

        try:
            self.query_one("#sb_status", Static).update("Status: working")
            self._clock_timer = self.set_interval(1.0, tick)
            tick()
        except Exception as exc:
            logger.debug("no clock: %s", exc)

    def _say_status(self: AgentAppProtocol, message: str) -> None:
        """What the agent says about itself, such as "Reviewing the change", beside the clock."""
        words = "" if message.lower() in ("idle", "ready", "") else message
        self._status_words = words
        if getattr(self, "_clock_timer", None) is None:
            for line in self.query("#working_line"):
                line.display = bool(words)
                cast("Static", line).update(f"● {words}")

    def _count_file_changes(self: AgentAppProtocol, data: object) -> None:
        """Add up the changed lines of each file for the sidebar."""
        added, removed = lines_changed(data)
        path = short_path(inner(data).get("path"), str(self._bridge.working_dir or ""))
        if path and (added or removed):
            counts = self._line_counts
            before = counts.get(path, (0, 0))
            counts[path] = (before[0] + added, before[1] + removed)
            self._show_modified_files()

    def _show_tasks(self: AgentAppProtocol, tasks: list[tuple[str, str]]) -> None:
        """The to-do list of the agent in the sidebar, hidden while there is none."""
        self._tasks = tasks
        marks = {"done": "[#22c55e]\\[✓][/]", "in_progress": "[bold #facc15]\\[•][/]", "blocked": "[#ff5555]\\[!][/]", "cancelled": "[dim]\\[-][/]"}
        lines = []
        for state, text in tasks:
            mark = marks.get(state, "\\[ ]")
            words = escape(text)
            lines.append(f"{mark} " + (f"[dim]{words}[/]" if state in ("done", "cancelled") else f"[bold]{words}[/]" if state == "in_progress" else words))
        done = sum(state == "done" for state, _ in tasks)
        title, body = self.query_one("#sb_tasks_title", Label), self.query_one("#sb_tasks", Static)
        title.update(f"TASKS {done}/{len(tasks)}")
        body.update("\n".join(lines))
        title.display = body.display = bool(tasks)

    def _show_modified_files(self: AgentAppProtocol) -> None:
        lines, workdir = [], str(getattr(self._bridge, "working_dir", "") or "")
        shown = self._modified_files[-12:]
        if len(self._modified_files) > len(shown):
            lines.append(f"[dim]… {len(self._modified_files) - len(shown)} more[/]")
        for fp in shown:
            if fp.startswith("[deleted]"):
                lines.append(f"[bold #ff5555]✗[/] {escape(short_path(fp[9:].strip(), workdir))}")
                continue
            path = short_path(fp, workdir)
            added, removed = self._line_counts.get(path, (0, 0))
            count = f"  [#22c55e]+{added}[/] [#ff5555]−{removed}[/]" if added or removed else ""
            lines.append(f"[#22c55e]✓[/] {escape(path)}{count}")
        self.query_one("#sb_files", Static).update("\n".join(lines) if lines else "None")
        refresh(self)

    @on(TaskReceiptEvent)
    async def handle_task_receipt(self: AgentAppProtocol, event) -> None:
        """Render the terminal receipt while rejecting stale events from prior tasks."""
        seq = int(getattr(event, "run_seq", 0) or 0)
        latest = int(getattr(self, "_latest_receipt_seq", 0) or 0)
        if seq > 0 and seq < latest:
            logger.debug(
                f"Ignoring stale TaskReceiptEvent (run_seq={seq} < latest={latest})"
            )
            return
        if seq >= latest:
            self._latest_receipt_seq = seq
        receipt = dict(getattr(event, "receipt", {}) or {})
        if receipt.get("outcome") in {"blocked", "cancelled", "recovery-required"}:
            self._finalize_stream(detach=True)
        self._latest_receipt = receipt
        learn_from_the_run(self, receipt)
        if receipt.get("settlement"):
            self.query_one("#sb_status", Static).update(f"Settlement: {escape(settlement_words(receipt['settlement']))}")

        words = end_words(self, float((receipt.get("timings") or {}).get("total_ms") or 0) / 1000)
        if went_quietly(receipt):
            line, self._end_line = self._end_line, None
            if line is None:
                await self._mount_chat_widget(Static(words, classes="end_line task_receipt_card", markup=False))
            else:  # the line with the copy links, under the answer
                line[0].update(f"{escape(words)}    {line[1]}")
                line[0].add_class("task_receipt_card")
            return
        workdir = str(getattr(self._bridge, "working_dir", "") or "")
        card = TaskReceiptCard({**receipt, "files": [short_path(name, workdir) for name in receipt.get("files") or []]}, words)
        await self._mount_chat_widget(card)

    # ── File modification ─────────────────────────────────────────────────

    @on(FileModifiedEvent)
    async def handle_file_modified(self: AgentAppProtocol, event) -> None:
        logger.info(f"File modified: {event.file_path}")
        if event.file_path and event.file_path not in self._modified_files:
            self._modified_files.append(event.file_path)
        try:
            self._show_modified_files()
        except Exception:
            pass
        if event.diff:
            existing = [
                w
                for w in self.query(SideBySideDiff)
                if getattr(w, "_path", None) == event.file_path
            ]
            if not existing:
                from .components import AgentArtifact

                artifact = AgentArtifact(
                    content=event.diff, title=event.file_path, kind="diff"
                )
                await self._mount_chat_widget(artifact)

    # ── Task escalation ───────────────────────────────────────────────────

    @on(TaskEscalatedEvent)
    async def handle_task_escalated(self: AgentAppProtocol, event) -> None:
        logger.warning(f"Task escalated: {event.task_id} - {event.reason}")
        widget = Static(
            f"[bold #ff5555]Escalation:[/] Task {escape(str(event.task_id))} — {escape(str(event.reason))} (retry {event.retry_count})",
            classes="error_msg",
            markup=True,
        )
        await self._mount_chat_widget(widget)

    # ── Context compaction/degradation ────────────────────────────────────

    @on(ContextCompactedEvent)
    async def handle_context_compacted(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_context_compacted(event)

    @on(ContextDegradedEvent)
    async def handle_context_degraded(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_context_degraded(event)

    # ── Retry events ──────────────────────────────────────────────────────

    @on(RetryAttemptEvent)
    async def handle_retry_attempt(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_retry_attempt(event)

    @on(RetrySucceededEvent)
    async def handle_retry_succeeded(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_retry_succeeded(event)

    @on(RetryFailedEvent)
    async def handle_retry_failed(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_retry_failed(event)

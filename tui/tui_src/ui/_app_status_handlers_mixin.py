"""AppStatusHandlersMixin — token, context, provider, notification handlers.

Extracted from ``tui/src/ui/app.py`` (lines 1613–1822) to reduce AgentApp
to a ≤400-line core.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, ClassVar, cast

from rich.markup import escape
from textual import on, work
from textual.binding import Binding, BindingType
from textual.widgets import Label, Static

from .bus import (
    ContextCompactedEvent,
    ContextDegradedEvent,
    FileModifiedEvent,
    GitBranchEvent,
    NotificationEvent,
    OrchestratorReadyEvent,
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
from .components.try_view import open_the_last_try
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


class ProjectSetupBindingsMixin:
    """S8 item 1: the F6 key of the project setup, kept out of ``app.py``.

    ``app.py`` sits at its 800-line ceiling and review/night edits the same
    bindings list there (Ctrl+T is turbo now), so the new key is declared
    here and ``app.py`` joins it onto its own list: the inventory reads
    ``AgentApp.BINDINGS`` and still sees it.  F6 is the setup surface's key;
    Ctrl+T is left to turbo."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("f6", "open_profile_settings", "profile", priority=True),
    ]


def _project_notice_text(result: Any, note: str) -> str:
    """S8 items 1 and 3: the one line above the input — what the harness
    found for this project and what now counts.  Empty when there is
    nothing to say: the review is off, detection failed, or the entry
    already stood and nothing new was found."""
    if not isinstance(result, dict) or not note:
        return ""
    if result.get("first_open"):
        return f"{note}  F6 changes it."
    new = [str(name) for name in (result.get("new") or [])]
    if new:
        # Item 3: a stricter part appeared; the points were added by themselves.
        required = ", ".join(str(name) for name in (result.get("required") or []))
        return f"Found a stricter part ({', '.join(new)}) — its points are added: {required}.  F6 changes it."
    return ""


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
        # S8 item 1: the one line above the input — what the harness found
        # for this project and what now counts.  The line is reserved from the
        # start (an empty row) so the input below it never jumps when the text
        # arrives; Enter on the empty input keeps it, the first message ends it.
        notice = Static("", id="project_notice", markup=False)
        self.mount(notice, before="#user_input")
        show_mcp_servers(self)
        refresh(self)
        show_branch(self)

    @on(OrchestratorReadyEvent)
    def _handle_orchestrator_ready_for_setup(self: AgentAppProtocol, event: OrchestratorReadyEvent) -> None:
        """S8 item 1: the workspace is ready — look for the project's
        profile(s) in the background; the line never delays the first answer."""
        self._pending_setup = None  # S8 item 2: nothing is held yet
        from ._bridge_security import BridgeSecurityMixin

        try:
            BridgeSecurityMixin.show_settings_notices(lambda words: self.post_message(NotificationEvent("warning", words)))
        except Exception:
            pass  # mock mode has no settings file
        self._start_project_detection(str(getattr(event, "working_dir", "") or "."))

    @work(thread=True, group="project_setup", exclusive=True)
    def _start_project_detection(self: AgentAppProtocol, workdir: str) -> None:
        """S8 items 1 and 3: find the profile(s) of this project — the
        backend bounds the walk at two seconds and two hundred files."""
        from ._bridge_security import BridgeSecurityMixin

        try:
            payload = BridgeSecurityMixin.project_setup_notice(workdir or ".")
        except Exception:
            payload = None
        result = payload.get("result") if isinstance(payload, dict) else {}
        note = str(payload.get("note") or "") if isinstance(payload, dict) else ""
        text = _project_notice_text(result, note)
        try:
            self.call_from_thread(self._project_detection_finished, text)
        except Exception:
            pass

    def _project_detection_finished(self: AgentAppProtocol, text: str) -> None:
        """S8 item 2: the walk is done — the entry it stored can be read, so
        the empty-folder questions may ask; the line shows unless the first
        message already ended it."""
        self._project_detection_done = True
        if text:
            self._show_project_notice(text)

    def _show_project_notice(self: AgentAppProtocol, text: str) -> None:
        """Show the one line above the input — unless the first message already ended it."""
        if getattr(self, "_project_notice_dismissed", False):
            return
        try:
            line = self.query_one("#project_notice", Static)
        except Exception:
            return
        line.update(text)
        line.display = True

    def _dismiss_project_notice(self: AgentAppProtocol) -> None:
        """S8 item 1: the first message ended the line; it does not come back."""
        self._project_notice_dismissed = True
        try:
            self.query_one("#project_notice", Static).display = False
        except Exception:
            pass

    def action_open_profile_settings(self: AgentAppProtocol) -> None:
        """S8 item 1: F6 changes the profile — the settings screen opens at
        the security section of this project."""
        try:
            from .features.settings.screen import SettingsScreen

            wdir = getattr(getattr(self, "_bridge", None), "working_dir", None)
            self.push_screen(SettingsScreen(self._settings, working_dir=wdir, focus_security=True))
        except Exception as exc:
            self.notify(f"Could not open settings: {exc}", severity="error")

    # ── S8 item 2: an empty folder asks before its first task ─────────────

    def _maybe_ask_project_setup(self: AgentAppProtocol, raw_val: str, val: str) -> bool:
        """S8 item 2: an empty folder asks what the project is before its
        first task — at most three questions with buttons, Esc skips them,
        and what the task says already is not asked.  True when the task is
        held and the questions are on the bar."""
        if not getattr(self, "_project_detection_done", False):
            return False  # the walk stores the entry the questions read
        if getattr(self, "_pending_setup", None) is not None:
            self.notify("Answer the setup questions first", severity="warning")
            return True
        # S8 review point 2 (owner): the questions ask only before the first
        # message of a new conversation — not after an answer of the model,
        # not for a picked option, not in a resumed session.
        if getattr(self, "_answer_count", 0) > 0:
            return False
        if getattr(self, "_conversation_started", False):
            return False
        from ._bridge_security import BridgeSecurityMixin

        wdir = str(getattr(self._bridge, "working_dir", None) or ".")
        try:
            questions, pre = BridgeSecurityMixin.project_setup_questions(wdir, raw_val)
        except Exception:
            return False
        if not questions:
            if pre:
                # The task says everything: store it, ask nothing.
                try:
                    BridgeSecurityMixin.project_setup_apply(wdir, {}, pre)
                except Exception:
                    pass
            return False
        self._pending_setup = {
            "task": val,
            "wdir": wdir,
            "pre": pre,
            "answers": {},
            "total": len(questions),
            "done": 0,
        }
        try:
            from .components import PendingQuestion, QuestionPromptBar

            bar = self.query_one("#question_bar", QuestionPromptBar)
            for one in questions:
                bar.enqueue(
                    PendingQuestion(
                        request_id=f"setup:{one['key']}",
                        question=str(one["question"]),
                        choices=[str(label) for label in one["choices"]],
                    )
                )
            try:
                from textual.widgets import Input

                bar.query_one("#question_bar_input", Input).focus()
            except Exception:
                bar.focus()
        except Exception:
            self._pending_setup = None
            return False
        return True

    async def _handle_setup_answered(self: AgentAppProtocol, event: Any) -> None:
        """S8 item 2: an answer to a setup question; Esc skips the questions
        and the task goes on with the safe setting.  A second Esc inside the
        first one's shadow means the user is out: the task stops and nothing
        is stored.  A slash command typed on the bar runs as a command — the
        question stands."""
        pending = getattr(self, "_pending_setup", None)
        if pending is None:
            return
        if event.cancelled:
            if pending.get("cancelled"):
                self._abort_project_setup(pending)
                return
            pending["cancelled"] = True
            from .components.chat_input import ESC_DOUBLE_TAP_MS

            pending["esc_timer"] = self.set_interval(
                ESC_DOUBLE_TAP_MS / 1000.0, self._setup_esc_window_done, repeat=1
            )
            return
        answer = str(event.answer)
        if answer.strip().startswith("/"):
            self._requeue_setup_question(event)
            self._run_slash_line(answer.strip())
            return
        key = str(event.request_id).removeprefix("setup:")
        pending["answers"][key] = answer
        pending["done"] += 1
        if pending["done"] >= pending["total"]:
            self._finish_project_setup(pending, skipped=False)

    def _setup_esc_window_done(self: AgentAppProtocol) -> None:
        """S8 item 2: the first Esc's shadow passed without a second one —
        the questions are skipped and the held task goes on, once."""
        pending = getattr(self, "_pending_setup", None)
        if pending is None:
            return  # a second Esc ended the setup; nothing is stored
        if pending.get("cancelled"):
            self._finish_project_setup(pending, skipped=True)

    def _abort_project_setup(self: AgentAppProtocol, pending: dict) -> None:
        """S8 item 2: a second Esc inside the first one's shadow — the task
        stops, nothing is stored, and the task text is back in the input."""
        self._pending_setup = None
        try:
            timer = pending.get("esc_timer")
            if timer is not None:
                timer.stop()
        except Exception:
            pass
        try:
            from .components import QuestionPromptBar

            self.query_one("#question_bar", QuestionPromptBar).discard("setup:")
        except Exception:
            pass
        try:
            area = self.query_one("#user_input")
            area.text = str(pending.get("task") or "")
            area.focus()
        except Exception:
            pass
        self.notify("Setup skipped — nothing was stored; the task is in the input.")

    def _requeue_setup_question(self: AgentAppProtocol, event: Any) -> None:
        """The setup question goes back in front: a command typed on the bar
        is not an answer to it."""
        try:
            from .components import PendingQuestion, QuestionPromptBar

            bar = self.query_one("#question_bar", QuestionPromptBar)
            bar.push_front(
                PendingQuestion(
                    request_id=str(event.request_id),
                    question=str(getattr(event, "question", "") or ""),
                    choices=[str(one) for one in (getattr(event, "choices", None) or [])],
                )
            )
        except Exception:
            pass

    def _run_slash_line(self: AgentAppProtocol, typed: str) -> None:
        """Run a slash command typed on the question bar exactly as one
        typed in the main input: it is a command, not an answer."""
        from .events import SlashCommand

        parts = typed[1:].split(" ", 1)
        cmd = parts[0]
        args = parts[1] if len(parts) > 1 else ""
        self.post_message(SlashCommand(command=cmd, args=args))

    def _finish_project_setup(self: AgentAppProtocol, pending: dict, *, skipped: bool) -> None:
        """S8 item 2: the questions are resolved — store the answers and send
        the held first task.  When skipped, answers already given are stored
        too (points are never lost); with nothing answered, the skip marker
        stands and the safe setting applies."""
        from ._bridge_security import BridgeSecurityMixin

        answers = pending.get("answers") or {}
        pre = pending.get("pre") or {}
        try:
            if skipped and not (answers or pre):
                BridgeSecurityMixin.project_setup_skip(pending["wdir"])
            else:
                BridgeSecurityMixin.project_setup_apply(pending["wdir"], answers, pre)
        except Exception:
            pass
        try:
            from .components import QuestionPromptBar

            self.query_one("#question_bar", QuestionPromptBar).discard("setup:")
        except Exception:
            pass
        self._pending_setup = None
        try:
            self.query_one("#user_input").focus()
        except Exception:
            pass
        if getattr(self, "_shutdown_completion", None) is not None:
            return  # the program is closing; the held task does not start again
        self._run_clock(True)
        self._last_task_text = pending["task"]
        self._conversation_started = True  # S8 review point 2: the conversation begins
        sent = self._bridge.send_prompt(pending["task"])
        if not sent:
            self._run_clock(False)
            self.notify("Agent already running", severity="warning")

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
        if receipt.get("outcome") != "success":
            open_the_last_try(self.query_one("#chat_log").children)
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

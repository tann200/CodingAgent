"""AppMessageHandlersMixin — streaming, message display, and chat-input handlers.

Extracted from ``tui/src/ui/app.py`` (lines 866–1001, 1826–1911) to reduce
AgentApp to a ≤400-line core.
"""

from __future__ import annotations

from rich.markup import escape
from textual import on
from textual.widgets import Label, Static

from .bus import (
    AgentFinalResponse,
    AgentRunningEvent,
    DisplayReasoning,
    DoomLoopEvent,
    GoesOnEvent,
    McpServerStatusEvent,
    MessagesTakenEvent,
    ModelRoutingEvent,
    StepFinishEvent,
    StepStartEvent,
    StreamingThinkingUpdate,
    StreamChunkEvent,
    ToolPermissionEvent,
    UsageTurnSummaryEvent,
    WorkerError,
)
from .components import ChatTextArea
from .components.pasted import PastedTexts
from .components.try_view import TryView
from .events import AgentInterrupt, SlashCommand, ToolPermissionApproved
from .logging import get_logger

from ._app_protocol import AgentAppProtocol
from .calm_view import refresh, show_mcp_servers, topic_of

logger = get_logger("app_msghandlers")


def _short(text: str) -> str:
    return text if len(text) <= 200 else text[:200] + f"… ({len(text)} chars)"


class AppMessageHandlersMixin(AgentAppProtocol):
    """Streaming output, agent-running gating, message queuing, and text-input handlers.

    Expects the host class to expose:
    - ``self.agent_running`` (reactive bool)
    - ``self._queued_messages`` (deque[str])
    - ``self._queued_message`` (str | None)
    - ``self._queued_widget`` (Static | None)
    - ``self._bridge`` (AgentBridge)
    - ``self._settings`` (SettingsStore)
    - ``self._last_task_text`` (str)
    - ``self._palette_active``, ``self._palette_matches`` (list)
    - ``self._allow_always_tools`` (set[str])
    - ``self._pending_perm_count`` (int)
    - ``self._update_status_bar``, ``self._update_perm_badge``
    - ``self._at_picker_hide``, ``self._expand_at_tokens``
    - ``self._mount_chat_widget``, ``self._prune_chat_log``
    - ``self._chat_handle_stream_chunk``, ``self._chat_handle_thinking_update``
    - ``self._chat_handle_reasoning``, ``self._chat_handle_final_response``
    - ``self._chat_handle_error``, ``self._chat_handle_usage_turn_summary``
    - ``self._chat_handle_doom_loop``, ``self._chat_handle_session_health``
    - ``self._chat_handle_text_changed``
    - ``self._finalize_stream``
    - ``self._update_mcp_status_chip`` — from StatusBarMixin
    - ``self.query_one``, ``self.call_later``, ``self.notify``, ``self.post_message``
    """

    # ── Agent running gate ────────────────────────────────────────────────

    @on(AgentRunningEvent)
    def handle_agent_running(self: AgentAppProtocol, event) -> None:
        self.agent_running = event.running
        if event.running:
            # A new run starts: allow a fresh stream widget to be created.
            self._stream_finalized = False
            if not getattr(event, "command", False):
                self._mark_the_turn()
        self._update_status_bar()
        try:
            inp = self.query_one("#user_input")
            if event.running:
                inp.add_class("input_locked")
            else:
                inp.remove_class("input_locked")
        except Exception:
            pass

        if not event.running:
            self._run_clock(False)
            if self._pending_perm_count:
                from .components import ApprovalBar

                bar = self.query_one("#approval_bar", ApprovalBar)
                while bar.active_item is not None:
                    item = bar.active_item
                    bar.remove_by_tid(item.safe_tid, kind=item.kind)
                self._update_perm_badge(-self._pending_perm_count)
            self._take_over_what_is_left(event.left, event.stopped)
            if self._queued_messages and not event.stopped:
                self.call_later(self._drain_message_queue)

    @on(GoesOnEvent)
    def handle_goes_on(self: AgentAppProtocol, event) -> None:
        """TUI-30: what a check sent back is one line; only the last answer stays whole."""
        view = getattr(self, "_active_stream_view", None)
        self._end_stream_part()
        self._active_stream_view = None
        self._stream_finalized = False
        text = str(getattr(view, "_raw", "") or "")
        if view is not None:
            view.remove()
        self._sched_chat_widget(TryView(text, event.reason))

    # ── Messages sent while the agent works (TUI-29) ──────────────────────

    @on(MessagesTakenEvent)
    def handle_messages_taken(self: AgentAppProtocol, event) -> None:
        self._no_longer_waiting(event.texts)

    def _no_longer_waiting(self: AgentAppProtocol, texts: tuple[str, ...], remove: bool = False) -> None:
        for text in texts:
            for row in self.query(".waiting_msg"):
                if getattr(row, "waiting_text", None) == text:
                    row.remove_class("waiting_msg")
                    if remove:
                        row.remove()
                    else:
                        row.update(escape(getattr(row, "shown_text", _short(text))))
                    break

    def _take_over_what_is_left(self: AgentAppProtocol, left: tuple[str, ...], stopped: bool) -> None:
        """The run ended before the model got these: they are the next prompt.
        After a stop nothing starts by itself; they go back into the box."""
        if not left:
            return
        words = "\n\n".join(left)
        waiting = list(self.query(".waiting_msg"))
        self._next_turn_row = waiting[0] if waiting and not stopped else None
        self._no_longer_waiting(left, remove=stopped)
        if not stopped:
            self._queued_messages.appendleft(words)
            return
        box = self.query_one("#user_input", ChatTextArea)
        box.load_text(f"{words}\n\n{box.text}" if box.text.strip() else words)
        box.move_cursor(box.document.end)
        self.notify("Your message was not sent. It is back in the box.")

    def _run_typed_command(self: AgentAppProtocol, typed: str) -> None:
        """``!npm test``: the command runs here, and the model reads its output with the next message."""
        if self.agent_running or not self._bridge.run_command(typed[1:].strip()):
            box = self.query_one("#user_input", ChatTextArea)
            box.load_text(typed)
            box.move_cursor(box.document.end)
            self.notify("Something is still running. Wait for it, or stop it with Esc twice.", severity="warning")
            return
        self._bridge.update_prompt_history(typed)
        self.query_one("#user_input", ChatTextArea)._prompt_history = self._bridge.load_prompt_history()
        self._run_clock(True)

    def _drain_message_queue(self: AgentAppProtocol) -> None:
        # TASK-37: Dispatch strictly ONE queued message at a time and wait for
        # AgentRunningEvent(running=False) before popping the next.
        if self._queued_messages and not self.agent_running:
            msg = self._queued_messages.popleft()
            self._update_queue_display()
            self.agent_running = True
            logger.info("Draining queued message")
            self._bridge.send_prompt(msg)

    # ── Model routing ─────────────────────────────────────────────────────

    @on(ModelRoutingEvent)
    def handle_model_routing(self: AgentAppProtocol, event) -> None:
        logger.info(f"Model routing: {event.provider} / {event.model}")
        try:
            sb_prov = self.query_one("#sb_provider", Static)
            existing = str(sb_prov.render())
            if not existing.startswith(f"{event.provider}:"):
                sb_prov.update(f"{event.provider}: configured")
            self.query_one("#sb_model_info", Static).update(event.model)
            banner = self.query_one("#provider_banner", Static)
            banner.update(f"  {event.provider}  ·  {event.model}")
            refresh(self)
        except Exception:
            pass

        # SPEC-P3.3: Dynamically scale token budget limit in sidebar for the model in use
        ctx = getattr(event, "context_window", None)
        if not ctx and getattr(event, "model", None) and event.model != getattr(self, "_sized_model", None):
            try:
                ctx, self._context_source = self._bridge.context_in_use(str(event.provider or ""), str(event.model))
            except Exception:
                pass
        if ctx and ctx > 0:
            try:
                self.context_window = int(ctx)
            except Exception:
                pass

    # ── Streaming display — thin delegates to ChatDisplayMixin ────────────

    @on(StreamChunkEvent)
    def handle_stream_chunk(self: AgentAppProtocol, event) -> None:
        self._chat_handle_stream_chunk(event)

    @on(StreamingThinkingUpdate)
    def handle_thinking_update(self: AgentAppProtocol, event) -> None:
        self._chat_handle_thinking_update(event)

    @on(DisplayReasoning)
    async def handle_reasoning(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_reasoning(event)

    @on(AgentFinalResponse)
    async def handle_final_response(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_final_response(event)

    @on(WorkerError)
    async def handle_error(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_error(event)

    # ── Step boundary events ──────────────────────────────────────────────

    @on(StepStartEvent)
    def handle_step_start(self: AgentAppProtocol, event) -> None:
        label = f"⟳ {event.tool}"
        if event.step and event.total:
            label = f"⟳ {event.tool} [{event.step}/{event.total}]"
        try:
            self.query_one("#sb_tool_activity", Static).update(label)
        except Exception:
            pass

    @on(StepFinishEvent)
    def handle_step_finish(self: AgentAppProtocol, event) -> None:
        icon = "✓" if event.ok else "✗"
        elapsed = f" {event.elapsed_ms}ms" if event.elapsed_ms is not None else ""
        label = f"{icon} {event.tool}{elapsed}"
        try:
            self.query_one("#sb_tool_activity", Static).update(label)
        except Exception:
            pass

    # ── MCP server status chip ─────────────────────────────────────────────

    @on(McpServerStatusEvent)
    def handle_mcp_status(self: AgentAppProtocol, event) -> None:
        self._update_mcp_status_chip(event.running, event.count, event.has_error)
        show_mcp_servers(self, event.running)

    # ── Tool permission gate ───────────────────────────────────────────────

    @on(ToolPermissionEvent)
    async def handle_tool_permission(self: AgentAppProtocol, event) -> None:
        logger.warning(f"Tool permission required: {event.tool}  id={event.tool_id}")
        from ._app_tool_handlers_mixin import AppToolHandlersMixin
        from ._bridge_approvals import covers
        from .tool_formatting import whole_args

        raw_tid = str(event.tool_id)
        safe_tid = AppToolHandlersMixin._safe_dom_id(raw_tid)
        from .components import ApprovalBar, PendingApproval

        bar = self.query_one("#approval_bar", ApprovalBar)
        if bar.find("tool", safe_tid) is not None:
            return
        session_id = self._bridge.current_session_id()
        digest = str(event.action_digest or "")
        session_covers = tuple(covers(str(event.tool), event.args or {}))
        allow_always = bool(str(event.tool).strip())
        if not session_covers and event.tool in self._allow_always_tools:
            logger.info(f"Auto-approving {event.tool} (allow-always)")
            self._bridge.publish(
                "tool.permission_granted",
                {
                    "tool_id": raw_tid,
                    "session_id": session_id,
                    "action_digest": digest,
                },
            )
            self.post_message(ToolPermissionApproved(tool_id=raw_tid))
            return
        self._update_perm_badge(+1)

        # The question stands in one place, above the message box; the answer becomes a line of the conversation.
        bar.enqueue(PendingApproval(
            kind="tool", safe_tid=safe_tid, raw_tid=raw_tid, tool_name=str(event.tool),
            summary=whole_args(event.args), allow_always=allow_always, session_id=session_id, action_digest=digest,
            covers=session_covers, args=dict(event.args or {}),
        ))

    # ── Per-turn usage summary / doom loop ────────────────────────────────

    @on(UsageTurnSummaryEvent)
    def handle_usage_turn_summary(self: AgentAppProtocol, event) -> None:
        if event.cost_usd > 0:  # a local model costs nothing; the sidebar shows the tokens
            self._chat_handle_usage_turn_summary(event)
        try:
            in_tok = int(getattr(event, "input_tokens", 0) or 0)
            out_tok = int(getattr(event, "output_tokens", 0) or 0)
            cost_delta = float(getattr(event, "cost_usd", 0.0) or 0.0)
            self._session_input_tokens = int(getattr(self, "_session_input_tokens", 0) or 0) + in_tok
            self._session_output_tokens = int(getattr(self, "_session_output_tokens", 0) or 0) + out_tok
            self._session_cost = float(getattr(self, "_session_cost", 0.0) or 0.0) + cost_delta
            self.query_one("#sb_context", Static).update(
                f"In: {self._session_input_tokens:,} | Out: {self._session_output_tokens:,}"
            )
            self.query_one("#sb_cost", Static).update(f"Est. cost: ${self._session_cost:.4f}")
            refresh(self)
        except Exception:
            pass

    @on(DoomLoopEvent)
    async def handle_doom_loop(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_doom_loop(event)

    # ── Input handling: ChatTextArea ──────────────────────────────────────

    @on(ChatTextArea.Submitted)
    async def on_chat_text_area_submitted(self: AgentAppProtocol, event) -> None:
        if self._bridge.startup_error:
            return
        raw_val = event.text.strip()
        if not raw_val:
            return

        pasted = event.text_area.pasted
        event.text_area.pasted = PastedTexts()
        whole = pasted.whole(raw_val)  # raw_val has marks in place of long pasted texts
        event.text_area.clear()
        event.text_area.history_index = -1
        self._palette_active = False
        self._palette_matches: list[str] = []
        self._at_picker_hide()
        self._drop_reply_options()
        self._dismiss_project_notice()  # S8 item 1: the first message ends the line

        if raw_val.startswith("/"):
            parts = whole[1:].split(" ", 1)
            # Dispatch normalizes known names; unknown commands are literal prompts.
            cmd = parts[0]
            args = parts[1] if len(parts) > 1 else ""
            self.post_message(SlashCommand(command=cmd, args=args))
            return

        if raw_val.startswith("!") and raw_val[1:].strip():
            self._run_typed_command(whole)
            return

        if self.agent_running:
            words = pasted.whole(self._expand_at_tokens(raw_val))  # an @ in a pasted text is no file
            row = Static(
                f"{escape(_short(raw_val))}  [bold #a78bfa reverse] waits [/]",
                classes="user_msg waiting_msg",
                markup=True,
            )
            row.waiting_text = words  # type: ignore[attr-defined]
            row.shown_text = _short(raw_val)  # type: ignore[attr-defined]
            row.typed_text = whole  # type: ignore[attr-defined]
            await self._mount_chat_widget(row)
            if self._bridge.send_prompt(words):  # the run ended just now: this is a new one
                self._no_longer_waiting((words,))
            return

        val = pasted.whole(self._expand_at_tokens(raw_val))
        if said := self._bridge.take_command_outputs():
            val = f"{val}\n\n{said}"

        display_val = _short(raw_val)
        logger.info(f"User prompt submitted ({len(val)} chars)")

        self._bridge.update_prompt_history(whole)
        try:
            inp = self.query_one("#user_input")
            inp._prompt_history = self._bridge.load_prompt_history()
        except Exception:
            pass

        task_text = val[:80] + ("…" if len(val) > 80 else "")
        try:
            self.query_one("#sb_task_status", Static).update(escape(task_text))
        except Exception:
            pass

        widget = Label(
            f"{escape(display_val)}", classes="user_msg", markup=True
        )
        widget.typed_text = whole  # type: ignore[attr-defined]
        await self._mount_chat_widget(widget)
        self._topic, self._end_line = self._topic or topic_of(raw_val), None
        refresh(self)

        # S8 item 2: an empty folder asks what the project is before the
        # first task; the task is held until the questions are resolved.
        if self._maybe_ask_project_setup(raw_val, val):
            return

        self._run_clock(True)

        self._last_task_text = val
        self._conversation_started = True  # S8 review point 2: the conversation begins
        sent = self._bridge.send_prompt(val)
        if not sent:
            self._run_clock(False)
            self.notify("Agent already running", severity="warning")

    @on(ChatTextArea.TextChanged)
    def on_chat_text_area_changed(self: AgentAppProtocol, event) -> None:
        self._chat_handle_text_changed(event)

    # ── Interrupt signal from ChatTextArea double-Esc ─────────────────────

    @on(ChatTextArea.InterruptSignal)
    def handle_interrupt(self: AgentAppProtocol, event) -> None:
        logger.warning("Double-Esc interrupt signal received")
        self._bridge.force_interrupt()
        self._finalize_stream(detach=True)
        self.notify("Agent interrupted", severity="warning")
        self.post_message(AgentInterrupt())

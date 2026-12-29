"""AppToolHandlersMixin — tool-call, subagent, diff, plan, and approval-button handlers.

Extracted from ``tui/src/ui/app.py`` (lines 1006–1609) to reduce AgentApp
to a ≤400-line core.
"""

from __future__ import annotations


from rich.markup import escape
from textual import on
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Input, Static
from textual.widget import Widget

from .bus import (
    AskUserEvent,
    BashApprovalEvent,
    DiffPreviewEvent,
    PlanProgressEvent,
    PlanRequestedEvent,
    ToolCallErrorEvent,
    ToolCallFinishEvent,
    ToolCallStartEvent,
)
from .components import ApprovalBar, PendingApproval, PendingQuestion, QuestionPromptBar, SideBySideDiff
from .events import (
    BashApproved,
    BashDenied,
    PlanApproved,
    PlanRejected,
    ToolPermissionApproved,
    ToolPermissionDenied,
)
from .logging import get_logger

from ._app_protocol import AgentAppProtocol

logger = get_logger("tool_handlers")

from .tool_formatting import (
    TOOL_ICONS as _TOOL_ICONS,
    fmt_args as _fmt_args,
    plan_bar as _plan_bar,
    render_question_block as _render_question_block,
    safe_dom_id as _safe_dom_id,
)
from .tool_view import base_name, command_lines, command_state, short_path, tasks_of, title_of, view_of
from .approval_ui import approval_button_id_for_item, is_handled_approval_button_id, parse_approval_button

class AppToolHandlersMixin(AgentAppProtocol):
    """Tool-call, subagent, diff, plan, and button-handler mixin.

    Expects the host class to expose:
    - ``self._tool_widgets``, ``self._tool_args`` (dicts)
    - ``self._subagent_widgets`` (dict[str, SubagentProgress])
    - ``self._allow_always_tools`` (set[str])
    - ``self._tool_call_count`` (int)
    - ``self._pending_perm_count`` (int)
    - ``self._bridge`` (AgentBridge)
    - ``self.query_one``, ``self.call_later``, ``self.notify``, ``self._update_perm_badge``
    - ``self._sched_chat_widget``, ``self._mount_chat_widget``, ``self._prune_chat_log``
    - ``self._get_sessions_dir()`` — from AppSessionMixin
    - ``self._chat_handle_plan_requested`` — from ChatDisplayMixin
    """

    # ── Tool call 3-beat lifecycle (§6.1) ─────────────────────────────────

    @on(ToolCallStartEvent)
    def handle_tool_start(self: AgentAppProtocol, event) -> None:
        logger.info(f"Tool start: {event.tool_name}  id={event.tool_id}")
        self._tool_call_count += 1
        self._active_thinking = None  # the next thought is a new one
        self._end_stream_part()
        icon = _TOOL_ICONS.get(base_name(event.tool_name), "⠿")

        if event.tool_id:
            self._tool_args[event.tool_id] = event.tool_args

        if event.tool_name.lower() in ("bash", "run_bash"):
            cmd = event.tool_args.get("command", "")
            desc = event.tool_args.get("description", "")
            header = f"# {desc}" if desc else f"# {event.tool_name}"
            cmd_line = f"$ {cmd[:120]}{'…' if len(cmd) > 120 else ''}" if cmd else ""
            label = header + (f"\n{cmd_line}" if cmd_line else "")
        else:
            title = title_of(event.tool_name, event.tool_args, self._workdir_text())
            label = f"{icon} {title or event.tool_name + '  ' + _fmt_args(event.tool_args)}".rstrip()
        self._now_doing = label.splitlines()[-1].lstrip("# ")[:60]

        widget = Static(
            f"[bold #facc15]{escape(label)}[/]",
            classes="tool_msg tool_inprogress",
            markup=True,
        )
        if event.tool_id:
            self._tool_widgets[event.tool_id] = widget
        try:
            self.query_one("#sb_tool_activity", Static).update(
                escape(self._now_doing)
            )
            self.query_one("#sb_tool_count", Static).update(str(self._tool_call_count))
        except Exception:
            pass
        self._sched_chat_widget(widget)

    def _workdir_text(self: AgentAppProtocol) -> str:
        return str(getattr(self._bridge, "working_dir", "") or "")

    @on(ToolCallFinishEvent)
    def handle_tool_finish(self: AgentAppProtocol, event) -> None:
        logger.info(f"Tool finish: {event.tool_name}  ok={event.ok}")
        icon = _TOOL_ICONS.get(base_name(event.tool_name), "✓" if event.ok else "✗")
        ok_icon = "✓" if event.ok else "✗"
        color = "#22c55e" if event.ok else "#ff5555"
        result_lines = event.result_text.strip().splitlines()

        cached_args = self._tool_args.pop(event.tool_id, {}) if event.tool_id else {}
        data = getattr(event, "data", None)
        self._count_file_changes(data)

        tool_lower = event.tool_name.lower()
        tasks = tasks_of(event.tool_name, cached_args, data)
        if tasks is not None:
            self._show_tasks(tasks)
            done = sum(state == "done" for state, _ in tasks)
            row = f"[bold {color}]⚙ Tasks[/]  {done} of {len(tasks)} done" if tasks else f"[bold {color}]⚙ Tasks cleared[/]"
            if event.tool_id and event.tool_id in self._tool_widgets:
                self._tool_widgets.pop(event.tool_id).update(row)
                self.query_one("#sb_tool_activity", Static).update("✓ Tasks")
            else:
                self._sched_chat_widget(Static(row, classes="tool_msg", markup=True))
            return
        if tool_lower in ("todowrite", "manage_todo") and event.ok:
            try:
                import json

                raw_todo = json.loads(event.result_text)
                items = None
                if isinstance(raw_todo, list):
                    items = raw_todo
                elif isinstance(raw_todo, dict):
                    cand = raw_todo.get("steps") or raw_todo.get("todos") or raw_todo.get("items")
                    if isinstance(cand, list):
                        items = cand
                if isinstance(items, list):
                    from .components import TodoListWidget

                    widget = TodoListWidget()
                    widget.update_items(items)
                    if event.tool_id and event.tool_id in self._tool_widgets:
                        old_w = self._tool_widgets.pop(event.tool_id)
                        old_w.remove()
                    else:
                        self._sched_chat_widget(
                            Static(
                                "[bold #a78bfa]Todos updated[/]",
                                classes="tool_msg",
                                markup=True,
                            )
                        )
                    self._sched_chat_widget(widget)
                    try:
                        self.query_one("#sb_tool_activity", Static).update(
                            "⚙ todos updated"
                        )
                    except Exception:
                        pass
                    return
            except Exception:
                pass

        if tool_lower in ("question", "ask_user") and event.ok:
            finished_markup = _render_question_block(cached_args, event.result_text)
            if finished_markup:
                if event.tool_id and event.tool_id in self._tool_widgets:
                    w = self._tool_widgets.pop(event.tool_id)
                    self.call_later(
                        lambda widget=w, m=finished_markup: widget.update(m)
                    )
                else:
                    self._sched_chat_widget(
                        Static(finished_markup, classes="tool_msg", markup=True)
                    )
                try:
                    self.query_one("#sb_tool_activity", Static).update(
                        "→ question answered"
                    )
                except Exception:
                    pass
                return

        if tool_lower in ("bash", "run_bash"):
            command = cached_args.get("command", "")
            desc = cached_args.get("description", "")
            from .components import BashBlock

            block = BashBlock(command=command, description=desc, state=command_state(data, event.ok), tail=10)
            block.set_output(command_lines(data, event.result_text))
            if event.tool_id and event.tool_id in self._tool_widgets:
                old_w = self._tool_widgets.pop(event.tool_id)
                old_w.remove()
                self._sched_chat_widget(block)
            else:
                header = Static(
                    f"[bold #fbbf24]# {escape(desc or event.tool_name)}[/]",
                    classes="tool_msg",
                    markup=True,
                )
                self._sched_chat_widget(header)
                self._sched_chat_widget(block)
            try:
                self.query_one("#sb_tool_activity", Static).update(f"{ok_icon} {escape(self._now_doing)}")
            except Exception:
                pass
            self._now_doing = ""
            return

        if len(result_lines) > 60:
            extra = len(result_lines) - 60
            result_lines = result_lines[:60] + [f"… {extra} more lines"]
        result_display = "\n".join(result_lines)
        label = f"{icon} {event.tool_name}"
        view = view_of(event.tool_name, cached_args, data, event.result_text, self._workdir_text())
        if view is not None:
            label = f"{icon} {view.title}" + (f"  ({view.note})" if view.note else "")
            result_display = "\n".join(f"  {line}" for line in view.body)
            color = color if not view.body else "#ff5555"

        sep = "\n" if result_display else ""
        lbl_escaped = escape(label)
        r_escaped = escape(result_display)
        if event.tool_id and event.tool_id in self._tool_widgets:
            w = self._tool_widgets.pop(event.tool_id)
            self.call_later(
                lambda widget=w, col=color, r=r_escaped, lbl=lbl_escaped, s=sep: (
                    widget.update(f"[bold {col}]{lbl}[/]{s}{r}")
                )
            )
        else:
            widget = Static(
                f"[bold {color}]{lbl_escaped}[/]{sep}{r_escaped}",
                classes="tool_msg",
                markup=True,
            )
            self._sched_chat_widget(widget)

        try:
            self.query_one("#sb_tool_activity", Static).update(
                f"{ok_icon} {escape(self._now_doing)}"
            )
        except Exception:
            pass
        self._now_doing = ""

    @on(ToolCallErrorEvent)
    def handle_tool_error(self: AgentAppProtocol, event) -> None:
        logger.error(f"Tool error: {event.tool_name}  {event.error}")
        if event.tool_id and event.tool_id in self._tool_widgets:
            w = self._tool_widgets.pop(event.tool_id)
            self.call_later(
                lambda widget=w, n=event.tool_name, err=event.error: widget.update(
                    f"[bold #ff5555]✗ {escape(n)} failed:[/] {escape(str(err))}"
                )
            )
        else:
            widget = Static(
                f"[bold #ff5555]✗ {escape(event.tool_name)} failed:[/] {escape(str(event.error))}",
                classes="tool_msg error_msg",
                markup=True,
            )
            self._sched_chat_widget(widget)
        try:
            self.query_one("#sb_tool_activity", Static).update(f"✗ {event.tool_name}")
        except Exception:
            pass

    # ── Diff preview — side-by-side (§6.4, T_DIFF) ───────────────────────

    @on(DiffPreviewEvent)
    async def handle_diff_preview(self: AgentAppProtocol, event) -> None:
        logger.info(f"Diff preview: {event.path}")
        # Side by side needs room, else every line is cut off.
        use_inline = self._settings.get("diff_style", "side-by-side") == "inline" or self.size.width < 120
        requires_conf = bool(getattr(event, "requires_confirmation", False))
        if use_inline:
            from .components import InlineDiff

            widget: Widget = InlineDiff(
                path=event.path,
                diff=event.diff,
                is_new_file=event.is_new_file,
                requires_confirmation=requires_conf,
                preview_id=getattr(event, "preview_id", ""),
                truncated=bool(getattr(event, "truncated", False)),
                redacted=bool(getattr(event, "redacted", False)),
            )
        else:
            widget = SideBySideDiff(
                path=event.path,
                diff=event.diff,
                is_new_file=event.is_new_file,
                requires_confirmation=requires_conf,
                preview_id=getattr(event, "preview_id", ""),
                truncated=bool(getattr(event, "truncated", False)),
                redacted=bool(getattr(event, "redacted", False)),
            )
        widget._path = short_path(event.path, self._workdir_text()) if not requires_conf else event.path  # type: ignore[attr-defined]
        if requires_conf:
            await self._mount_chat_widget(widget)
        else:
            self._sched_chat_widget(widget)  # in line behind the row of its tool call

    @on(SideBySideDiff.Accepted)
    async def handle_diff_accepted(self: AgentAppProtocol, event) -> None:
        logger.info(f"Diff accepted: {event.path}")
        w = Static(
            f"[bold #22c55e]✓ Accepted:[/] {escape(event.path)}",
            classes="retry_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)
        try:
            if event.preview_id:
                self._bridge.confirm_file_preview(event.path, preview_id=event.preview_id)
            else:
                self._bridge.confirm_file_preview(event.path)
        except Exception:
            pass

    @on(SideBySideDiff.Rejected)
    async def handle_diff_rejected(self: AgentAppProtocol, event) -> None:
        logger.info(f"Diff rejected: {event.path}")
        w = Static(
            f"[bold #ff5555]✗ Rejected:[/] {escape(event.path)}",
            classes="retry_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)
        try:
            if event.preview_id:
                self._bridge.reject_file_preview(event.path, preview_id=event.preview_id)
            else:
                self._bridge.reject_file_preview(event.path)
        except Exception:
            pass

    # ── Interactive ask_user prompt bar ───────────────────────────────────

    @on(AskUserEvent)
    async def handle_ask_user(self: AgentAppProtocol, event: AskUserEvent) -> None:
        # SEC23-M7: pre-redact the question (model-echoable text) before it
        # reaches the log; fail closed if redaction is unavailable.
        # Boundary guard: resolve the redaction module through the
        # bridge-owned loader.
        try:
            from ._redaction_loader import redact_secrets

            logger.info("AskUserEvent received: %s", redact_secrets(event.question)[:80])
        except Exception:
            logger.info(
                "AskUserEvent received: [log message redacted: redaction unavailable]"
            )
        try:
            bar = self.query_one("#question_bar", QuestionPromptBar)
            bar.enqueue(
                PendingQuestion(
                    request_id=event.request_id,
                    question=event.question,
                    choices=event.choices,
                )
            )
            try:
                bar.query_one("#question_bar_input", Input).focus()
            except Exception:
                bar.focus()
        except Exception as exc:
            logger.warning("Failed to display QuestionPromptBar: %s", exc)
            self._bridge.submit_user_answer("", request_id=event.request_id, cancelled=True)

    @on(QuestionPromptBar.Answered)
    async def handle_question_answered(
        self: AgentAppProtocol, event: QuestionPromptBar.Answered
    ) -> None:
        if event.request_id.startswith("reply:"):
            # The model asked in plain text: the pick is the next message.
            if not event.cancelled:
                await self._send_reply_option(event.answer)
            self.query_one("#user_input").focus()
            return
        if event.cancelled:
            msg = Static("[dim]Question dismissed.[/]", classes="retry_msg", markup=True)
        else:
            msg = Static(
                f"[bold $accent]↳ Answer:[/] {escape(event.answer)}",
                classes="retry_msg",
                markup=True,
            )
        await self._mount_chat_widget(msg)
        try:
            self._bridge.submit_user_answer(
                event.answer,
                request_id=event.request_id,
                cancelled=event.cancelled,
            )
        except Exception:
            pass
        try:
            self.query_one("#user_input").focus()
        except Exception:
            pass

    # ── Plan progress (§12.3) ─────────────────────────────────────────────

    @on(PlanProgressEvent)
    def handle_plan_progress(self: AgentAppProtocol, event) -> None:
        bar = _plan_bar(event.step, event.total)
        try:
            self.query_one("#sb_plan_bar", Static).update(
                f"{bar}  {event.step} / {event.total}"
            )
            self.query_one("#sb_plan_desc", Static).update(event.description)
        except Exception:
            pass

    # ── Plan approval UI (§14.1) ──────────────────────────────────────────

    @on(PlanRequestedEvent)
    async def handle_plan_requested(self: AgentAppProtocol, event) -> None:
        await self._chat_handle_plan_requested(event)

    # ── Bash tier-3 approval gate (§16.1) ─────────────────────────────────

    def _get_perm_raw_ids(self: AgentAppProtocol) -> dict[str, str]:
        mapping = getattr(self, "_perm_raw_ids", None)
        if not isinstance(mapping, dict):
            mapping = {}
            self._perm_raw_ids = mapping  # type: ignore[attr-defined]
        return mapping

    @staticmethod
    def _safe_dom_id(raw_id: str) -> str:
        return _safe_dom_id(raw_id)

    @on(BashApprovalEvent)
    async def handle_bash_approval(self: AgentAppProtocol, event) -> None:
        raw_tid = str(event.tool_id)
        safe_tid = self._safe_dom_id(raw_tid)
        bar = self.query_one("#approval_bar", ApprovalBar)
        if bar.find("bash", safe_tid) is not None:
            return
        session_id = self._bridge.current_session_id()
        logger.warning("Bash tier-3 approval required")
        self._update_perm_badge(+1)
        chat_log = self.query_one("#chat_log", VerticalScroll)
        warn = Static(
            f"[bold #facc15]⚠ This command requires approval:[/]  {escape(event.command)}",
            classes="retry_msg",
            markup=True,
        )
        await chat_log.mount(warn)
        row = Horizontal(id=f"bash_approval_{safe_tid}", classes="approval_row")
        await chat_log.mount(row)
        await row.mount(Button("Allow", id=f"btn_bash_allow_{safe_tid}", variant="success"))
        await row.mount(Button("Deny", id=f"btn_bash_deny_{safe_tid}", variant="error"))
        chat_log.scroll_end(animate=False)
        self._prune_chat_log()
        bar.enqueue(PendingApproval(
            kind="bash", safe_tid=safe_tid, raw_tid=raw_tid, tool_name="bash",
            summary=str(event.command), allow_always=False, session_id=session_id,
            action_digest=str(event.action_digest or ""),
        ))

    @on(Button.Pressed)
    async def on_any_button(self: AgentAppProtocol, event) -> None:
        btn_id = event.button.id or ""
        if is_handled_approval_button_id(btn_id):
            event.stop()
        await self._dispatch_approval_button_id(btn_id)

    async def on_approval_bar_decision(self: AgentAppProtocol, event) -> None:
        """Handle keyboard/button decisions from the docked ApprovalBar."""
        item = event.item
        if event.decision == "always" and not item.allow_always:
            return
        await self._dispatch_approval_button_id(
            approval_button_id_for_item(item.kind, event.decision, item.safe_tid), expected=item
        )

    async def _dispatch_approval_button_id(
        self: AgentAppProtocol, btn_id: str, *, expected: PendingApproval | None = None
    ) -> None:
        parsed = parse_approval_button(btn_id)
        if parsed is None:
            return
        action, safe_tid = parsed
        if action.startswith(("tool_", "bash_")):
            kind = action.split("_", 1)[0]
            try:
                bar = self.query_one("#approval_bar", ApprovalBar)
                item = bar.find(kind, safe_tid)
            except Exception:
                return
            if item is None or (expected is not None and expected is not item):
                return
            if item.session_id != self._bridge.current_session_id():
                return
            if action == "tool_always" and not item.allow_always:
                return
            bar.remove_by_tid(safe_tid, kind)
            self._update_perm_badge(-1)
            tool_id = item.raw_tid
            session_id = item.session_id
            digest = item.action_digest

        if action == "approve_plan":
            self._bridge.approve_plan()
            try:
                self.query_one("#plan_approval").remove()
            except Exception:
                pass
            w = Static(
                "[bold #22c55e]✓ Plan approved[/]", classes="retry_msg", markup=True
            )
            await self._mount_chat_widget(w)
            self.post_message(PlanApproved())

        elif action == "reject_plan":
            self._bridge.reject_plan()
            try:
                self.query_one("#plan_approval").remove()
            except Exception:
                pass
            w = Static(
                "[bold #ff5555]✗ Plan rejected[/]", classes="retry_msg", markup=True
            )
            await self._mount_chat_widget(w)
            self.post_message(PlanRejected())

        elif action == "bash_allow":
            self._bridge.bash_approved(
                tool_id, session_id=session_id, action_digest=digest,
            )
            try:
                self.query_one(f"#bash_approval_{safe_tid}").remove()
            except Exception:
                pass
            w = Static(
                "[bold #22c55e]✓ Command allowed[/]", classes="retry_msg", markup=True
            )
            await self._mount_chat_widget(w)
            self.post_message(BashApproved(tool_id=tool_id))

        elif action == "bash_deny":
            self._bridge.bash_denied(
                tool_id, session_id=session_id, action_digest=digest,
            )
            try:
                self.query_one(f"#bash_approval_{safe_tid}").remove()
            except Exception:
                pass
            if tool_id in self._tool_widgets:
                w_pending = self._tool_widgets.pop(tool_id)
                self.call_later(
                    lambda wp=w_pending: wp.update(
                        "[bold #ff5555 strike]✗ bash — denied[/]"
                    )
                )
            w = Static(
                "[bold #ff5555]✗ Command denied[/]", classes="retry_msg", markup=True
            )
            await self._mount_chat_widget(w)
            self.post_message(BashDenied(tool_id=tool_id))

        elif action == "tool_allow":
            self._bridge.publish(
                "tool.permission_granted",
                {
                    "tool_id": tool_id,
                    "session_id": session_id,
                    "action_digest": digest,
                },
            )
            try:
                self.query_one(f"#tool_perm_{safe_tid}").remove()
            except Exception:
                pass
            w = Static(
                "[bold #22c55e]✓ Tool allowed[/]", classes="retry_msg", markup=True
            )
            await self._mount_chat_widget(w)
            self.post_message(ToolPermissionApproved(tool_id=tool_id))

        elif action == "tool_deny":
            self._get_perm_raw_ids()[safe_tid] = tool_id
            self._bridge.publish("tool.permission_denied", {
                "tool_id": tool_id, "session_id": session_id, "action_digest": digest,
            })
            try:
                self.query_one(f"#tool_perm_{safe_tid}").remove()
            except Exception:
                pass
            if tool_id in self._tool_widgets:
                w_pending = self._tool_widgets.pop(tool_id)
                self.call_later(
                    lambda wp=w_pending: wp.update(
                        "[bold #ff5555 strike]✗ tool — denied[/]"
                    )
                )
            fb_row = Horizontal(id=f"tool_deny_fb_{safe_tid}", classes="approval_row")
            await self._mount_chat_widget(
                Static(
                    "[bold #ff5555]✗ Tool denied[/]  [dim]Reason (optional):[/]",
                    classes="retry_msg",
                    markup=True,
                )
            )
            await self._mount_chat_widget(fb_row)
            fb_input = Input(
                placeholder="Why was this denied? (press Enter to send)",
                id=f"inp_deny_fb_{safe_tid}",
            )
            await fb_row.mount(fb_input)
            await fb_row.mount(
                Button("Send", id=f"btn_deny_fb_send_{safe_tid}", variant="primary")
            )
            await fb_row.mount(
                Button("Skip", id=f"btn_deny_fb_skip_{safe_tid}", variant="default")
            )
            self.post_message(ToolPermissionDenied(tool_id=tool_id))

        elif action == "deny_feedback_send":
            tool_id = self._get_perm_raw_ids().get(safe_tid, safe_tid)
            feedback = ""
            try:
                feedback = self.query_one(
                    f"#inp_deny_fb_{safe_tid}", Input
                ).value.strip()
                self.query_one(f"#tool_deny_fb_{safe_tid}").remove()
            except Exception:
                pass
            if feedback:
                self._bridge.publish(
                    "tool.denial_feedback",
                    {"tool_id": tool_id, "feedback": feedback},
                )
                w = Static(
                    f"[dim]Feedback sent: {escape(feedback)}[/]",
                    classes="retry_msg",
                    markup=True,
                )
                await self._mount_chat_widget(w)

        elif action == "deny_feedback_skip":
            try:
                self.query_one(f"#tool_deny_fb_{safe_tid}").remove()
            except Exception:
                pass

        elif action == "tool_always":
            self._bridge.publish(
                "tool.permission_granted",
                {
                    "tool_id": tool_id,
                    "session_id": session_id,
                    "action_digest": digest,
                },
            )
            tool_name = item.tool_name
            if tool_name:
                self._allow_always_tools.add(tool_name)
                try:
                    from ._bridge_ui_services import BridgeUiServicesMixin

                    if BridgeUiServicesMixin.allow_always(tool_name):
                        logger.info(f"Allow always persisted for: {tool_name}")
                    else:
                        logger.warning("Allow-always rule was not persisted")
                except Exception as e:
                    logger.warning(f"Failed to persist allow-always rule: {e}")
            try:
                self.query_one(f"#tool_perm_{safe_tid}").remove()
            except Exception:
                pass
            w = Static(
                "[bold #f59e0b]✓ Tool allowed (always)[/]",
                classes="retry_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            self.post_message(ToolPermissionApproved(tool_id=tool_id))

        elif action == "doom_allow":
            tid = self._get_perm_raw_ids().get(safe_tid, safe_tid)
            self._bridge.publish("tool.doom_loop_continue", {"tool_id": tid})
            try:
                self.query_one(f"#doom_row_{safe_tid}").remove()
            except Exception:
                pass
            self.notify(
                "Continuing despite loop — monitor carefully", severity="warning"
            )

        elif action == "doom_deny":
            self._bridge.force_interrupt()
            try:
                self.query_one(f"#doom_row_{safe_tid}").remove()
            except Exception:
                pass
            self.notify("Agent stopped", severity="warning")

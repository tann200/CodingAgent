"""ChatDisplayMixin — extracted chat/stream display helpers (P1-6 Phase B).

Extracted from ``tui/src/ui/app.py`` to reduce its line count toward the ≤400 line
target.  Contains:

- Stream widget lifecycle helpers (_ensure_stream_widget, _place,
  _finalize_stream, _prune_chat_log, _mount_chat_widget, _sched_chat_widget,
  _clear_chat_panel)
- @file picker helpers (_list_workspace_files, _at_picker_navigate,
  _at_picker_complete, _at_picker_hide)
- Inline slash palette helpers (_palette_navigate, _palette_complete)
- @token expansion (_expand_at_tokens)
- Chat-display event handler implementations (_chat_handle_* methods)
  — called from thin @on-decorated stubs in AgentApp

``AgentApp`` must inherit this mixin and expose the following attributes:

Reactive / scalar:
  is_streaming: bool
  active_role: str
  agent_running: bool (read-only in these methods)

Instance dicts / lists:
  _current_stream: StreamView | None
  _tool_widgets: dict[str, Widget]
  _tool_args: dict[str, dict]
  _at_file_cache: list[str]
  _at_file_cache_ts: float
  _at_picker_active: bool
  _at_picker_matches: list[str]
  _at_picker_index: int
  _at_picker_widget: Widget | None
  _at_prefix: str
  _palette_active: bool
  _palette_matches: list[str]
  _palette_index: int

Textual / other:
  _bridge: AgentBridge   (read-only: .working_dir)
  query_one(selector, type)
  call_later(fn, *args)
  notify(msg, severity=...)

Also calls:
  _update_status_bar()  — from StatusBarMixin (resolved at runtime via self)
  _prune_chat_log()     — defined in this mixin
"""

from __future__ import annotations

import os
import re
import threading
import time
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING

from rich.markup import escape
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Static

from ..logging import get_logger
from .chat_input import SLASH_COMMAND_DESCRIPTIONS, ChatTextArea, commands_for
from .file_mentions import MENTION, as_mention, being_typed, candidates
from .status_bar import ROLE_LABELS

from .._app_protocol import AgentAppProtocol
from ..start_view import show_start_view

if TYPE_CHECKING:
    from ..components import StreamView  # noqa: F401 (type hint only)

logger = get_logger("chat_mixin")

# Duplicated from app.py module-level constants so this module is self-contained
_AT_FILE_MAX_CHARS: int = 8_000
_MAX_CHAT_WIDGETS: int = 200

_STOPPED = "Task canceled by user"


class ChatDisplayMixin(AgentAppProtocol):
    """Mixin owning chat-log rendering and stream lifecycle helpers.

    All methods use only ``self.query_one()``, ``self._current_stream``,
    ``self.is_streaming``, ``self.active_role``, ``self._tool_widgets``,
    ``self._tool_args``, ``self._bridge`` (read-only), and the picker/palette
    state attributes listed in the module docstring.  No circular imports.
    """

    # ==================================================================
    # Stream widget lifecycle
    # ==================================================================

    def _ensure_stream_widget(self: AgentAppProtocol):
        """Return the active StreamView, creating one if needed."""
        from tui.tui_src.ui.components.stream_view import StreamView  # type: ignore[import]

        if self._current_stream is None:
            self.is_streaming = True
            self._stream_finalized = False
            role = ROLE_LABELS.get(self.active_role, self.active_role)
            self._current_stream = StreamView(role=role, classes="stream_msg")
            self._active_stream_view = self._current_stream
            chat_log = self.query_one("#chat_log", VerticalScroll)
            self._place(self._current_stream, chat_log)
        return self._current_stream

    @staticmethod
    def _should_auto_scroll(chat_log: VerticalScroll) -> bool:
        """Return True when the user is at (or within 2 lines of) the bottom of chat_log (TASK-38)."""
        try:
            if getattr(chat_log, "_anchored", False) is True:  # follows until the user scrolls up
                return getattr(chat_log, "_anchor_released", False) is not True
            if getattr(chat_log, "is_vertical_scroll_end", False):
                return True
            max_y = float(getattr(chat_log, "max_scroll_y", 0) or 0)
            cur_y = float(getattr(chat_log, "scroll_y", 0) or 0)
            return (max_y - cur_y) <= 2.0
        except Exception:
            return True

    def _set_jump_banner_visible(self: AgentAppProtocol, visible: bool) -> None:
        try:
            btn = self.query_one("#jump_to_latest_btn", Button)
            btn.set_class(visible, "visible")
        except Exception:
            pass

    def _smart_scroll_end(self: AgentAppProtocol, chat_log: VerticalScroll) -> None:
        """Scroll to end only if anchored near bottom; otherwise show Jump-to-latest banner."""
        if self._should_auto_scroll(chat_log):
            chat_log.scroll_end(animate=False)
            self._set_jump_banner_visible(False)
        else:
            self._set_jump_banner_visible(True)

    def _place(self: AgentAppProtocol, widget, container) -> None:
        """Mount now, and not after the events that wait already: what happened first stands first."""
        if self._is_closing(container):
            return
        follow = self._should_auto_scroll(container)
        container.mount(widget)
        self.call_later(self._after_mount, container, follow)

    def _is_closing(self: AgentAppProtocol, container) -> bool:
        return getattr(self, "_shutdown_completion", None) is not None or not container.is_mounted

    def _after_mount(self: AgentAppProtocol, container, follow: bool) -> None:
        if self._is_closing(container):
            return
        if follow:
            container.scroll_end(animate=False)
        self._set_jump_banner_visible(not follow)
        self._prune_chat_log()

    def _finalize_stream(self: AgentAppProtocol, *, detach: bool = False) -> None:
        """Tear down the current stream widget and update the status bar."""
        if self._current_stream is not None:
            stream_view = self._current_stream
            if hasattr(stream_view, "finalize"):
                try:
                    stream_view.finalize()
                except Exception:
                    pass
            if detach:
                stream_view._detached = True
                try:
                    stream_view.remove()
                except Exception:
                    pass
                if getattr(self, "_active_stream_view", None) is stream_view:
                    self._active_stream_view = None
            self._current_stream = None
            self.is_streaming = False
            # Mark the stream as finalized so late chunks racing ahead of
            # AgentFinalResponse cannot mount a second StreamView (DP-13h).
            self._stream_finalized = True
            self._update_status_bar()  # provided by StatusBarMixin at runtime

    def _prune_chat_log(self: AgentAppProtocol) -> None:
        """Remove oldest widgets from chat_log when it exceeds _MAX_CHAT_WIDGETS.

        TASK-37: ``Widget.remove()`` is asynchronous in Textual and does not
        synchronously shrink ``chat_log.children``. Slice the excess once in a
        bounded loop instead of ``while len(children) > max`` (which freezes).
        """
        try:
            chat_log = self.query_one("#chat_log", VerticalScroll)
            children = list(chat_log.children)
            excess = len(children) - _MAX_CHAT_WIDGETS
            if excess > 0:
                for child in children[:excess]:
                    child.remove()
        except Exception:
            pass

    async def _mount_chat_widget(self: AgentAppProtocol, widget) -> None:
        """Async-mount *widget* into the chat log and smart-scroll to the bottom."""
        chat_log = self.query_one("#chat_log", VerticalScroll)
        should_scroll = self._should_auto_scroll(chat_log)
        await chat_log.mount(widget)
        if should_scroll:
            chat_log.scroll_end(animate=False)
            self._set_jump_banner_visible(False)
        else:
            self._set_jump_banner_visible(True)
        self._prune_chat_log()

    def _sched_chat_widget(self: AgentAppProtocol, widget) -> None:
        """Mount a widget in the chat log from a sync handler."""
        self._place(widget, self.query_one("#chat_log", VerticalScroll))

    def _clear_chat_panel(self: AgentAppProtocol) -> None:
        """Clear the stream, tool widget caches, and all chat log children."""
        self._finalize_stream(detach=True)
        if getattr(self, "_active_stream_view", None) is not None:
            try:
                self._active_stream_view._detached = True
                self._active_stream_view.remove()
            except Exception:
                pass
            self._active_stream_view = None
        self._tool_widgets = {}
        self._tool_args = {}
        try:
            self.query_one("#chat_log", VerticalScroll).remove_children()
            show_start_view(self, True)
        except Exception:
            pass

    # ==================================================================
    # @file picker helpers
    # ==================================================================

    def _warm_the_files(self: AgentAppProtocol) -> None:
        """Read the names on a thread, at the first letter and then every minute; an open list is drawn again."""
        workdir = str(self._bridge.working_dir or os.getcwd())
        other = getattr(self, "_at_file_root", workdir) != workdir
        old = not self._at_file_cache or time.monotonic() - self._at_file_cache_ts > 60.0
        if not (old or other) or getattr(self, "_at_file_scanning", False):
            return
        if other:
            self._at_file_cache = []
        self._at_file_scanning, self._at_file_root = True, workdir

        def read() -> None:
            try:
                from .._bridge_tools import project_files

                self._at_file_cache = project_files(workdir)
                self._at_file_cache_ts = time.monotonic()
            except Exception as exc:
                logger.warning("the files for @ could not be read: %s", type(exc).__name__)
            finally:
                self._at_file_scanning = False
            tell = getattr(self._bridge, "_schedule_callback", None)
            if callable(tell):
                tell(self._files_are_known)

        threading.Thread(target=read, daemon=True, name="files-for-at").start()

    def _files_are_known(self: AgentAppProtocol) -> None:
        box = self.query_one("#user_input", ChatTextArea)
        if being_typed(box.text) and box.has_focus:
            self._show_files_for(box.text)

    def _list_workspace_files(self: AgentAppProtocol, query: str = "", max_results: int = 30) -> list[str]:
        """The files that fit *query*, the best first. Never waits for the disk."""
        from .._bridge_tools import best_matches

        self._warm_the_files()
        names = self._at_file_cache
        if not names:  # the thread has just begun: what is on top is quick
            try:
                with os.scandir(self._bridge.working_dir or os.getcwd()) as entries:
                    names = [entry.name + ("/" if entry.is_dir() else "") for entry in islice(entries, 500) if not entry.name.startswith(".")]
            except OSError:
                names = []
        return best_matches(names, query, max_results)

    def _show_files_for(self: AgentAppProtocol, text: str) -> bool:
        """Draw the list for the ``@`` at the end of *text*; ``False`` when there is nothing to show."""
        typing = being_typed(text)
        matches = self._list_workspace_files(typing[1]) if typing else []
        if not typing or not matches:
            return False
        self._at_prefix = "@" + typing[1]
        before = self._at_picker_matches[self._at_picker_index] if self._at_picker_active and self._at_picker_matches else None
        self._at_picker_index = matches.index(before) if before in matches else 0
        self._at_picker_matches, self._at_picker_active = matches, True
        if self._at_picker_widget is not None:
            self._at_picker_widget.update_picker(matches, self._at_picker_index)
        return True

    def _at_picker_navigate(self: AgentAppProtocol, direction: str) -> None:
        """Move the file picker selection up or down."""
        if not self._at_picker_matches:
            return
        if direction == "up":
            self._at_picker_index = max(0, self._at_picker_index - 1)
        else:
            self._at_picker_index = min(
                len(self._at_picker_matches) - 1, self._at_picker_index + 1
            )
        if self._at_picker_widget is not None:
            self._at_picker_widget.update_picker(
                self._at_picker_matches, self._at_picker_index
            )

    def _at_picker_complete(self: AgentAppProtocol) -> None:
        """Replace the @token in ChatTextArea with the selected file path."""

        if not self._at_picker_matches or not (
            0 <= self._at_picker_index < len(self._at_picker_matches)
        ):
            return
        chosen = self._at_picker_matches[self._at_picker_index]
        try:
            ta = self.query_one("#user_input", ChatTextArea)
            current = ta.text
            typing = being_typed(current)
            if typing is None:
                return self._at_picker_hide()
            mention = as_mention(chosen)
            if chosen.endswith("/"):  # a folder: go on inside
                mention = mention.rstrip('"')
            new_text = current[: typing[0]] + mention + ("" if chosen.endswith("/") else " ")
            ta.load_text(new_text)
            ta.move_cursor(ta.document.end)
        except Exception:
            pass
        self._at_picker_hide()

    def _at_picker_hide(self: AgentAppProtocol) -> None:
        """Hide the file picker without completing."""
        self._at_picker_active = False
        self._at_picker_matches: list[str] = []
        self._at_prefix = ""
        if self._at_picker_widget is not None:
            self._at_picker_widget.display = False

    # ==================================================================
    # Inline slash palette helpers
    # ==================================================================

    def _palette_navigate(self: AgentAppProtocol, direction: str) -> None:
        """Move the palette selection up or down."""
        if not self._palette_matches:
            return
        if direction == "up":
            self._palette_index = max(0, self._palette_index - 1)
        else:
            self._palette_index = min(
                len(self._palette_matches) - 1, self._palette_index + 1
            )
        self._palette_show(self._palette_matches, self._palette_index)

    @property
    def _palette_chosen(self: AgentAppProtocol) -> str:
        """The command under the marker, or nothing."""
        return self._palette_matches[self._palette_index] if self._palette_matches else ""

    def _palette_show(self: AgentAppProtocol, matches: list[str], index: int) -> None:
        """Draw the list and let it take the keys; an empty list draws nothing and takes none."""
        self._palette_matches = matches
        self._palette_index = index
        self._palette_active = bool(matches) and self._at_picker_widget is not None
        if self._at_picker_widget is not None:
            self._at_picker_widget.update_picker(matches, index, SLASH_COMMAND_DESCRIPTIONS)

    def _palette_complete(self: AgentAppProtocol) -> str:
        """Return the currently-selected command and hide the inline palette."""
        if self._palette_matches and 0 <= self._palette_index < len(
            self._palette_matches
        ):
            cmd = self._palette_matches[self._palette_index]
        else:
            cmd = ""
        self._palette_show([], 0)
        return cmd

    # ==================================================================
    # @token expansion
    # ==================================================================

    def _expand_at_tokens(self: AgentAppProtocol, text: str) -> str:
        """Replace '@path' tokens with file content wrapped in XML tags.

        TASK-37: Enforces strict ``Path.is_relative_to(wd)`` confinement (closing
        the sibling-directory prefix bypass) and refuses secret files / ``.git``
        internals before reading.
        """
        try:
            wd = Path(self._bridge.working_dir or os.getcwd()).resolve()
        except Exception:
            return text

        def _fail_closed_secret_path(path: object) -> bool:
            return True

        try:
            from .._bridge_ui_services import BridgeUiServicesMixin

            _is_secret_path = BridgeUiServicesMixin.is_secret_path
        except Exception:
            _is_secret_path = _fail_closed_secret_path

        def _is_git_internal(p: Path) -> bool:
            parts = [part.lower() for part in p.parts]
            return ".git" in parts

        def _replace(m: re.Match) -> str:
            for rel in candidates(m.group(1) or m.group(2)):
                said = _file_of(rel)
                if said is not None:
                    return said + (m.group(2) or "")[len(rel):]
            return m.group(0)

        def _file_of(rel: str) -> str | None:
            try:
                raw_target = wd / rel
                target = raw_target.resolve()
                if not target.is_relative_to(wd):
                    return None
                if _is_git_internal(target) or _is_secret_path(rel) or _is_secret_path(target):
                    try:
                        self.notify(f"Blocked secret/protected @file reference: {rel}", severity="warning")
                    except Exception:
                        pass
                    return None
                if target.is_file():
                    try:
                        st = target.stat()
                        if st.st_nlink > 1:
                            return None
                    except OSError:
                        return None
                    whole = target.read_text(errors="replace")
                    content = whole[:_AT_FILE_MAX_CHARS]
                    try:
                        from .._bridge_ui_services import BridgeUiServicesMixin

                        content = BridgeUiServicesMixin.redact_secrets(content)
                    except Exception:
                        return None
                    if len(whole) > len(content) and content:
                        content += f"\n[The first {_AT_FILE_MAX_CHARS:,} of {len(whole):,} characters. Read the file for the rest.]"
                    return f"<file: {rel}>\n{content}\n</file>"
            except Exception:
                pass
            return None

        return MENTION.sub(_replace, text)

    # ==================================================================
    # Chat-display event handler implementations
    # (called from @on-decorated stubs in AgentApp)
    # ==================================================================

    def _chat_handle_stream_chunk(self: AgentAppProtocol, event) -> None:
        # Drop late chunks delivered after the stream was finalized (e.g. a
        # remaining ResponseStreamChunk racing ahead of AgentFinalResponse).
        # Rendering them would mount a second StreamView and duplicate text.
        if getattr(self, "_stream_finalized", False):
            return
        self._active_thinking = None  # type: ignore[attr-defined]
        stream = self._ensure_stream_widget()
        stream.append_chunk(event.chunk)
        if not event.is_partial:
            self._finalize_stream()
        try:
            self._smart_scroll_end(self.query_one("#chat_log", VerticalScroll))
        except Exception:
            pass

    def _chat_handle_thinking_update(self: AgentAppProtocol, event) -> None:
        stream = self._ensure_stream_widget()
        stream.append_chunk(event.content)
        if event.is_complete:
            self._finalize_stream()

    def _end_stream_part(self: AgentAppProtocol) -> None:
        """A thought or a tool follows: what was written so far stays, and later text gets a place of its own below."""
        if self._current_stream is None:
            return
        self._finalize_stream()
        self._active_stream_view = None
        self._stream_finalized = False

    async def _chat_handle_reasoning(self: AgentAppProtocol, event) -> None:
        self._end_stream_part()
        if getattr(event, "complete", False):
            self._active_thinking = None  # a finished thought never continues the one before
        from tui.tui_src.ui.components.thinking import ThinkingProcess  # type: ignore[import]

        active = getattr(self, "_active_thinking", None)
        if active is not None and isinstance(active, ThinkingProcess) and active.is_mounted:
            active.append_chunk(event.content)
            return
        widget = ThinkingProcess(event.content, event.start_time)
        widget.display = bool(getattr(self, "_show_thoughts", True))
        self._active_thinking = None if getattr(event, "complete", False) else widget  # type: ignore[attr-defined]
        await self._mount_chat_widget(widget)

    async def _chat_handle_final_response(self: AgentAppProtocol, event) -> None:
        self._active_thinking = None  # type: ignore[attr-defined]
        if _STOPPED in event.content and len(event.content) < 60:
            self._finalize_stream()  # what the model wrote so far stays; the card says the rest, and a notice is no answer
            self._active_stream_view = None
            return
        from tui.tui_src.ui.components.artifact import AgentArtifact  # type: ignore[import]

        # TASK-38: Finalize active MarkdownStream in place (zero tear-down flicker,
        # zero duplicate response widgets) when a StreamView is already mounted.
        stream_view = getattr(self, "_active_stream_view", None)
        if stream_view is not None and not getattr(stream_view, "_detached", False):
            self._active_stream_view = None
            self._current_stream = None
            self.is_streaming = False
            # Mark the stream finalized so late chunks cannot mount a second
            # StreamView and duplicate text (DP-13h).
            self._stream_finalized = True
            self._update_status_bar()
            if hasattr(stream_view, "stop_stream"):
                await stream_view.stop_stream(final_content=event.content)
            else:
                stream_view.finalize()
            try:
                self._smart_scroll_end(self.query_one("#chat_log", VerticalScroll))
            except Exception:
                pass
            logger.info("Agent final response finalized in-place via MarkdownStream")
            await self._add_answer_actions(event.content)
            return

        self._finalize_stream()
        logger.info("Agent final response received")
        artifact = AgentArtifact(
            content=event.content, title="Response", kind="answer"
        )
        await self._mount_chat_widget(artifact)
        await self._add_answer_actions(event.content)

    async def _chat_handle_error(self: AgentAppProtocol, event) -> None:
        self._finalize_stream(detach=True)
        self._active_stream_view = None
        # SEC23-M7: pre-redact the error text before it reaches the log;
        # fail closed if redaction is unavailable.  Boundary guard: resolve
        # the redaction module through the bridge-owned loader.
        try:
            from .._redaction_loader import redact_secrets

            _safe_msg = redact_secrets(str(event.message))
        except Exception:
            _safe_msg = "[log message redacted: redaction unavailable]"
        logger.error(f"Worker error: {_safe_msg}")
        widget = Static(
            f"[bold red]✗ Error:[/] {escape(_safe_msg)}",
            classes="error_msg",
            markup=True,
        )
        await self._mount_chat_widget(widget)

    def _chat_handle_usage_turn_summary(self: AgentAppProtocol, event) -> None:
        """Append a dim token/cost footer after the most recent assistant message."""
        parts = []
        if event.input_tokens or event.output_tokens:
            parts.append(f"{event.input_tokens:,} in / {event.output_tokens:,} out")
        if event.cost_usd > 0:
            parts.append(f"${event.cost_usd:.4f}")
        if not parts:
            return
        footer_text = "  ".join(parts)
        widget = Static(
            f"[dim #555555]  ↳ {escape(footer_text)}[/]",
            classes="usage_footer",
            markup=True,
        )
        self._sched_chat_widget(widget)

    async def _chat_handle_doom_loop(self: AgentAppProtocol, event) -> None:
        """Show a confirmation dialog when the agent is stuck in a repeating loop."""
        from tui.tui_src.ui._app_tool_handlers_mixin import AppToolHandlersMixin

        logger.warning(
            f"Doom-loop detected: tool={event.tool_name!r}  count={event.count}"
        )
        chat_log = self.query_one("#chat_log", VerticalScroll)
        warn = Static(
            f"[bold #ff5555]⚠ Loop detected:[/] [bold]{escape(str(event.tool_name))}[/] "
            f"called {event.count}× with identical arguments.",
            classes="retry_msg",
            markup=True,
        )
        await chat_log.mount(warn)
        raw_tid = str(event.tool_id or f"doom_{event.fingerprint[:8]}")
        safe_tid = AppToolHandlersMixin._safe_dom_id(raw_tid)
        if not hasattr(self, "_perm_raw_ids") or not isinstance(getattr(self, "_perm_raw_ids", None), dict):
            self._perm_raw_ids = {}  # type: ignore[attr-defined]
        self._perm_raw_ids[safe_tid] = raw_tid
        row = Horizontal(id=f"doom_row_{safe_tid}", classes="approval_row")
        await chat_log.mount(row)
        await row.mount(
            Button("Continue anyway", id=f"btn_doom_allow_{safe_tid}", variant="warning")
        )
        await row.mount(
            Button("Stop agent", id=f"btn_doom_deny_{safe_tid}", variant="error")
        )
        chat_log.scroll_end(animate=False)
        self._prune_chat_log()

    async def _chat_handle_plan_requested(self: AgentAppProtocol, event) -> None:
        """Mount plan text + Approve/Reject buttons in the chat log."""
        import rich.markup as _markup

        logger.info("Plan approval requested")
        self._finalize_stream()
        chat_log = self.query_one("#chat_log", VerticalScroll)
        plan_raw = getattr(event, "plan_text", None) if getattr(event, "plan_text", None) is not None else getattr(event, "plan", "")
        if isinstance(plan_raw, list):
            plan_lines = []
            for i, step in enumerate(plan_raw, 1):
                if isinstance(step, dict):
                    desc = step.get("description") or step.get("task") or str(step)
                    plan_lines.append(f"{i}. {desc}")
                else:
                    plan_lines.append(f"{i}. {step}")
            plan_text = "\n".join(plan_lines)
        else:
            plan_text = str(plan_raw or "")

        if plan_text:
            escaped_plan = _markup.escape(plan_text)
            plan_display = Static(
                f"[bold #a855f7]Plan:[/]\n{escaped_plan}",
                classes="plan_msg",
                markup=True,
            )
            await chat_log.mount(plan_display)
        approval = Horizontal(
            Static("Approve this plan?  ", classes="approval_label", markup=True),
            Button("Approve", id="btn_approve_plan", variant="success"),
            Button("Reject", id="btn_reject_plan", variant="error"),
            id="plan_approval",
            classes="approval_row",
        )
        await chat_log.mount(approval)
        if hasattr(chat_log, "scroll_end"):
            chat_log.scroll_end(animate=False)
        self._prune_chat_log()

    async def _chat_handle_session_health(self: AgentAppProtocol, event) -> None:
        color_map = {"error": "#ff5555", "warning": "#facc15", "info": "#3b82f6"}
        color = color_map.get(event.level, "#888888")
        widget = Static(
            f"[bold {color}]⚠ {escape(str(event.title))}:[/] {escape(str(event.message))}",
            classes="retry_msg",
            markup=True,
        )
        await self._mount_chat_widget(widget)

    async def _chat_handle_context_compacted(self: AgentAppProtocol, event) -> None:
        """Insert a visual compaction divider on auto-compaction."""
        divider = Static(
            "[dim]══════════════ Context Compacted ══════════════[/]",
            classes="system_msg compaction_divider",
            markup=True,
        )
        await self._mount_chat_widget(divider)

    async def _chat_handle_context_degraded(self: AgentAppProtocol, event) -> None:
        logger.warning(f"Context degraded: {event.reason}")
        self.notify(f"Context degraded: {event.reason}", severity="warning", markup=False)
        w = Static(
            f"[bold #facc15]⚠ Context degraded:[/] {escape(str(event.reason))}"
            + (
                f"  (target window: {event.target_window:,})"
                if event.target_window
                else ""
            ),
            classes="retry_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)

    async def _chat_handle_retry_attempt(self: AgentAppProtocol, event) -> None:
        logger.warning(
            f"Retry {event.attempt_number}/{event.max_attempts}: {event.error_type}"
        )
        prov = f"  [{escape(str(event.provider))}]" if event.provider else ""
        w = Static(
            f"[bold #facc15]↻ Retry {event.attempt_number}/{event.max_attempts}:[/] "
            f"{escape(str(event.error_type))}{prov}",
            classes="retry_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)

    async def _chat_handle_retry_succeeded(self: AgentAppProtocol, event) -> None:
        logger.info(f"Retry succeeded on attempt {event.attempt_number}")
        prov = f"  [{escape(str(event.provider))}]" if event.provider else ""
        w = Static(
            f"[bold #22c55e]✓ Retry succeeded[/] on attempt {event.attempt_number}{prov}",
            classes="retry_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)

    async def _chat_handle_retry_failed(self: AgentAppProtocol, event) -> None:
        logger.error(f"All retries failed: {event.error_type}")
        self.notify("All retry attempts failed", severity="error", markup=False)
        prov = f"  {escape(f'[{event.provider}]')}" if event.provider else ""
        w = Static(
            f"[bold #ff5555]✗ All {event.total_attempts} retries failed:[/] "
            f"{escape(str(event.error_type))}{prov}",
            classes="retry_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)

    def _chat_handle_text_changed(self: AgentAppProtocol, event) -> None:
        """Show the list for `/` or `@`. What is not on the screen catches no keys."""
        text = event.text
        self._palette_active, self._palette_matches, self._palette_index = False, [], 0
        if text and not text.startswith("/"):
            self._warm_the_files()
        if self._show_files_for(text):
            return
        self._at_picker_hide()
        commands = commands_for(text)
        if commands and not (area := self.query_one("#user_input", ChatTextArea)).is_from_history():
            going_through, at = area.tab_list()
            whole = commands.index(text.lower()) if text.lower() in commands else 0
            self._palette_show(*((list(going_through), at) if going_through else (commands, whole)))

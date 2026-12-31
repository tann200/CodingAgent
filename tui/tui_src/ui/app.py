"""
AgentApp — TUI System Specification v2.0 compliant Textual application.
Wires exclusively through AgentBridge → EventBus; never imports src.core directly.
"""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .components import FilePickerOverlay
    from .features.oauth.screen import OAuthDeviceFlowScreen

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual import on
from textual.widgets import Button, Header, Label, Static

from .bus import (
    DeviceFlowCompleteEvent,
    DeviceFlowErrorEvent,
    OrchestratorReadyEvent,
    ProviderStatusChangeEvent,
    SystemSettingsLoaded,
)
from .components import ChatTextArea
from .components.status_bar import StatusBarMixin, ROLE_LABELS as _SB_ROLE_LABELS, ROLE_COLORS as _SB_ROLE_COLORS
from .components.chat_mixin import ChatDisplayMixin
from ._app_answer_actions_mixin import AppAnswerActionsMixin
from ._app_session_mixin import AppSessionMixin
from ._app_tool_handlers_mixin import AppToolHandlersMixin
from ._app_message_handlers_mixin import AppMessageHandlersMixin
from ._app_slash_commands_mixin import AppSlashCommandsMixin
from ._app_status_handlers_mixin import AppStatusHandlersMixin, ProjectSetupBindingsMixin
from .events import (
    ConnectProvider,
    PaletteCommand,
    RequestSystemSettings,
    SaveProviderCredentials,
    SlashCommand,
    StartGithubDeviceFlow,
    UpdateRoleModel,
    UpdateSettings,
)
from .calm_view import refresh, resized
from .logging import get_logger
from .palette_provider import CodingAgentCommands, SearchedSystemCommands
from .settings import SettingsStore

logger = get_logger("app")

ROLE_LABELS = _SB_ROLE_LABELS
ROLE_COLORS = _SB_ROLE_COLORS
_SIDEBAR_MIN_COLS = 120
_FOOTER_NARROW = "ctrl+p [b]commands[/b]  alt+c [b]copy[/b]  esc×2 [b]stop[/b]  ctrl+q [b]quit[/b]"
_FOOTER_WIDE = f"shift+tab [b]plan[/b]  ctrl+t [b]turbo[/b]  ctrl+b [b]sidebar[/b]  {_FOOTER_NARROW}"


class AgentApp(
    App[str | None],
    StatusBarMixin,
    ChatDisplayMixin,
    AppSessionMixin,
    AppToolHandlersMixin,
    AppMessageHandlersMixin,
    AppSlashCommandsMixin,
    AppStatusHandlersMixin,
    AppAnswerActionsMixin,
):
    ENABLE_COMMAND_PALETTE = True
    COMMANDS = {CodingAgentCommands, SearchedSystemCommands}
    BINDINGS = [
        Binding("shift+tab", "toggle_plan_mode", "plan", priority=True),
        Binding("alt+y", "approve_active_permission", "allow", priority=True, show=False),
        Binding("alt+a", "approve_active_permission_always", "always", priority=True, show=False),
        Binding("alt+n", "deny_active_permission", "deny", priority=True, show=False),
        ("ctrl+b", "toggle_sidebar", "sidebar"), ("ctrl+t", "toggle_turbo", "turbo"),
        ("ctrl+l", "toggle_console", "console"),
        ("ctrl+o", "show_commands", "commands"),
        ("ctrl+s", "open_settings", "settings"),
        ("f2", "open_model_picker", "model"),
        Binding("alt+c", "copy_answer", "copy", priority=True),
        ("ctrl+q", "quit_app", "quit"),
        ("ctrl+r", "open_sessions", "sessions"),
        *ProjectSetupBindingsMixin.BINDINGS,  # S8 item 1: F6 joins from its own module.
    ]
    CSS_PATH = "styles/app.tcss"

    active_role = reactive("operational")
    total_tokens = reactive(0)
    context_window = reactive(32000)
    pending_tasks = reactive(0)
    queue_size = reactive(0)
    is_streaming = reactive(False)
    agent_running = reactive(False)

    def __init__(
        self,
        working_dir: Optional[Path] = None,
        trusted: Optional[bool] = None,
        plugin_dir: Optional[str] = None,
        *, mock_backend: bool = False,
    ) -> None:
        import uuid as _uuid
        from .core_bridge import AgentBridge
        from .plain_console import driver_for
        super().__init__(driver_class=driver_for(App))

        if working_dir is not None:
            self._initial_working_dir = working_dir
        if trusted is not None:
            self._initial_trusted = trusted
        if plugin_dir is not None:
            self._initial_plugin_dir = plugin_dir

        self._bridge = AgentBridge(self, working_dir=getattr(self, "_initial_working_dir", None), mock_backend=mock_backend)
        self._session_id: str = str(_uuid.uuid4())
        self._session_custom_title: Optional[str] = None
        self._current_stream = None  # type: ignore[assignment]
        self._active_stream_view = None  # type: ignore[assignment]
        self._active_thinking = None  # type: ignore[assignment]
        self._modified_files: list[str] = []
        self._line_counts, self._tasks, self._show_thoughts, self._now_doing = {}, [], True, ""
        self._settings = SettingsStore()
        self._last_esc_time: float = 0.0
        self._tool_widgets: dict[str, Static] = {}
        self._tool_args: dict[str, dict] = {}
        self._continue_state: Optional[dict] = None
        self._last_task_text: str = ""
        self._pending_perm_count: int = 0
        self._allow_always_tools: set[str] = set()
        import collections as _collections

        self._queued_messages: _collections.deque[str] = _collections.deque()
        self._tool_call_count: int = 0
        self._session_input_tokens: int = 0
        self._session_output_tokens: int = 0
        self._session_cost = 0.0
        self._backend_queue_size = 0
        self._at_picker_active: bool = False
        self._at_picker_matches: list[str] = []
        self._at_picker_index: int = 0
        self._at_picker_widget: Optional[FilePickerOverlay] = None
        self._at_prefix: str = ""
        self._at_file_cache: list[str] = []
        self._at_file_cache_ts: float = 0.0
        self._at_file_scanning: bool = False
        self._palette_active: bool = False
        self._palette_matches: list[str] = []
        self._oauth_screen: Optional[OAuthDeviceFlowScreen] = None
        self._device_flow_cancel: threading.Event = threading.Event()
        logger.info("AgentApp initialized")

    # ── Layout ────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        from .components import (
            ApprovalBar,
            ConsolePanel,
            FilePickerOverlay,
            QuestionPromptBar,
        )
        from .start_view import ChatLog
        yield Header(show_clock=False)
        if self._bridge.startup_error:
            yield Static(self._bridge.startup_error, id="startup_error", markup=False)
        yield Static("  connecting…", id="provider_banner")
        with Horizontal(id="main_workspace"):
            yield ConsolePanel(id="console_panel")
            with Vertical(id="left_column"):
                yield ChatLog(id="chat_log")
                yield Button("↓ Jump to latest", id="jump_to_latest_btn", variant="primary")
                yield FilePickerOverlay(id="file_picker")
                yield ApprovalBar(id="approval_bar")
                yield QuestionPromptBar(id="question_bar")
                yield ChatTextArea(
                    id="user_input",
                    placeholder="Type a message, / for commands … (Esc twice to interrupt)",
                )
            with VerticalScroll(id="right_sidebar"):
                yield Label("New conversation", id="sb_topic", markup=False)
                yield Static("idle", id="sb_task_status")
                yield Static("Status: idle", id="sb_status")
                yield Static("system", id="sb_role")
                yield Static("Pending: 0 | Queue: 0", id="sb_session")
                yield Label("TASKS", id="sb_tasks_title", classes="sb_title")
                yield Static("", id="sb_tasks")
                yield Label("CHANGED FILES", id="sb_files_title", classes="sb_title")
                yield Static("None", id="sb_files")
                yield Label("CONTEXT", id="sb_context_title", classes="sb_title")
                yield Static("disconnected", id="sb_provider", markup=False)
                yield Static("—", id="sb_model_info", markup=False)
                yield Static(f"0 / {self.context_window or 32000:,}  (0.0%)", id="sb_tokens")
                yield Static("In: — | Out: —", id="sb_context")
                yield Static("Est. cost: —", id="sb_cost")
                yield Static("—", id="sb_plan_bar")
                yield Static("—", id="sb_tool_activity")
                yield Static("0", id="sb_tool_count")
                yield Static("", id="sb_plan_desc")
                yield Label("MCP", id="sb_mcp_title", classes="sb_title")
                yield Static("", id="sb_mcp")
                yield Static(str(self._bridge.working_dir or "."), id="sb_workdir", markup=False)
                yield Static("○ —", id="sb_git")
        with Horizontal(id="coding_footer"):
            yield Static(id="status_left", markup=True)
            yield Static(_FOOTER_WIDE, id="status_right", markup=True)
            yield Static("", id="perm_count_chip", markup=True)
            yield Static("", id="mcp_status_chip", markup=True)

    # ── Lifecycle ─────────────────────────────────────────────────────────

    def on_mount(self) -> None:
        from .components import ConsolePanel, FilePickerOverlay

        if self._bridge.startup_error or self._bridge.mock_backend:
            self.query_one("#provider_banner", Static).update("Offline" if self._bridge.startup_error else "Mock backend")
            self.query_one("#user_input", ChatTextArea).disabled = bool(self._bridge.startup_error)
            return
        self._bridge.setup_subscriptions()
        # A fresh session must not silently inherit another session's transcript.
        # Explicit /sessions resume hydrates both the model and the visible chat.
        try:
            self._at_picker_widget = self.query_one("#file_picker", FilePickerOverlay)
        except Exception:
            pass
        self._update_role_display(self.active_role)
        self._update_status_bar()
        self._start_display()
        self.scroll_sensitivity_y = float(self._settings.get("scroll_speed", 3))
        if not self._settings.get("console_visible", False):
            self.query_one("#console_panel", ConsolePanel).add_class("hidden")
        try:
            self.theme = self._settings.get("theme", "textual-dark")
        except Exception:
            pass
        try:
            inp = self.query_one("#user_input", ChatTextArea)
            inp.focus()
            inp._prompt_history = self._bridge.load_prompt_history()
        except Exception:
            pass
        self.post_message(RequestSystemSettings())
        self._bridge.publish_session_request()

        try:
            if self._settings.get("show_sessions_on_startup", False):
                _sessions_dir = self._get_sessions_dir()
                if _sessions_dir and any(_sessions_dir.iterdir()):
                    from .screens.session_screen import SessionScreen
                    self.call_later(self.push_screen, SessionScreen())
        except Exception:
            pass

        try:
            self._apply_responsive_sidebar(self.size.width)
        except Exception:
            pass

        logger.info("TUI mounted and ready")

    def _apply_responsive_sidebar(self, width: int) -> None:
        if getattr(self, "_sidebar_user_override", None) is None:
            self._set_panel_hidden(self.query_one("#right_sidebar"), width < _SIDEBAR_MIN_COLS)
        self.query_one("#status_right", Static).update(_FOOTER_WIDE if width >= 105 else _FOOTER_NARROW)

    def copy_to_clipboard(self, text: str) -> None:
        super().copy_to_clipboard(text)  # also Ctrl+C on text selected with the mouse
        self._copy_with_system_tool("" if self.is_headless else text)

    def _set_panel_hidden(self, panel, hidden: bool) -> None:
        if hidden and panel.has_focus_within:
            self.query_one("#user_input").focus()
        panel.set_class(hidden, "hidden")

    def on_resize(self, event) -> None:
        resized(self, int(event.size.width))

    @on(Button.Pressed, "#jump_to_latest_btn")
    def _on_jump_to_latest(self) -> None:
        try:
            self.query_one("#chat_log", VerticalScroll).anchor()
            self._set_jump_banner_visible(False)
        except Exception:
            pass

    _shutdown_timeout = 3.0
    _shutdown_completion: asyncio.Future[None] | None = None

    def _begin_shutdown(self) -> asyncio.Future[None]:
        """Claim cleanup on the UI loop; quit and direct unmount share it."""
        if self._shutdown_completion is not None:
            return self._shutdown_completion
        loop = asyncio.get_running_loop()
        deadline = time.monotonic() + self._shutdown_timeout
        completion: asyncio.Future[None] = loop.create_future()
        self._shutdown_completion = completion
        bridge = getattr(self, "_bridge", None)
        if bridge is not None:
            bridge.begin_shutdown()
        # TASK-37: Discard pending queued prompts on quit instead of dispatching LLM runs during teardown.
        if getattr(self, "_queued_messages", None):
            dropped = len(self._queued_messages)
            self._queued_messages.clear()
            logger.info("Discarded %d queued message(s) on shutdown", dropped)
        # Cancel any pending ask_user prompts so worker threads do not hang on shutdown.
        try:
            from .components import QuestionPromptBar

            self.query_one("#question_bar", QuestionPromptBar).cancel_all()
        except Exception:
            pass
        worktrees = tuple(getattr(getattr(self, "_worktree_mgr", None), "active", {}).values())

        def finish(expired: bool = False) -> None:
            if completion.done():
                return
            timer.cancel()
            if expired:
                logger.warning("Shutdown deadline reached; cleanup incomplete")
            completion.set_result(None)

        timer = loop.call_later(max(0.0, deadline - time.monotonic()), finish, True)

        def cleanup() -> None:
            try:
                if bridge is not None:
                    bridge.finish_shutdown(deadline, self._save_session_snapshot, worktrees)
            finally:
                try:
                    loop.call_soon_threadsafe(finish)
                except RuntimeError:
                    pass  # The loop already exited after the deadline.

        threading.Thread(target=cleanup, name="tui-shutdown", daemon=True).start()
        return completion

    async def on_unmount(self) -> None:
        await asyncio.shield(self._begin_shutdown())

    def action_quit_app(self) -> None:
        if self._shutdown_completion is not None:
            return
        self._begin_shutdown()
        self.exit()

    # ── Internal helpers ──────────────────────────────────────────────────

    def _append_log_line(self, line: str, level: str = "INFO") -> None:
        try:
            from .components import ConsolePanel

            console = self.query_one("#console_panel", ConsolePanel)
            console.write_line(line, level)
        except Exception:
            pass

    # ── EventBus / bus event handlers ─────────────────────────────────────

    @on(RequestSystemSettings)
    def handle_request_system_settings(self, _: RequestSystemSettings) -> None:
        self._bridge._publish_system_settings()

    @on(SystemSettingsLoaded)
    def handle_system_settings(self, event: SystemSettingsLoaded) -> None:
        logger.info(f"System settings loaded: {len(event.settings)} keys")
        self._settings.apply_system_settings(event.settings, event.providers)
        size = event.settings.get("context_window")
        if self.context_window == 32000 and isinstance(size, int):
            self.context_window = size  # until the server says how much it has
        saved_theme = self._settings.get("theme") or event.settings.get("theme", "textual-dark")
        if not getattr(self, "_theme_user_selected", False):
            try:
                self.theme = saved_theme
            except Exception:
                pass
        self._update_status_bar()

    @on(OrchestratorReadyEvent)
    def handle_orchestrator_ready(self, event: OrchestratorReadyEvent) -> None:
        logger.info(f"Orchestrator ready: working_dir={event.working_dir}")
        try:
            self.query_one("#sb_workdir", Static).update(event.working_dir)
        except Exception:
            pass

    # ── Palette / settings / connect ──────────────────────────────────────

    @on(PaletteCommand)
    def handle_palette_command(self, event: PaletteCommand) -> None:
        cmd = event.command_id
        logger.info(f"Palette command: {cmd}")

        if cmd.startswith("slash:"):
            slash_cmd = cmd[len("slash:") :]
            parts = slash_cmd.split(maxsplit=1)
            command = parts[0]
            args = parts[1] if len(parts) > 1 else ""
            self.post_message(SlashCommand(command, args))
            return

        dispatch = {
            "action_toggle_console": self.action_toggle_console,
            "action_open_settings": self.action_open_settings,
            "action_open_setup": self.action_open_setup,
            "action_toggle_sidebar": self.action_toggle_sidebar,
            "action_quit": self.action_quit_app,
            "action_new_session": lambda: self.post_message(SlashCommand("new")),
            "action_check_providers": lambda: self.post_message(SlashCommand("doctor")),
            "action_compact_memory": lambda: self.post_message(SlashCommand("compact")),
            "action_open_sessions": self.action_open_sessions,
            "action_open_editor": self.action_open_editor,
        }
        fn = dispatch.get(cmd)
        if fn:
            fn()
        elif hasattr(self, cmd) and callable(getattr(self, cmd)):
            getattr(self, cmd)()
        else:
            logger.debug(f"Unhandled palette command: {cmd}")

    def _activate_provider(self, provider_id: str) -> bool:
        return bool(self._bridge.activate_provider(provider_id))

    @on(ConnectProvider)
    def handle_connect_provider(self, event: ConnectProvider) -> None:
        _COPILOT_IDS = {"github_copilot", "githubcopilot", "github-copilot"}
        if event.provider_id.lower().replace("-", "_") in _COPILOT_IDS:
            from .features.oauth.screen import DeploymentSelectScreen

            self.push_screen(DeploymentSelectScreen())
            return

        if self._bridge.is_provider_configured(event.provider_id):
            if self._activate_provider(event.provider_id):
                self.notify(f"Switched to {event.provider_id.replace('_', ' ').title()}")
            else:
                self.notify("Could not switch provider.", severity="error")
            return

        from .features.settings.screen import ProviderConfigScreen

        prov = self._settings.get_provider_by_id(event.provider_id)
        name = prov["name"] if prov else event.provider_id.replace("_", " ").title()
        existing_base_url = prov.get("base_url", "") if prov else ""
        self.push_screen(
            ProviderConfigScreen(event.provider_id, name, existing_base_url=existing_base_url)
        )

    @on(SaveProviderCredentials)
    def handle_save_credentials(self, event: SaveProviderCredentials) -> None:
        logger.info(f"Save provider credentials: {event.provider_id}")
        try:
            self._bridge.save_provider_credentials(
                provider_id=event.provider_id,
                api_key=event.api_key,
                base_url=getattr(event, "base_url", None),
            )
        except Exception:
            self.notify("Could not save provider settings. Check the user preferences file and retry.", severity="error")
            if event.on_saved:
                event.on_saved(False)
            return

        self._settings.remember_endpoint(event.provider_id, event.base_url)
        self._bridge.apply_provider_runtime_settings(
            [(event.provider_id, event.api_key or "", event.base_url)]
        )

        if self._activate_provider(event.provider_id):
            self.notify(f"Provider settings saved for {event.provider_id}.")
        else:
            self.notify("Provider settings saved; live switch did not succeed.", severity="warning")
        if event.on_saved:
            event.on_saved(True)

    @on(UpdateRoleModel)
    def handle_update_role_model(self, event: UpdateRoleModel) -> None:
        logger.info(f"Role model update: {event.role} → {event.model_id} (provider={event.provider_id})")
        self._bridge.update_role_model(event.model_id, provider_id=event.provider_id)

    @on(UpdateSettings)
    def handle_update_settings(self, event: UpdateSettings) -> None:
        logger.info(f"Settings updated: {list(event.updates.keys())}")
        if isinstance(size := event.updates.get("context_window"), int):
            self.context_window = size
            self._context_source = event.updates.get("context_source", "")
            self._sized_model = event.updates.get("told_for")  # the server told it: no guess replaces it
        if "theme" in event.updates:
            try:
                self.theme = event.updates["theme"]
            except Exception:
                pass
        self.scroll_sensitivity_y = float(self._settings.get("scroll_speed", 3))
        self._update_status_bar()

    # ── GitHub Copilot OAuth device flow ──────────────────────────────────

    @on(StartGithubDeviceFlow)
    async def handle_start_github_device_flow(self, event: StartGithubDeviceFlow) -> None:
        try:
            _auth = self._bridge.load_copilot_auth_module()
            start_device_flow = _auth.start_device_flow
            poll_for_token = _auth.poll_for_token
            save_token = _auth.save_token
            DeviceCodeExpired = _auth.DeviceCodeExpired
            AuthCancelled = _auth.AuthCancelled
        except ImportError as exc:
            logger.error(f"Cannot import github_copilot_auth: {exc}")
            self.notify("GitHub Copilot auth module not available.", severity="error")
            return

        enterprise_url = getattr(event, "enterprise_url", None)

        import asyncio
        try:
            flow = await asyncio.to_thread(start_device_flow, enterprise_url=enterprise_url)
        except Exception as exc:
            logger.error(f"start_device_flow failed: {exc}")
            self.notify(f"Failed to start GitHub login: {exc}", severity="error")
            return

        self._device_flow_cancel.clear()

        from .features.oauth.screen import OAuthDeviceFlowScreen

        oauth_screen = OAuthDeviceFlowScreen(
            user_code=flow.user_code,
            verification_uri=flow.verification_uri,
            expires_in=flow.expires_in,
        )
        self._oauth_screen = oauth_screen
        await self.push_screen(oauth_screen)

        cancel_evt = self._device_flow_cancel
        domain = flow.domain

        def _poll_thread() -> None:
            try:
                token = poll_for_token(
                    flow.device_code, flow.interval, domain=domain,
                    timeout=flow.expires_in, cancel_event=cancel_evt,
                )
                save_token(token, enterprise_url=enterprise_url)
                self.call_from_thread(self.post_message, DeviceFlowCompleteEvent(provider_id="github_copilot"))
            except DeviceCodeExpired:
                self.call_from_thread(self.post_message, DeviceFlowErrorEvent(reason="Device code expired — please try again."))
            except AuthCancelled:
                self.call_from_thread(self.post_message, DeviceFlowErrorEvent(reason="Authorization was denied on GitHub."))
            except Exception as exc:
                if cancel_evt.is_set():
                    return
                self.call_from_thread(self.post_message, DeviceFlowErrorEvent(reason=str(exc)))

        threading.Thread(target=_poll_thread, daemon=True, name="copilot-poll").start()

    @on(DeviceFlowCompleteEvent)
    def handle_device_flow_complete(self, event: DeviceFlowCompleteEvent) -> None:
        if self._oauth_screen is not None:
            try:
                screen = self._oauth_screen
                self._oauth_screen = None
                screen.complete()
            except Exception as _oauth_err:
                logger.debug("dismiss OAuth screen failed: %s", _oauth_err)

        try:
            from .features.settings.screen import SettingsScreen

            for _scr in list(self.screen_stack):
                if isinstance(_scr, SettingsScreen):
                    _scr.dismiss()
                    break
        except Exception as _settings_err:
            pass

        provider_id = getattr(event, "provider_id", "github_copilot") or "github_copilot"
        prov = self._settings.get_provider_by_id(provider_id)
        provider_name = prov["name"] if prov else provider_id.replace("_", " ").title()
        try:
            self.post_message(
                ProviderStatusChangeEvent(
                    provider=provider_name, new_status="connected", old_status="disconnected",
                )
            )
        except Exception:
            pass

        self.notify(
            f"{provider_name} connected! Reopen Settings to see updated status.",
            severity="information", timeout=6,
        )
        logger.info("GitHub Copilot OAuth: token saved successfully")

    @on(DeviceFlowErrorEvent)
    def handle_device_flow_error(self, event: DeviceFlowErrorEvent) -> None:
        self._device_flow_cancel.set()
        if self._oauth_screen is not None:
            try:
                screen = self._oauth_screen
                self._oauth_screen = None
                screen.fail(event.reason)
            except Exception:
                pass
        if event.reason and event.reason != "cancelled":
            self.notify(f"GitHub Copilot login failed: {event.reason}", severity="error", timeout=8)

    # ── Actions ───────────────────────────────────────────────────────────

    def watch_active_role(self, _old_role: str, new_role: str) -> None:
        if hasattr(self, "_bridge") and self._bridge is not None:
            try:
                self._bridge.set_active_role(new_role)
            except Exception:
                pass

    def watch_context_window(self, new_limit: int) -> None:
        if new_limit > 0:
            used_pct = (self.total_tokens / new_limit * 100) if new_limit else 0.0
            from ._app_status_handlers_mixin import _budget_color

            color = _budget_color(used_pct)
            try:
                self.query_one("#sb_tokens", Static).update(
                    f"[bold {color}]{self.total_tokens:,} / {new_limit:,}  ({used_pct:.1f}%)[/]"
                )
            except Exception:
                pass
            if hasattr(self, "_update_status_bar"):
                self._update_status_bar()

    def watch_total_tokens(self, new_tokens: int) -> None:
        limit = self.context_window or 32000
        used_pct = (new_tokens / limit * 100) if limit else 0.0
        from ._app_status_handlers_mixin import _budget_color

        color = _budget_color(used_pct)
        try:
            self.query_one("#sb_tokens", Static).update(
                f"[bold {color}]{new_tokens:,} / {limit:,}  ({used_pct:.1f}%)[/]"
            )
        except Exception:
            pass
        if hasattr(self, "_update_status_bar"):
            self._update_status_bar()

    def action_toggle_console(self) -> None:
        try:
            from .components import ConsolePanel

            console = self.query_one("#console_panel", ConsolePanel)
            self._set_panel_hidden(console, "hidden" not in console.classes)
        except Exception as e:
            logger.error(f"Error toggling console: {e}")

    def action_toggle_plan_mode(self) -> None:
        """Toggle planning vs execution mode via Shift+Tab (TASK-38 — frees Tab for completion/focus)."""
        cur = getattr(self, "_plan_mode_active", False)
        self._plan_mode_active = not cur
        mode_name = "planning" if self._plan_mode_active else "execution"
        self.active_role = "strategic" if self._plan_mode_active else "operational"
        if getattr(self, "_bridge", None) is not None and hasattr(self._bridge, "set_active_role"):
            try:
                self._bridge.set_active_role(self.active_role)
            except Exception:
                pass
        self._update_role_display(self.active_role)
        self._update_status_bar()
        self._use_model_of_mode()
        self.notify(f"Mode: {mode_name}")

    def _decide_active_approval(self, decision: str) -> None:
        from .components import ApprovalBar

        try:
            self.query_one("#approval_bar", ApprovalBar).decide_active(decision)
        except Exception:
            pass

    def action_approve_active_permission(self) -> None:
        self._decide_active_approval("allow")

    def action_approve_active_permission_always(self) -> None:
        self._decide_active_approval("always")

    def action_deny_active_permission(self) -> None:
        self._decide_active_approval("deny")

    def action_toggle_sidebar(self) -> None:
        try:
            sidebar = self.query_one("#right_sidebar", VerticalScroll)
            now_hidden = bool(sidebar.display)
            self._set_panel_hidden(sidebar.set_class(not now_hidden, "wanted"), now_hidden)
            self._sidebar_user_override = not now_hidden
            self.call_after_refresh(refresh, self)
        except Exception as e:
            logger.error(f"Error toggling sidebar: {e}")

    def action_show_commands(self) -> None:
        self.action_command_palette()

    action_open_palette = action_show_commands

    def action_open_model_picker(self) -> None:
        self.post_message(SlashCommand("model", ""))

    def action_open_settings(self) -> None:
        try:
            from .features.settings.screen import SettingsScreen

            wdir = getattr(getattr(self, "_bridge", None), "working_dir", None)
            self.push_screen(SettingsScreen(self._settings, working_dir=wdir))
        except Exception as exc:
            logger.exception(f"action_open_settings failed: {exc}")
            self.notify(f"Could not open settings: {exc}", severity="error")

    def action_open_setup(self) -> None:
        try:
            from .features.setup.screen import SetupScreen

            wdir = getattr(getattr(self, "_bridge", None), "working_dir", None)

            def _start_sample(sample: dict) -> None:
                prompt = str(sample.get("prompt") or "")
                sample_dir = str(sample.get("workdir") or "")
                if sample_dir and hasattr(self, "_bridge"):
                    self._bridge.working_dir = sample_dir
                if prompt:
                    try:
                        from .components.chat_input import ChatTextArea

                        inp = self.query_one("#user_input", ChatTextArea)
                        inp.load_text(prompt)
                        inp.focus()
                    except Exception:
                        pass

            self.push_screen(
                SetupScreen(working_dir=wdir, on_start_sample=_start_sample)
            )
        except Exception as exc:
            logger.exception(f"action_open_setup failed: {exc}")
            self.notify(f"Could not open setup: {exc}", severity="error")

    def action_open_editor(self) -> None:
        import os

        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
        if not editor:
            self.notify("No $EDITOR or $VISUAL configured in environment", severity="warning")
            return
        self.notify(f"External editor configured: {editor}", severity="information")

    def _clear_session(self) -> None:
        self._clear_chat_panel()
        self._reset_sidebar()
        self.notify("Session cleared")

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        _register_mixin_decorated_handlers(cls)


def _register_mixin_decorated_handlers(app_cls: type) -> None:
    """Populate ``app_cls._decorated_handlers`` with ``@on(...)`` methods from plain mixins.

    Textual's ``_MessagePumpMeta.__new__`` scans only ``class_dict`` of the
    MessagePump class itself, so ``@on(...)`` decorators on mixins inheriting
    from ``AgentAppProtocol`` (plain ``type``) are otherwise ignored at runtime.
    """
    handlers = app_cls.__dict__.get("_decorated_handlers")
    if handlers is None:
        handlers = {}
        app_cls._decorated_handlers = handlers  # type: ignore[attr-defined]

    seen_names: set[str] = set()
    for base in app_cls.__mro__:
        if base is object:
            continue
        is_message_pump_base = base is not app_cls and "_decorated_handlers" in base.__dict__
        for attr_name, value in base.__dict__.items():
            if attr_name in seen_names:
                continue
            seen_names.add(attr_name)
            if is_message_pump_base:
                continue
            if callable(value) and hasattr(value, "_textual_on"):
                for message_type, selectors in value._textual_on:
                    bucket = handlers.setdefault(message_type, [])
                    if not any(m is value for m, _ in bucket):
                        bucket.append((value, selectors))


_register_mixin_decorated_handlers(AgentApp)

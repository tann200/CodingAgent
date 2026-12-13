"""
AgentBridge: Connects the Textual UI to the backend via MessageBus.

Phase 5: The bridge subscribes exclusively through the typed MessageBus.
The ``publish()`` convenience method still uses the old EventBus for
outbound events (will be migrated in Phase 5c).

When src.core is available, creates a real MessageBus and EventBus.
Otherwise falls back to the MockEventBus so the mock UI/dev path keeps
working when ``src.core`` is unavailable.

Implements the full threading contract from §9 of the spec:
  _agent_lock, _cancel_event, _history_lock, send_prompt(), interrupt(),
  force_interrupt(), _run_agent(), _schedule_callback().

    History persistence: §15 — atomic JSON at get_data_dir()/tui_conversation_history.json
"""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from ._bridge_subscriptions import BridgeSubscriptionsMixin
from ._bridge_provider import BridgeProviderMixin
from ._bridge_tools import BridgeToolsMixin
from ._bridge_context import BridgeContextMixin
from ._bridge_session import BridgeSessionMixin
from ._bridge_agent import BridgeAgentMixin
from ._bridge_ui_services import BridgeUiServicesMixin

if TYPE_CHECKING:
    from tui.tui_src.ui.app import AgentApp
    from src.core.messaging import Event, EventHandler

try:
    from tui.tui_src.ui.logging import get_logger
except Exception:
    try:
        from .logging import get_logger
    except Exception:
        import logging

        def get_logger(name: str = "app") -> logging.Logger:
            return logging.getLogger(name)


logger = get_logger("bridge")

# TUI-02 (removed): _EVENT_MAP was a historical remapping table that mapped
# TUI subscription names to non-existent event names, causing 6 subscriptions
# to silently go unanswered (orchestrator.startup → system.startup,
# tool.execute.start → tool.call.start, etc.).  All bridge subscriptions now
# use the same event names the backend publishes, so the map is empty.


def _load_copilot_auth_module():
    """Use the backend's module identity and shared token-refresh lock."""
    from src.core.inference.adapters import github_copilot_auth

    return github_copilot_auth


def _make_scoped_buses() -> tuple[Any, Any, bool]:
    """Create a dedicated (EventBus, MessageBus, owns_typed_bus) pair for one AgentBridge.

    Scoping buses per AgentBridge prevents cross-talk between sequential or
    concurrent TUI sessions and avoids stale shut-down singleton state.
    Falls back to MockEventBus when ``src.core`` is unavailable (dev/mock mode).
    """
    try:
        from src.core.messaging.bus import MessageBus  # type: ignore[import]
        from src.core.orchestration.event_bus import EventBus  # type: ignore[import]

        typed_bus = MessageBus(max_queue_size=512, worker_threads=2)
        event_bus = EventBus(typed_bus=typed_bus)
        return event_bus, typed_bus, True
    except Exception:
        from tui.tui_src.ui.mock_eventbus import get_mock_event_bus

        return get_mock_event_bus(), None, False


def _get_orchestrator(app_obj):
    """Return the real Orchestrator if CodingAgentApp is present."""
    try:
        return getattr(app_obj, "orchestrator", None)
    except Exception:
        return None


def _make_orchestrator(
    working_dir: Optional[Path],
    event_bus,
    trusted: Optional[bool] = None,
    plugin_dir: Optional[Any] = None,
) -> tuple["Optional[Any]", "Optional[str]"]:
    """Create and return a real Orchestrator wired to *event_bus_.

    Returns ``(orchestrator, error)`` where ``error`` is:
      - ``None`` on success
      - ``"mock"`` when ``src.core`` is unavailable (dev/mock mode — expected)
      - an error string when ``src.core`` IS available but Orchestrator
        construction failed (production initialization failure — visible to user)

    DP-4: distinguishes mock/dev mode from production initialization failure
    so the latter can be surfaced as a visible error rather than silently
    falling back to mock mode.
    """
    try:
        from src.core.orchestration.orchestrator import Orchestrator  # type: ignore[import]
    except ImportError:
        # src.core not available at all — expected in dev/mock mode.
        return None, "mock"

    try:
        # HIST-01: Pass message_max_tokens=None so MessageManager acts as a
        # pure accumulator and never silently drops conversation turns.  The
        # default of 4 000 tokens is less than the system prompt alone (~4 500),
        # which caused _truncate_to_window to fire on every append and wipe
        # history on every follow-up message.  The context_builder already
        # handles fitting messages into the LLM's actual context window.
        orch = Orchestrator(
            working_dir=working_dir,
            event_bus=event_bus,
            message_max_tokens=None,
            trusted=trusted,
            plugin_dir=plugin_dir,
            defer_provider_probe=True,
        )
        return orch, None
    except Exception as exc:
        # src.core IS available but Orchestrator construction failed —
        # production initialization failure, not mock mode.
        logger.warning(f"_make_orchestrator: production init failed: {exc}")
        return None, str(exc)


# ── Mixin method index (for static analysis / test discovery) ────────────────
# BridgeSubscriptionsMixin:  setup_subscriptions, _seed_context_window_from_config, cleanup
# BridgeProviderMixin:       _publish_system_settings, _publish_active_provider_status,
#                            _check_provider_auth_on_startup, _on_orchestrator_startup,
#                            _on_system_settings, _on_provider_status, _on_models_list,
#                            _on_model_routing, _on_model_response, _on_model_token,
#                            _on_stream_chunk, _on_provider_context_window, get_fast_model
# BridgeToolsMixin:          _on_tool_start, _on_tool_finish, _on_tool_error,
#                            _on_delegation_start, _on_delegation_finish, _on_diff_preview,
#                            _on_file_modified, _on_file_deleted, _on_plan_progress,
#                            _on_plan_requested, _on_mcp_server_status,
#                            _on_tool_permission_required (tool.permission_required / spawn_permission_required),
#                            _on_doom_loop_detected, _on_agent_message,
#                            approve_plan, reject_plan, bash_approved, bash_denied,
#                            confirm_file_preview, reject_file_preview
# BridgeContextMixin:        _on_token_budget, _on_token_budget_warning,
#                            _on_context_degraded, _on_context_compacted,
#                            _on_task_queue_updated, _on_step_start, _on_step_finish,
#                            step.start, step.finish, mcp.server.status,
#                            _on_role_transition, _on_preview_pending, _on_git_branch,
#                            _on_retry_attempt, _on_retry_succeeded, _on_retry_failed,
#                            _on_session_new, _on_session_hydrated, _on_session_health,
#                            _on_ui_notification, _on_log_new, _on_usage_turn_summary,
#                            _on_subagent_cost, _get_active_context_length, compact_context
# BridgeSessionMixin:        load_history, _save_history, save_history, clear_history,
#                            undo_last_user_message, _get_prompt_history_path,
#                            load_prompt_history, update_prompt_history,
#                            publish_session_request, publish_session_new,
#                            start_new_session, restore_and_continue
# BridgeAgentMixin:          send_prompt, _run_agent, interrupt, force_interrupt,
#                            pop_pending_injections, get_turn_count, get_usage_totals
# BridgeUiServicesMixin:     path/credential/skill/snapshot/MCP/git adapters,
#                            reasoning/advisor/BTW helpers, publish_model_routing


class AgentBridge(
    BridgeSubscriptionsMixin,
    BridgeProviderMixin,
    BridgeToolsMixin,
    BridgeContextMixin,
    BridgeSessionMixin,
    BridgeAgentMixin,
    BridgeUiServicesMixin,
):
    """
    Wires the Textual app to the backend EventBus.
    Create one instance per app; call setup_subscriptions() on mount
    and cleanup() on unmount.
    """

    def __init__(self, app: "AgentApp", working_dir: Optional[Path] = None) -> None:
        self.app = app
        self._bus, self._typed_bus, self._owns_typed_bus = _make_scoped_buses()
        self._typed_subscriptions: list[tuple[type, Any]] = []

        # §9 threading contract
        self._agent_lock = threading.Lock()
        self._agent_running = False
        self._cancel_event = threading.Event()
        self._history_lock = threading.Lock()
        self.history: list[tuple[str, str]] = []
        # MID-INJ: Buffer for messages sent while the agent is running.
        # Consumed by perception_node via pop_pending_injections().
        self._pending_injections: list[str] = []

        # TUI-01: Use real Orchestrator wired to the real EventBus.
        # Try the app's orchestrator attribute first (legacy path), then
        # create one if missing.
        self._orchestrator = _get_orchestrator(app)
        self._init_failed = False
        self._init_error: Optional[str] = None
        if self._orchestrator is None:
            _wd = working_dir or (Path.cwd())
            _trusted = getattr(app, "_initial_trusted", None)
            _plugin_dir = getattr(app, "_initial_plugin_dir", None)
            self._orchestrator, _init_error = _make_orchestrator(
                _wd,
                self._bus,
                trusted=_trusted,
                plugin_dir=_plugin_dir,
            )
            # DP-4: distinguish mock/dev mode from production init failure.
            # "mock" means src.core is unavailable — expected, no visible error.
            # Any other error means production init failed — surface visibly.
            if _init_error is not None and _init_error != "mock":
                self._init_failed = True
                self._init_error = _init_error
                self._publish_init_failure(_init_error)

        self._working_dir: str = str(working_dir) if working_dir else ""
        self._continue_state: Optional[dict] = None

        # Thread pool for background agent runs (reuse threads, avoid per-call overhead)
        self._thread_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bridge")

        # AUTO-03: track active TUI role for system-prompt routing
        self._active_role: str = "lead_architect"
        self._deferred_init_done: bool = False

    def _publish_init_failure(self, error: str) -> None:
        """DP-4: Publish a visible failure when production orchestrator init fails.

        Posts a SessionHealthEvent and NotificationEvent so the user sees
        that the backend could not initialize, rather than silently falling
        back to mock mode where submissions would appear to work but do
        nothing.
        """
        try:
            from tui.tui_src.ui.bus import SessionHealthEvent, NotificationEvent

            self._post(
                SessionHealthEvent(
                    level="error",
                    title="Backend initialization failed",
                    message=(
                        f"The CodingAgent backend could not start: {error}. "
                        "Run /doctor to diagnose, or configure a provider in Settings."
                    ),
                )
            )
            self._post(
                NotificationEvent(
                    level="error",
                    message=f"Backend initialization failed: {error}",
                )
            )
        except Exception:
            # If we can't even post events, there's little more we can do.
            logger.debug(f"_publish_init_failure: could not post events: {error}")


    @property
    def active_role(self) -> str:
        """Get the active TUI execution role."""
        return self._active_role

    @active_role.setter
    def active_role(self, role: str) -> None:
        """Set the active TUI execution role."""
        self._active_role = str(role or "lead_architect")

    def set_active_role(self, role: str) -> None:
        """Set the active TUI execution role."""
        self._active_role = str(role or "lead_architect")

    def _ensure_deferred_init(self) -> None:
        """Run trusted-gated deferred init once per bridge lifetime.

        HIGH-11 fix: ``asyncio.run()`` raises ``RuntimeError`` when called
        from a thread that already has a running event loop (e.g. when
        Textual places coroutine scheduling state on a worker thread).  Use
        an explicit ``new_event_loop`` + ``run_until_complete`` + ``close``
        pattern instead — this is always safe from any thread and does not
        interfere with the main Textual event loop.
        """
        if self._deferred_init_done:
            return
        if self._orchestrator is None:
            self._deferred_init_done = True
            return
        try:
            if hasattr(self._orchestrator, "run_deferred_init_sync"):
                self._orchestrator.run_deferred_init_sync()
            else:
                from src.core.orchestration.deferred_init import (  # type: ignore[import]
                    run_deferred_init,
                )

                _loop = asyncio.new_event_loop()
                try:
                    _loop.run_until_complete(run_deferred_init(self._orchestrator))
                finally:
                    _loop.close()
        except Exception as exc:
            logger.debug(f"deferred_init skipped/failed: {exc}")
        finally:
            self._deferred_init_done = True

    # ── Scheduling UI updates from any thread ─────────────────────────────

    def _schedule_callback(self, fn: Callable, *args) -> None:
        """Thread-safe bridge to Textual's event loop (§9.6)."""
        if getattr(self, "_closed", False) or not getattr(self.app, "is_running", True):
            return

        def deliver() -> None:
            if not getattr(self, "_closed", False) and getattr(self.app, "is_running", True):
                fn(*args)

        try:
            loop = asyncio.get_running_loop()
            app_loop = getattr(self.app, "_loop", None)
            if loop is app_loop and app_loop is not None:
                # Already inside Textual's event loop thread
                loop.call_soon(deliver)
                return
            # Running loop belongs to a background worker thread
            self.app.call_from_thread(deliver)
        except RuntimeError:
            # Background thread without running loop — use Textual's thread-safe caller
            try:
                self.app.call_from_thread(deliver)
            except Exception as e:
                logger.warning(
                    "UI callback %s dropped: %s — UI may be desynced",
                    fn.__name__, e,
                )
        except Exception as e:
            logger.warning(
                "UI callback %s error: %s — UI may be desynced",
                fn.__name__, e,
            )

    # ── EventBus subscription management (§4.2) ──────────────────────────

    def _subscribe_typed(self, event_cls: type, handler: "EventHandler") -> None:
        """Register a typed subscription on the MessageBus (if available)."""
        if self._typed_bus is not None:
            self._typed_bus.subscribe(event_cls, handler)
            self._typed_subscriptions.append((event_cls, handler))

    def _post(self, msg) -> None:
        self._schedule_callback(self.app.post_message, msg)

    # ── Public read properties ────────────────────────────────────────────

    @property
    def working_dir(self) -> str:
        return self._working_dir

    @working_dir.setter
    def working_dir(self, value: str) -> None:
        self._working_dir = value

    def get_status(self) -> dict:
        """Return a snapshot of bridge/agent state for /status command."""
        orch = self._orchestrator
        task_id: str = "mock"
        if orch:
            get_tid = getattr(orch, "get_current_task_id", None)
            if callable(get_tid):
                try:
                    task_id = str(get_tid())
                except Exception:
                    pass
            else:
                task_id = str(getattr(orch, "current_task_id", "—"))

        provider = ""
        model = ""
        policy_dict: dict = {}
        route_dict: dict = {}

        try:
            from src.core.inference.effective_route import build_effective_route

            route_obj = build_effective_route(self._working_dir)
            route_dict = route_obj.to_dict()
        except Exception:
            route_obj = None

        if orch:
            try:
                from src.core.inference.provider_utils import resolve_provider_and_model

                p, m = resolve_provider_and_model(orch)
                if p:
                    provider = p
                if m:
                    model = m
            except Exception:
                pass
            if not provider:
                provider = getattr(orch, "_provider_name", "") or ""
            if not model:
                model = getattr(orch, "_model", "") or ""
            if not provider and route_obj is not None:
                provider = route_obj.provider.value
            if not model and route_obj is not None:
                model = route_obj.model.value
            try:
                from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy

                pol = resolve_runtime_policy(orch, model=model, provider=provider)
                policy_dict = pol.to_policy_dict()
            except Exception:
                pass
        else:
            if route_obj is not None:
                provider = route_obj.provider.value
                model = route_obj.model.value
                if model:
                    try:
                        from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy

                        pol = resolve_runtime_policy(model=model, provider=provider)
                        policy_dict = pol.to_policy_dict()
                    except Exception:
                        pass

        return {
            "running": self.is_running(),
            "task_id": task_id,
            "working_dir": self._working_dir,
            "history_len": len(self.history),
            "provider": provider,
            "model": model,
            "policy": policy_dict,
            "route": route_dict,
        }

    def is_running(self) -> bool:
        with self._agent_lock:
            return self._agent_running

    # ── Bus publish helper ────────────────────────────────────────────────

    def publish(self, event: str, payload: dict | None = None) -> None:
        if getattr(self, "_closed", False):
            return
        self._bus.publish(event, payload or {})

    def publish_typed(self, event: "Event") -> None:
        """Publish a typed event through EventBus so both MessageBus and core subscribers receive it."""
        if getattr(self, "_closed", False):
            return
        if hasattr(self._bus, "publish_typed"):
            self._bus.publish_typed(event)
        elif self._typed_bus is not None:
            self._typed_bus.publish(event)

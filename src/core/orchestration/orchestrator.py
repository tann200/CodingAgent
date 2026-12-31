"""Orchestrator that manages the agent runner, tool registry, preflight checks and execution.

This module provides:
- ToolRegistry: simple in-memory mapping of tools
- Orchestrator: wires ProviderManager events, publishes telemetry, performs non-blocking model checks
- Example builtin tools and example_registry helper
"""

from __future__ import annotations

import logging
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.orchestration.event_bus import EventBus, subscribe_stderr_fallback
from src.core.shutdown import ShutdownBudget, lifecycle_lock
from src.core.orchestration.approval_gate import close_gate_owner, gate_scope
from src.core.orchestration.orchestrator_config_reload import (
    unregister_config_reload_handlers,
)
from src.core.orchestration.work_summary import _generate_work_summary
from src.core.orchestration.tool_result_formatter import TOOL_RESULT_FORMATTERS
from src.core.orchestration.tool_constants import (
    WRITE_TOOLS_REQUIRING_READ,
    PERMISSION_REQUIRED_TOOLS,
    DRY_RUN_BLOCKED_TOOLS,
    _write_permission_audit,
)

# Backwards-compatible re-exports so external callers and tests can import
# these names directly from the orchestrator module.
__all__ = [
    "EventBus",
    "_generate_work_summary",
    "TOOL_RESULT_FORMATTERS",
    "WRITE_TOOLS_REQUIRING_READ",
    "PERMISSION_REQUIRED_TOOLS",
    "DRY_RUN_BLOCKED_TOOLS",
    "_write_permission_audit",
]

# Phase A: constants — re-exported for backward compatibility.

# tool_contracts — kept here so tests can patch orchestrator.get_tool_contract.
from src.core.orchestration.tool_contracts import get_tool_contract  # noqa: F401,E402
from src.core.orchestration.tool_contracts import ToolContract  # type: ignore[attr-defined]  # noqa: F401,E402


logger = logging.getLogger(__name__)

# Provider manager sync helper expected by tests to be reachable from orchestrator

# ── TUI-03/TUI-04: approval gate registries — moved to approval_gate.py ──────
# Re-exported here for backward compatibility (file_tools.py imports
# register_bash_gate and _bash_denied from this module).

# Phase B: ToolRegistry and example_registry live in their own modules.
# Re-exported here so existing callers (tests, main.py) continue to work.
from src.core.orchestration.tool_registry import ToolRegistry  # noqa: E402
from src.core.orchestration.registry_builder import example_registry  # noqa: E402

try:
    from src.core.inference.llm_manager import (
        _ensure_provider_manager_initialized_sync,
    )
except Exception:
    # Expose a benign fallback so tests can monkeypatch the symbol on the
    # orchestrator module without importing the full llm_manager.
    def _ensure_provider_manager_initialized_sync() -> None:  # type: ignore[misc]
        return None


class Orchestrator:
    # Attributes populated by bootstrap_orchestrator() or other runtime wiring.
    # Declared here so static type-checkers (pyright) know these attributes exist
    # even though they are assigned dynamically during bootstrap.
    msg_mgr: Any
    session_mgr: Any
    _usage_buffer: Dict[str, int]
    _step_snapshot_id: Optional[str]
    _current_snapshot_id: Optional[str]
    rollback_manager: Any
    current_role: Optional[str]
    active_role: Optional[str]
    cancel_event: Any
    session_store: Any
    _tool_executor: Any
    _graph_executor: Any
    # _normalize_tool_result is a method; do not shadow it with an attribute.
    _dry_run_log: Any
    _agent_mode: Any
    _plan_approval_event: Any
    _plan_approved: bool
    explore_mode: bool
    role_manager: Any
    _permission_gate: Any
    _permission_granted: bool
    preview_coordinator: Any
    # Plan mode controller (set during bootstrap)
    plan_mode: Any
    _plan_mode_approved: Any
    mcp_manager: Any
    lifecycle_manager: Any
    token_monitor: Any
    cost_tracker: Any
    trusted: Optional[bool]
    plugin_dir: Optional[Path]
    _deferred_init_done: bool
    _deferred_init_result: Any
    _deferred_loop: Any
    _deferred_loop_thread: Any
    model: Optional[str]
    _model_escalation_run_override: Optional[dict[str, str]]

    def __init__(
        self,
        adapter: Any = None,
        tool_registry: Optional[Any] = None,
        working_dir: Optional[str | Path] = None,
        allow_external_working_dir: bool = False,
        message_max_tokens: Optional[int] = 4000,
        deterministic: bool = False,
        seed: Optional[int] = None,
        event_bus: Optional["EventBus"] = None,
        dry_run: bool = False,
        trusted: Optional[bool] = None,
        plugin_dir: Optional[str | Path] = None,
        workflow_config: Optional[Any] = None,
        defer_provider_probe: bool = False,
        private: bool = False,
        answers_possible: bool = True,
    ):
        import os as _os

        self._dry_run = dry_run
        self._defer_provider_probe = bool(defer_provider_probe)
        self.private = bool(private) or (
            _os.environ.get("CODINGAGENT_PRIVATE", "").strip().lower()
            in ("1", "true", "yes")
        )
        # HL-2: can anyone answer this run?  The caller declares it: the TUI
        # and the worker say yes; --task headless says no.  A run without a
        # listener refuses approval gates and questions at once with the true
        # reason instead of waiting for an answer that cannot come.
        self.answers_possible = bool(answers_possible)
        self._adapter = adapter
        self.workflow_config = workflow_config
        self._provider_name = ""  # set during provider resolution
        self.model = None  # optional explicit run-scoped model override
        self.deterministic = bool(deterministic)
        self.seed = seed
        self.active_role = "operational"
        self.trusted = trusted
        self.plugin_dir = Path(plugin_dir) if plugin_dir else None
        self._deferred_init_done = False
        self._deferred_init_result = None
        self._closed = False
        self._gate_closed = threading.Event()
        self.tool_registry = tool_registry if tool_registry else example_registry()
        # TASK-09: Filter tool registry using the active permission context (set by
        # --allowed-tools / --deny-tool / --deny-prefix CLI flags in main.py).
        # SEC-03 (Nov28 audit): fail closed — if the deny filter cannot be applied
        # while restrictions are active, run with an empty registry instead of
        # keeping denied tools registered.
        try:
            from src.tools.permission_context import _ACTIVE_CONTEXT as _pctx

            if _pctx is not None and not _pctx.is_empty():
                _filtered = _pctx.filter_registry(self.tool_registry)
                if isinstance(_filtered, ToolRegistry):
                    self.tool_registry = _filtered
                else:
                    logger.error(
                        "Permission filter returned %s — failing closed with empty tool registry",
                        type(_filtered).__name__,
                    )
                    self.tool_registry = ToolRegistry()
        except Exception as _filter_exc:
            logger.error(
                "Permission filter failed closed (%s) — running with empty tool registry",
                _filter_exc,
            )
            self.tool_registry = ToolRegistry()
        if hasattr(self.tool_registry, "set_orchestrator"):
            self.tool_registry.set_orchestrator(self)
        # TUI-01: accept an externally-created EventBus (e.g. from AgentBridge)
        self._explicit_event_bus = event_bus is not None
        self.event_bus = event_bus if event_bus is not None else EventBus()
        # P2-T5: register stderr fallback for safety events so they are always
        # visible in headless/CLI mode (sandbox degradation, doom-loop detection).
        subscribe_stderr_fallback(self.event_bus)
        # Set working_dir and _allow_external now so bootstrap can use them
        self.working_dir = Path(working_dir) if working_dir else None
        self._allow_external = allow_external_working_dir  # boolified in bootstrap
        # bootstrap_orchestrator will populate many attributes (executors,
        # managers, coordinators).  We declare these at class-level so static
        # checkers know they exist; no runtime action needed here.

        # Delegate all remaining subsystem wiring to bootstrap
        from src.core.orchestration.orchestrator_bootstrap import bootstrap_orchestrator

        try:
            bootstrap_orchestrator(self, message_max_tokens)
        except Exception:
            self.close(timeout=1.0)
            raise

    def _ensure_deferred_loop(self) -> Any:
        """Lazily create a persistent daemon event loop when mcp_manager has none."""
        import asyncio
        import threading

        loop = getattr(self, "_deferred_loop", None)
        thread = getattr(self, "_deferred_loop_thread", None)
        if loop is not None and not loop.is_closed() and thread is not None and thread.is_alive():
            return loop

        loop = asyncio.new_event_loop()
        ready = threading.Event()

        def _runner() -> None:
            asyncio.set_event_loop(loop)
            loop.call_soon(ready.set)
            try:
                loop.run_forever()
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

        thread = threading.Thread(target=_runner, name="orch-deferred-loop", daemon=True)
        thread.start()
        ready.wait(timeout=5.0)
        self._deferred_loop = loop
        self._deferred_loop_thread = thread
        return loop

    def run_deferred_init_sync(self, trusted: Optional[bool] = None) -> Any:
        """Synchronously execute deferred initialization on a persistent event loop.

        TASK-21: Keeps the async event loop alive so MCP transports started
        during deferred initialization remain usable until ``Orchestrator.close()``.
        """
        if getattr(self, "_deferred_init_done", False):
            return getattr(self, "_deferred_init_result", None)

        import asyncio
        from src.core.orchestration.deferred_init import run_deferred_init

        effective_trust = (
            trusted if trusted is not None else getattr(self, "trusted", None)
        )
        coro = run_deferred_init(self, trusted=effective_trust)

        mcp_mgr = getattr(self, "mcp_manager", None)
        if mcp_mgr is not None and hasattr(mcp_mgr, "run_coro_sync"):
            result = mcp_mgr.run_coro_sync(coro)
        else:
            loop = self._ensure_deferred_loop()
            result = asyncio.run_coroutine_threadsafe(coro, loop).result()

        self._deferred_init_done = True
        self._deferred_init_result = result
        return result

    def get_workflow_config(self) -> Any:
        """Return the authoritative WorkflowConfig for this orchestrator."""
        if self.workflow_config is not None:
            return self.workflow_config
        from src.core.inference.workflow_selector import resolve_workflow_config

        self.workflow_config = resolve_workflow_config(self)
        return self.workflow_config

    # ------------------------------------------------------------------
    # ARCH-1: Property shims — delegate session state to self.session_mgr.
    # ------------------------------------------------------------------

    @property
    def _session_read_files(self) -> set:  # type: ignore[override]
        """Files read during the current task (delegated to session_mgr)."""
        try:
            return self.session_mgr.read_files
        except AttributeError:
            return self.__dict__.get("_session_read_files_fallback", set())

    @_session_read_files.setter
    def _session_read_files(self, value: set) -> None:
        try:
            self.session_mgr._read_files = value  # type: ignore[attr-defined]
        except AttributeError:
            self.__dict__["_session_read_files_fallback"] = value

    @property
    def _session_modified_files(self) -> set:  # type: ignore[override]
        """Files modified during the current task (delegated to session_mgr)."""
        try:
            return self.session_mgr.modified_files
        except AttributeError:
            return self.__dict__.get("_session_modified_files_fallback", set())

    @_session_modified_files.setter
    def _session_modified_files(self, value: set) -> None:
        try:
            self.session_mgr._modified_files = value  # type: ignore[attr-defined]
        except AttributeError:
            self.__dict__["_session_modified_files_fallback"] = value

    @property
    def _session_authored_files(self) -> set:  # type: ignore[override]
        """Files the session's own file tools wrote (delegated to session_mgr).

        D2: the knowledge set.  ``_session_modified_files`` keeps every
        changed file (checks, receipt, /undo); this one keeps only what a
        successful file tool wrote — a command's touch is not authorship.
        """
        try:
            return self.session_mgr.authored_files
        except AttributeError:
            return self.__dict__.get("_session_authored_files_fallback", set())

    @_session_authored_files.setter
    def _session_authored_files(self, value: set) -> None:
        try:
            self.session_mgr._authored_files = value  # type: ignore[attr-defined]
        except AttributeError:
            self.__dict__["_session_authored_files_fallback"] = value

    @property
    def _current_task_id(self) -> "Optional[str]":  # type: ignore[override]
        """Current task identifier (delegated to session_mgr)."""
        try:
            return self.session_mgr.task_id
        except AttributeError:
            return self.__dict__.get("__current_task_id_init")

    @_current_task_id.setter
    def _current_task_id(self, value: "Optional[str]") -> None:
        try:
            self.session_mgr.task_id = value
        except AttributeError:
            self.__dict__["__current_task_id_init"] = value

    def _publish_active_config(self):
        from src.core.orchestration.orchestrator_helpers import (
            _publish_active_config_impl,
        )

        return _publish_active_config_impl(self)

    @property
    def adapter(self):
        return self._adapter

    @adapter.setter
    def adapter(self, value):
        self._adapter = value
        self._publish_active_config()

    def get_budget_status(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Get current token budget status for UI display."""
        from src.core.orchestration.orchestrator_helpers import get_budget_status_impl

        return get_budget_status_impl(self, session_id)

    # HR-5: canonical dangerous-pattern list from _security.py.
    try:
        from src.tools._security import DANGEROUS_PATTERNS as _dp

        _BASH_DANGEROUS_PATTERNS: list = list(_dp)
    except Exception:  # pragma: no cover
        _BASH_DANGEROUS_PATTERNS = ["&&", "||", ";", "|", ">", "rm -rf", "git push"]

    def preflight_check(self, tool_call: Dict[str, Any]) -> Dict[str, Any]:
        from src.core.orchestration.tool_preflight import preflight_check_impl

        return preflight_check_impl(self, tool_call)

    def _compact_messages(self, messages: list) -> str:
        from src.core.orchestration.orchestrator_helpers import _compact_messages_impl

        return _compact_messages_impl(self, messages)

    def begin_step_transaction(self) -> str:
        from src.core.orchestration.orchestrator_helpers import (
            begin_step_transaction_impl,
        )

        return begin_step_transaction_impl(self)

    def commit_step_transaction(self) -> bool:
        from src.core.orchestration.orchestrator_helpers import (
            commit_step_transaction_impl,
        )

        with lifecycle_lock(self):
            closing = getattr(self, "_gate_closed", None)
            if getattr(self, "_closed", False) or (closing is not None and closing.is_set()):
                return False
        from src.core.orchestration.turn_undo import remember_step, step_files

        files = step_files(self)  # TUI-34: before the snapshot is deleted
        kept = commit_step_transaction_impl(self)
        if kept:
            remember_step(self, files)
        return kept

    def rollback_step_transaction(self) -> dict:
        from src.core.orchestration.orchestrator_helpers import (
            rollback_step_transaction_impl,
        )

        from src.core.orchestration.turn_undo import note_undone_step

        note_undone_step(self)
        return rollback_step_transaction_impl(self)

    def list_step_transaction_files(self) -> list[str]:
        from src.core.orchestration.orchestrator_helpers import (
            list_step_transaction_files_impl,
        )

        return list_step_transaction_files_impl(self)

    def _get_tool_timeout(self, tool_name: str) -> int:
        """Get timeout in seconds for a tool. T9: Tool Timeout Protection."""
        from src.core.orchestration.orchestrator_helpers import _get_tool_timeout_impl

        return _get_tool_timeout_impl(self, tool_name)

    def _normalize_tool_result(self, r: Any) -> Dict[str, Any]:
        """Ensure tool results conform to a minimal contract.

        Parameter name intentionally short (``r``) to match common test
        monkeypatch callables that use ``lambda r: ...``. This avoids a
        pyright false-positive about parameter-name mismatches when tests
        assign to this attribute.
        """
        from src.core.orchestration.orchestrator_helpers import (
            _normalize_tool_result_impl,
        )

        return _normalize_tool_result_impl(self, r)

    def execute_tool(self, tool_call: Dict[str, Any]) -> Dict[str, Any]:
        # Phase C: delegate to module-level function in tool_execution_pipeline.py
        from src.core.orchestration.tool_execution_pipeline import execute_tool_impl

        with gate_scope(self):
            if getattr(self, "_closed", False) or self._gate_closed.is_set():
                return {"ok": False, "error": "Orchestrator closed", "cancelled": True}
            return execute_tool_impl(self, tool_call)

    def _normalize_args(self, a: Any):
        from src.core.orchestration.execution_trace import _normalize_args_impl

        return _normalize_args_impl(self, a)

    def _append_execution_trace(self, entry: dict):
        from src.core.orchestration.execution_trace import _append_execution_trace_impl

        return _append_execution_trace_impl(self, entry)

    def flush_execution_trace(self):
        """Flush buffered trace entries to disk once per task (called by run_agent_once)."""
        from src.core.orchestration.execution_trace import flush_execution_trace_impl

        return flush_execution_trace_impl(self)

    def compact_context(self) -> bool:
        """S9-B: Immediately distill the current conversation history."""
        from src.core.orchestration.orchestrator_helpers import compact_context_impl

        return compact_context_impl(self)

    def _publish_session_changes(self):
        """Publish session changes to event bus for sidebar display."""
        self.session_mgr.publish_files_changed()

    def _flush_usage_buffer(self) -> None:
        """F17: Legacy flush method — delegates to SessionCostTracker."""
        from src.core.orchestration.orchestrator_helpers import _flush_usage_buffer_impl

        return _flush_usage_buffer_impl(self)

    def _create_session_snapshot(self) -> None:
        """Create a session snapshot for resume capability."""
        from src.core.orchestration.orchestrator_helpers import (
            _create_session_snapshot_impl,
        )

        return _create_session_snapshot_impl(self)

    def _ensure_working_dir(self):
        from src.core.orchestration.orchestrator_helpers import _ensure_working_dir_impl

        return _ensure_working_dir_impl(self)

    def _background_model_check(self):
        from src.core.orchestration.orchestrator_helpers import (
            _background_model_check_impl,
        )

        return _background_model_check_impl(self)

    def _publish_git_status(self) -> None:
        """TUI-07: Publish git.branch event so the TUI sidebar stays current."""
        from src.core.orchestration.orchestrator_helpers import _publish_git_status_impl

        return _publish_git_status_impl(self)

    def start_new_task(self) -> str:
        """Start a new task — delegates to task_lifecycle.start_new_task_impl."""
        from src.core.orchestration.task_lifecycle import start_new_task_impl

        return start_new_task_impl(self)

    def restore_continue_state(self, state: dict) -> None:
        """Restore continue state — delegates to task_lifecycle.restore_continue_state_impl."""
        from src.core.orchestration.task_lifecycle import restore_continue_state_impl

        return restore_continue_state_impl(self, state)

    def _sync_session_state(self) -> None:
        """Sync session state — delegates to task_lifecycle.sync_session_state_impl."""
        from src.core.orchestration.task_lifecycle import sync_session_state_impl

        return sync_session_state_impl(self)

    def get_current_task_id(self) -> Optional[str]:
        """Get the current task ID — delegates to task_lifecycle.get_current_task_id_impl."""
        from src.core.orchestration.task_lifecycle import get_current_task_id_impl

        return get_current_task_id_impl(self)

    def approve_plan(self) -> None:
        """Approve plan — delegates to task_lifecycle.approve_plan_impl."""
        from src.core.orchestration.task_lifecycle import approve_plan_impl

        return approve_plan_impl(self)

    def reject_plan(self) -> None:
        """Reject plan — delegates to task_lifecycle.reject_plan_impl."""
        from src.core.orchestration.task_lifecycle import reject_plan_impl

        return reject_plan_impl(self)

    async def wait_for_plan_approval(self) -> bool:
        """Suspend for plan approval — delegates to task_lifecycle.wait_for_plan_approval_impl."""
        from src.core.orchestration.task_lifecycle import wait_for_plan_approval_impl

        return await wait_for_plan_approval_impl(self)

    def get_tools_for_role(self, role: str) -> List[Dict[str, Any]]:
        """Return role-filtered tools — delegates to task_lifecycle.get_tools_for_role_impl."""
        from src.core.orchestration.task_lifecycle import get_tools_for_role_impl

        return get_tools_for_role_impl(self, role)

    def run_agent_once(
        self,
        system_prompt_name,
        messages,
        tools,
        cancel_event=None,
    ):
        """Invokes the native async AgentRunner state machine — delegates to inference_loop.run_agent_once_impl."""
        from src.core.orchestration.inference_loop import run_agent_once_impl

        with lifecycle_lock(self):
            if getattr(self, "_closed", False) or self._gate_closed.is_set():
                return {"ok": False, "status": "cancelled", "cancelled": True}
            # Embedded callers may start a run without the CLI/TUI session setup.
            # Allocate an actual task identity before any permission requests.
            if not self._current_task_id and not getattr(self, "session_id", None):
                self._current_task_id = uuid.uuid4().hex
                # FU23-H4: new embedded session identity — this is the session
                # boundary for embedded callers; re-capture the frozen memory
                # snapshot (fail-safe, never breaks the run).
                try:
                    from src.core.memory.frozen_snapshot import refresh_frozen_memory

                    refresh_frozen_memory()
                except Exception:
                    pass
            if cancel_event is None:
                cancel_event = threading.Event()
            self.cancel_event = cancel_event
        from src.core.orchestration.stopped_runs import noted_while_running

        with gate_scope(self), noted_while_running(self, messages):
            return run_agent_once_impl(
                self, system_prompt_name, messages, tools, cancel_event
            )

    # ------------------------------------------------------------------
    # S6-B: Provider family → prompt partial selection
    # ------------------------------------------------------------------

    # Re-export the map from provider_capabilities for backward compat
    from src.core.orchestration.provider_capabilities import (  # noqa: E402
        _PROVIDER_FAMILY_MAP,
    )

    def get_provider_capabilities(self) -> Dict[str, Any]:
        """Get provider capabilities — delegates to provider_capabilities module."""
        from src.core.orchestration.provider_capabilities import (
            get_provider_capabilities_impl,
        )

        return get_provider_capabilities_impl(self)

    def close(self, timeout: float = 5.0) -> None:
        """Release long-lived resources (subscriptions, executor pools, MCP).

        Resource waits share one deadline. Unfinished stops are recorded in
        ``_shutdown_incomplete``; timing out cannot terminate a Python thread.
        """
        budget = ShutdownBudget(timeout)

        # DP-1/3: Mark closed first so any in-flight callback rejects work
        # immediately.  This must happen before any slow shutdown step.
        with lifecycle_lock(self):
            if getattr(self, "_closed", False):
                return
            self._closed = True
            self._shutdown_incomplete = budget.incomplete
        # Signal in-flight runs to stop as early as possible.
        try:
            _ce = getattr(self, "cancel_event", None)
            if _ce is not None:
                _ce.set()
        except Exception:
            pass
        if hasattr(self, "_gate_closed"):
            from src.core.orchestration.pipeline.dispatch import cancel_owner_processes

            close_gate_owner(self._gate_closed)
            cancel_owner_processes(self._gate_closed)
        unregister_config_reload_handlers(self)
        _eb = getattr(self, "event_bus", None)
        try:
            _subs = getattr(self, "_event_bus_subscriptions", None)
            if _eb is not None and isinstance(_subs, list) and _subs:
                for _ev_name, _handler in list(_subs):
                    try:
                        _eb.unsubscribe(_ev_name, _handler)
                    except Exception:
                        pass
                _subs.clear()
        except Exception:
            pass
        try:
            _atexit_fn = getattr(self, "_atexit_shutdown_fn", None)
            if _atexit_fn is not None:
                import atexit as _atexit

                _atexit.unregister(_atexit_fn)
                self._atexit_shutdown_fn = None
        except Exception:
            pass

        def stop_executor(executor: Any) -> None:
            from concurrent.futures import ThreadPoolExecutor

            if isinstance(executor, ThreadPoolExecutor):
                executor.shutdown(wait=True, cancel_futures=True)
            else:
                executor.shutdown(wait=True)

        from functools import partial

        for name in ("_graph_executor", "_tool_executor"):
            executor = getattr(self, name, None)
            if executor is not None:
                budget.run(name, partial(stop_executor, executor))
        budget.join("session-title", getattr(self, "_session_title_thread", None))
        budget.join("model-check", getattr(self, "_model_check_thread", None))
        mcp = getattr(self, "mcp_manager", None)
        if mcp is not None:
            budget.run("mcp", lambda: mcp.stop_sync(timeout=budget.remaining()))
        # TASK-21: Tear down fallback deferred-init daemon loop if created.
        try:
            _dloop = getattr(self, "_deferred_loop", None)
            _dthread = getattr(self, "_deferred_loop_thread", None)
            self._deferred_loop = None
            self._deferred_loop_thread = None
            if _dloop is not None and not _dloop.is_closed():
                _dloop.call_soon_threadsafe(_dloop.stop)
            budget.join("deferred-loop", _dthread)
        except Exception:
            budget.failed("deferred-loop")

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

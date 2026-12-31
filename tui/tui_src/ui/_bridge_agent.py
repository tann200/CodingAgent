"""BridgeAgentMixin — agent run loop, interrupt, and usage accounting.

Contains: send_prompt, _run_agent, interrupt, force_interrupt,
pop_pending_injections, get_turn_count, get_usage_totals.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

from ._bridge_protocol import AgentBridgeProtocol
from .logging import get_logger

logger = get_logger("bridge")

# AUTO-03: Map TUI role names to CodingAgent system prompt names.
TUI_ROLE_TO_PROMPT: dict[str, str] = {
    "operational": "operational",  # build: reads, changes and runs
    "strategic": "strategic",  # Shift+Tab, plan: reads only
    "reviewer": "reviewer",
}


def _apply_autonomy_settings(merged_cfg: dict, role_cfg: dict) -> None:
    """AUTO-02/TG-8: apply the autonomy + permissive policy from the config chain.

    Role-level keys win over the merged (user/workspace) layers, matching the
    historical AUTO-02 precedence. ``CODINGAGENT_AUTONOMOUS_PERMISSIVE`` ORs
    with the resolved flag inside command_approval, so operator env overrides
    stay effective regardless of config. Untrusted workspaces cannot set
    either key (both are in _UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS).
    """
    from src.tools.tools_config import (
        set_autonomous,
        set_autonomous_permissive,
    )

    set_autonomous(bool(role_cfg.get("autonomous", merged_cfg.get("autonomous", False))))
    set_autonomous_permissive(
        bool(
            role_cfg.get(
                "autonomous_permissive", merged_cfg.get("autonomous_permissive", False)
            )
        )
    )


class BridgeAgentMixin(AgentBridgeProtocol):
    """Mixin providing agent execution, interrupt, and usage tracking."""

    #: What the user sent during this run and the model does not have yet.  The
    #: buffer next to it also holds refusals of the gate: those end with the run.
    _sent_during_run: tuple[str, ...] = ()

    def send_prompt(self, text: str) -> bool:
        """Thread-safe prompt submission.

        If the agent is currently running, the message is appended to the
        mid-run injection buffer so perception_node can pick it up on the
        next LLM round (OpenCode-style system-reminder injection).  Returns
        False in that case so the caller knows the message was buffered, not
        immediately dispatched.

        DP-4: Rejects submission when orchestrator initialization failed
        (production backend unavailable), preventing the user from sending
        prompts into a non-functional backend.
        """
        if getattr(self, "_init_failed", False):
            return False
        with self._agent_lock:
            if getattr(self, "_closed", False):
                return False
            if self._agent_running:  # type: ignore[has-type]
                # MID-INJ: buffer for mid-run injection
                self._pending_injections.append(text)
                self._sent_during_run += (text,)
                return False
            # A copied worker context may still hold the previous turn's fence.
            self._cancel_event = threading.Event()
            self._agent_running = True
            next_seq = int(getattr(self, "_run_seq", 0) or 0) + 1
            self._run_seq = next_seq
            self._pending_injections.clear()
            self._sent_during_run = ()
            pool = getattr(self, "_thread_pool", None)
            if pool is None:
                pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bridge")
                self._thread_pool = pool
            self.drop_undone()
            with self._history_lock:
                self.history.append(("user", text))
                try:
                    pool.submit(self._run_agent, text, next_seq)
                except RuntimeError:
                    self.history.pop()
                    self._agent_running = False
                    return False
        return True

    def _run_agent(self, text: str, run_seq: int = 0) -> None:
        """Run the agent on a background thread (§7.1)."""
        from tui.tui_src.ui.bus import (
            AgentFinalResponse,
            AgentRunningEvent,
            TaskLifecycleEvent,
            TaskReceiptEvent,
            WorkerError,
        )

        _logger = logger
        if run_seq <= 0:
            run_seq = int(getattr(self, "_run_seq", 0) or 0) + 1
            self._run_seq = run_seq
        _bus_token = None
        _sid_token = None
        _session_id = str(getattr(self.app, "_session_id", "") or "").strip()
        try:
            from src.core.orchestration.event_bus import (  # type: ignore[import]
                set_active_event_bus,
                set_session_id,
            )

            _bus_token = set_active_event_bus(self._bus)
            if _session_id and _session_id != "default":
                _sid_token = set_session_id(_session_id)
        except Exception:
            pass
        try:
            if getattr(self, "_closed", False):
                return
            self._post(AgentRunningEvent(running=True))
            self._post(
                TaskLifecycleEvent(
                    phase="starting",
                    elapsed_ms=0.0,
                    last_progress="running task",
                    action="Esc to cancel",
                    run_seq=run_seq,
                )
            )
            if self._orchestrator:
                self._ensure_deferred_init()
                if getattr(self, "_closed", False):
                    return
                # NOTE: start_new_task() is intentionally NOT called here — it
                # clears msg_mgr.messages, which would wipe conversation history
                # on every follow-up message.  start_new_task() is called only
                # from start_new_session() (triggered by /new).
                # AUTO-02: apply per-role autonomy settings before each run
                try:
                    from src.core.config_loader import (  # type: ignore[import]
                        load_merged_config,
                    )
                    from src.tools.tools_config import (  # type: ignore[import]
                        set_require_preview_confirmation,
                    )

                    _wdir = Path(self._working_dir) if self._working_dir else None
                    _merged_cfg = load_merged_config(_wdir)
                    _roles_cfg = _merged_cfg.get("roles") if isinstance(_merged_cfg, dict) else None
                    role_cfg = (
                        _roles_cfg.get(self._active_role, {})
                        if isinstance(_roles_cfg, dict)
                        and isinstance(_roles_cfg.get(self._active_role), dict)
                        else {}
                    )
                    _apply_autonomy_settings(
                        _merged_cfg if isinstance(_merged_cfg, dict) else {}, role_cfg
                    )
                    # PREV-1: Apply preview_confirmation flag from workspace config
                    set_require_preview_confirmation(
                        bool(_merged_cfg.get("preview_confirmation", False))
                    )
                    # Apply max_turns to the graph state (best-effort)
                    _max_turns = role_cfg.get("max_turns", _merged_cfg.get("max_turns", 50))
                except Exception as _rc_err:
                    _logger.debug(f"AUTO-02: role config apply failed: {_rc_err}")
                    _max_turns = 50

                # AUTO-03: map TUI role name to CodingAgent system-prompt name
                prompt_name = TUI_ROLE_TO_PROMPT.get(self._active_role, "operational")

                # Use public message-list API; fall back gracefully if shape differs
                msg_mgr = getattr(self._orchestrator, "msg_mgr", None) or getattr(
                    self._orchestrator, "message_manager", None
                )
                # Append the user message BEFORE reading the list so that
                # run_agent_once sees it as messages[-1] and sets task=text.
                self.begin_undoable_turn(text, run_seq, msg_mgr)
                if msg_mgr is not None:
                    msg_mgr.append("user", text)
                    messages = list(getattr(msg_mgr, "messages", []))
                elif callable(getattr(self._orchestrator, "get_messages", None)):
                    messages = list(self._orchestrator.get_messages())
                    messages.append({"role": "user", "content": text})
                else:
                    messages = [{"role": "user", "content": text}]
                if hasattr(self._orchestrator, "get_tools_for_role"):
                    tools = self._orchestrator.get_tools_for_role(prompt_name)
                elif hasattr(self._orchestrator, "get_tools") and callable(self._orchestrator.get_tools):
                    tools = self._orchestrator.get_tools()
                else:
                    tools = None
                self._orchestrator.active_role = prompt_name
                if _session_id and _session_id != "default":
                    cur_tid = getattr(self._orchestrator, "_current_task_id", None)
                    if not cur_tid or cur_tid == "default":
                        self._orchestrator._current_task_id = _session_id
                # MID-INJ: Attach self so inference_loop can expose
                # pop_pending_injections() to the graph via initial_state.
                self._orchestrator._injection_source = self
                self._orchestrator.stream_responses = {"1": True, "0": False}.get(os.getenv("CODINGAGENT_TUI_STREAM", ""), "auto")
                result = self._orchestrator.run_agent_once(
                    system_prompt_name=prompt_name,
                    messages=messages,
                    tools=tools,
                    cancel_event=self._cancel_event,
                )
                if getattr(self, "_closed", False):
                    return
                self._orchestrator.flush_execution_trace()
                # run_agent_once() returns {"assistant_message": ..., "work_summary": ...}
                # Keep fallbacks for "response" and "last_result" for backwards compat.
                content = (
                    result.get("assistant_message")
                    or result.get("response")
                    or (result.get("last_result") or {}).get("output", "")
                )
                if content:
                    with self._agent_lock:
                        if getattr(self, "_closed", False):
                            return
                        with self._history_lock:
                            self.history.append(("assistant", content))
                    self._save_history()
                    self._post(AgentFinalResponse(content=content, run_seq=run_seq))
                try:
                    from src.core.orchestration.task_receipt import (
                        action_hint_for_phase,
                        build_task_receipt,
                    )

                    receipt = (
                        dict(result["receipt"])
                        if isinstance(result, dict) and isinstance(result.get("receipt"), dict)
                        else build_task_receipt(
                            result=result if isinstance(result, dict) else {},
                            clock=getattr(self._orchestrator, "_lifecycle_clock", None),
                            task_id=str(getattr(self._orchestrator, "_current_task_id", "") or ""),
                            run_seq=run_seq,
                        )
                    )
                    receipt["run_seq"] = run_seq
                    timings = receipt.get("timings") or {}
                    outcome = str(receipt.get("outcome") or "blocked")
                    self._post(
                        TaskLifecycleEvent(
                            phase=outcome,
                            elapsed_ms=float(timings.get("total_ms") or 0.0),
                            last_progress=str(receipt.get("summary_line") or outcome),
                            action=action_hint_for_phase(outcome, outcome),
                            run_seq=run_seq,
                            task_id=str(receipt.get("task_id") or ""),
                        )
                    )
                    self._post(TaskReceiptEvent(receipt=receipt, run_seq=run_seq))
                except Exception as _rcpt_err:
                    _logger.debug(f"Task receipt emit skipped: {_rcpt_err}")
                # §10.4 — capture state for /continue.  Write via
                # call_from_thread so the Textual event-loop thread owns the
                # assignment and there is no data race.
                _r = result
                self._schedule_callback(
                    lambda r=_r, _app=self.app: setattr(_app, "_continue_state", r)
                )
            # else: mock mode — events come through the MockEventBus/dev path
        except Exception as exc:
            # Log full stack at ERROR level and preserve original behaviour.
            # SEC23-M7: pre-redact the exception text before it reaches the
            # log; fail closed if redaction is unavailable.
            try:
                from src.core.security.redaction import redact_secrets

                _safe_exc = redact_secrets(str(exc))
            except Exception:
                _safe_exc = f"{type(exc).__name__} [details hidden: redaction unavailable]"
            _logger.exception(f"Agent error: {_safe_exc}")
            self._post(WorkerError(message=_safe_exc, traceback=""))
        finally:
            try:
                from src.core.orchestration.event_bus import (  # type: ignore[import]
                    reset_active_event_bus,
                    reset_session_id,
                )

                if _sid_token is not None:
                    reset_session_id(_sid_token)
                if _bus_token is not None:
                    reset_active_event_bus(_bus_token)
            except Exception:
                pass
            with self._agent_lock:
                self._agent_running = False
                left = () if getattr(self, "_closed", False) else self._sent_during_run
                self._sent_during_run = ()
                self._pending_injections.clear()
                self.finish_undoable_turn()
                stopped = self._cancel_event.is_set()
            self._post(AgentRunningEvent(running=False, left=left, stopped=stopped))
            # TASK-05: persist session snapshot after each agent run so headless /
            # autonomous runs are captured even without a UI quit event.
            # FRAG-8: this runs on the background worker thread, so marshal the
            # write onto the Textual event loop via _schedule_callback rather
            # than touching self.app state directly (avoids use-after-shutdown
            # and races with the UI thread).
            self._schedule_callback(self.app._save_session_snapshot)

    def interrupt(self) -> None:
        """Single Escape — set cancel event (§9.4)."""
        self._cancel_event.set()

    def force_interrupt(self) -> None:
        """Keep the worker busy until cancellation and settlement complete."""
        from src.core.orchestration.approval_gate import cancel_owner_gates

        with self._agent_lock:
            self._cancel_event.set()
            owner = getattr(getattr(self, "_orchestrator", None), "_gate_closed", None)
            if owner is not None:
                cancel_owner_gates(owner)

    def pop_pending_injections(self) -> list[str]:
        """Return and clear all buffered mid-run messages (thread-safe)."""
        with self._agent_lock:
            msgs = list(self._pending_injections)
            self._pending_injections.clear()
            taken, self._sent_during_run = self._sent_during_run, ()
            if taken:
                with self._history_lock:
                    self.history.extend(("user", text) for text in taken)
        if taken:
            from tui.tui_src.ui.bus import MessagesTakenEvent

            self._post(MessagesTakenEvent(taken))
        return msgs

    def get_turn_count(self) -> int:
        """Return the current turn counter from the orchestrator's graph state.

        Falls back to 0 if the orchestrator is unavailable or the state key
        is not present (mock mode).
        """
        try:
            if self._orchestrator is None:
                return 0
            # The orchestrator exposes the latest state via _last_state or
            # the graph's current state; try several attribute names.
            for attr in ("_last_state", "_current_state", "_agent_state"):
                state = getattr(self._orchestrator, attr, None)
                if isinstance(state, dict) and "turn_count" in state:
                    return int(state["turn_count"] or 0)
            # Fallback: count message pairs in our local history
            with self._history_lock:
                assistant_msgs = sum(
                    1 for role, _ in self.history if role == "assistant"
                )
            return assistant_msgs
        except Exception:
            return 0

    def get_usage_totals(self) -> tuple[int, int]:
        """Return ``(input_tokens, output_tokens)`` accumulated this session.

        Reads from the orchestrator's token-budget monitor when available;
        falls back to (0, 0) in mock mode.
        """
        try:
            if self._orchestrator is None:
                return (0, 0)
            monitor = getattr(self._orchestrator, "token_monitor", None)
            if monitor is None:
                return (0, 0)
            task_id = (
                getattr(self._orchestrator, "_current_task_id", "default") or "default"
            )
            budget = monitor.get_budget(session_id=task_id)
            return (int(budget.prompt_tokens), int(budget.completion_tokens))
        except Exception:
            return (0, 0)

    def _on_agent_goes_on(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import GoesOnEvent

        self._post(GoesOnEvent(str(payload.get("reason") or "")))

    def _on_agent_status(self, payload: dict) -> None:
        """TUI-1: show the reviewer's status in the sidebar status line.

        The frontier loop publishes ``AgentStatus`` too, with the text of the
        task; only the reviewer's own events are shown here, in the existing
        ``#sb_status`` line and without a pop-up.  The next status — the
        settlement of a finished run or a new session — replaces it.
        """
        if str(payload.get("node") or "") != "reviewer":
            return
        text = str(payload.get("task") or "").strip()
        if not text:
            return
        try:
            self._schedule_callback(self.app._update_status_text, text)
            self._schedule_callback(self.app._say_status, text)
        except Exception:
            pass

"""Event-bus subscription helpers for the orchestrator bootstrap."""

from __future__ import annotations

from typing import Any

from src.core.logger import logger as guilogger
from src.core.orchestration.approval_gate import resolve_bash_gate, resolve_tool_gate


def _subscribe_tracked(orch: Any, event_name: str, handler: Any) -> None:
    """Subscribe on orch.event_bus and record the pair for clean teardown in Orchestrator.close()."""
    subs = getattr(orch, "_event_bus_subscriptions", None)
    if not isinstance(subs, list):
        subs = []
        setattr(orch, "_event_bus_subscriptions", subs)
    orch.event_bus.subscribe(event_name, handler)
    subs.append((event_name, handler))


def _register_provider_event_subscriptions(orch: Any) -> None:
    """Register provider-related event subscriptions."""

    def _on_provider_config_missing(payload: Any) -> None:
        guilogger.warning(f"Orchestrator detected missing provider config: {payload}")
        try:
            orch.event_bus.publish(
                "ui.notification",
                {
                    "level": "error",
                    "message": "No provider configured. Open settings to connect LM Studio or Ollama.",
                },
            )
        except Exception:
            pass

    def _on_provider_status_changed(payload: Any) -> None:
        guilogger.info(f"Orchestrator: provider status changed: {payload}")
        try:
            if isinstance(payload, dict) and payload.get("status") == "disconnected":
                orch.event_bus.publish(
                    "ui.notification",
                    {
                        "level": "warning",
                        "message": f"Provider {payload.get('provider')} is disconnected.",
                    },
                )
        except Exception:
            pass

    def _on_provider_model_missing(payload: Any) -> None:
        guilogger.warning(f"Provider model missing: {payload}")
        try:
            if isinstance(payload, dict):
                orch.event_bus.publish(
                    "ui.notification",
                    {
                        "level": "warning",
                        "message": f"Model {payload.get('requested')} missing on provider {payload.get('provider')}",
                    },
                )
        except Exception:
            pass

    try:
        _subscribe_tracked(orch, "provider.config.missing", _on_provider_config_missing)
        _subscribe_tracked(orch, "provider.status.changed", _on_provider_status_changed)
        _subscribe_tracked(orch, "provider.model.missing", _on_provider_model_missing)
    except Exception:
        pass

    def _on_models_probing_started(payload: Any) -> None:
        guilogger.info(f"Orchestrator: provider models probing started: {payload}")
        try:
            orch.event_bus.publish("orchestrator.models.check.started", payload)
        except Exception:
            pass

    def _on_models_probing_completed(payload: Any) -> None:
        guilogger.info(f"Orchestrator: provider models probing completed: {payload}")
        try:
            orch.event_bus.publish("orchestrator.models.check.completed", payload)
        except Exception:
            pass

    def _on_models_probing_failed(payload: Any) -> None:
        guilogger.error(f"Orchestrator: provider models probing failed: {payload}")
        try:
            orch.event_bus.publish("orchestrator.models.check.failed", payload)
        except Exception:
            pass

    try:
        _subscribe_tracked(
            orch, "provider.models.probing_started", _on_models_probing_started
        )
        _subscribe_tracked(
            orch, "provider.models.probing_completed", _on_models_probing_completed
        )
        _subscribe_tracked(
            orch, "provider.models.probing_failed", _on_models_probing_failed
        )
    except Exception:
        pass


def _register_session_hydration_subscription(orch: Any) -> None:
    """Register the session state hydration subscription."""
    import weakref as _weakref

    orch_ref = _weakref.ref(orch)

    def _on_session_request_state(payload: Any) -> None:
        try:
            inst = orch_ref()
            if inst is None or getattr(inst, "_closed", False):
                return
            session_id = payload.get("session_id") if isinstance(payload, dict) else None
            req_wd = payload.get("working_dir") if isinstance(payload, dict) else None
            if req_wd and getattr(inst, "working_dir", None):
                if str(req_wd) != str(inst.working_dir):
                    return
            history = []
            try:
                if hasattr(inst, "msg_mgr") and inst.msg_mgr:
                    history = list(inst.msg_mgr.messages or [])
            except Exception:
                pass
            inst.event_bus.publish(
                "session.hydrated",
                {
                    "session_id": session_id or getattr(inst, "_current_task_id", "default"),
                    "messageHistory": history,
                    "currentTask": getattr(inst, "_current_task", ""),
                    "workingDir": str(inst.working_dir),
                },
            )
        except Exception:
            pass

    try:
        _subscribe_tracked(orch, "session.request_state", _on_session_request_state)
    except Exception:
        pass


def _register_scheduler_distill_subscription(orch: Any) -> None:
    """Register the scheduler-triggered background distillation subscription."""

    def _on_scheduler_distill_request(payload: Any) -> None:
        try:
            import threading as _threading

            def _worker() -> None:
                try:
                    import contextlib as _cl
                    from src.core.memory.distiller import distill_context

                    _rt_cm: Any = _cl.nullcontext()
                    try:
                        from src.core.inference.llm_manager import active_runtime_context

                        _rt_adapter = getattr(orch, "adapter", None) or getattr(orch, "_adapter", None)
                        _rt_prov = getattr(orch, "_provider_name", None)
                        _rt_model = getattr(_rt_adapter, "default_model", None) if _rt_adapter is not None else None
                        if isinstance(_rt_prov, str) or (
                            _rt_adapter is not None and "MagicMock" not in type(_rt_adapter).__name__
                        ):
                            _rt_cm = active_runtime_context(
                                provider=_rt_prov if isinstance(_rt_prov, str) else None,
                                model=_rt_model if isinstance(_rt_model, str) else None,
                                adapter=_rt_adapter
                                if _rt_adapter is not None and "MagicMock" not in type(_rt_adapter).__name__
                                else None,
                            )
                    except Exception:
                        _rt_cm = _cl.nullcontext()

                    msgs = []
                    try:
                        msgs = list(getattr(orch, "msg_mgr").messages or [])
                    except Exception:
                        msgs = []
                    # TASK-24: Skip periodic background LLM distillation on short histories
                    # unless explicitly forced so short tasks never contend with
                    # local GPUs or generate unnecessary distillation traffic.
                    _src = (
                        payload.get("source")
                        if isinstance(payload, dict)
                        else getattr(payload, "source", None)
                    )
                    _force = isinstance(payload, dict) and bool(payload.get("force"))
                    if _src == "scheduler" and not _force and len(msgs) < 12:
                        return
                    try:
                        with _rt_cm:
                            distilled = distill_context(
                                msgs, working_dir=getattr(orch, "working_dir", None)
                            )
                        try:
                            if isinstance(distilled, dict) and (
                                "_compacted_history" in distilled
                            ):
                                compacted = distilled.get("_compacted_history")
                                if compacted is not None:
                                    try:
                                        if (
                                            hasattr(orch, "msg_mgr")
                                            and getattr(orch, "msg_mgr", None) is not None
                                        ):
                                            lock = getattr(orch.msg_mgr, "_lock", None) or getattr(orch, "_msg_mgr_lock", None)
                                            try:
                                                if lock:
                                                    with lock:
                                                        orch.msg_mgr.messages = list(compacted)
                                                else:
                                                    orch.msg_mgr.messages = list(compacted)
                                            except Exception:
                                                pass

                                            _orig_tok = None
                                            _new_tok = None
                                            _tokens_reduced = None
                                            try:
                                                from src.core.memory import distiller as _distiller

                                                try:
                                                    _orig_tok = _distiller._estimate_tokens(msgs or [])
                                                except Exception:
                                                    _orig_tok = None
                                                try:
                                                    _new_tok = _distiller._estimate_tokens(compacted or [])
                                                except Exception:
                                                    _new_tok = None
                                                if _orig_tok is not None and _new_tok is not None:
                                                    _tokens_reduced = _orig_tok - _new_tok
                                            except Exception:
                                                _orig_tok = _new_tok = _tokens_reduced = None

                                            try:
                                                orch.event_bus.publish(
                                                    "message.compaction_applied",
                                                    {
                                                        "source": "scheduler",
                                                        "original_count": len(msgs),
                                                        "new_count": len(compacted),
                                                        "dropped_count": max(0, len(msgs) - len(compacted)),
                                                        "original_tokens": _orig_tok,
                                                        "new_tokens": _new_tok,
                                                        "tokens_reduced": _tokens_reduced,
                                                    },
                                                )
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                        except Exception:
                            pass

                        try:
                            orch.event_bus.publish(
                                "scheduler.distill_completed", {"source": "scheduler"}
                            )
                        except Exception:
                            pass
                    except Exception as _e:
                        try:
                            guilogger.warning(f"scheduler.distill_request failed: {_e}")
                        except Exception:
                            pass
                except Exception:
                    try:
                        guilogger.warning("scheduler.distill_request unexpected error")
                    except Exception:
                        pass

            _t = _threading.Thread(target=_worker, daemon=True)
            _t.start()
        except Exception:
            try:
                guilogger.warning(
                    "Orchestrator: failed to handle scheduler.distill_request"
                )
            except Exception:
                pass

    try:
        _subscribe_tracked(orch, "scheduler.distill_request", _on_scheduler_distill_request)
    except Exception:
        pass


def _register_permission_gate_subscriptions(orch: Any) -> None:
    """Register tool-permission gate event subscriptions."""

    def _gate_session(payload: Any) -> str:
        """Return the event's session ID, or an empty string when absent.

        An empty string is treated as an unspecified session by the gate
        registry, preserving legacy publishers that omit ``session_id``.
        """
        if not isinstance(payload, dict):
            return ""
        return str(payload.get("session_id") or "")

    def _gate_action_digest(payload: Any) -> str:
        """Return the action digest echoed by the approval event."""
        if not isinstance(payload, dict):
            return ""
        return str(payload.get("action_digest") or "")

    def _on_tool_permission_granted(payload: Any) -> None:
        _tid = str(payload.get("tool_id", "")) if isinstance(payload, dict) else ""
        resolved = bool(_tid) and resolve_tool_gate(
            _tid,
            approved=True,
            session_id=_gate_session(payload),
            action_digest=_gate_action_digest(payload),
        )
        if not resolved:
            guilogger.warning(
                "Ignoring tool.permission_granted for unknown or foreign gate %r", _tid
            )
            return
        gate = orch._permission_gate
        if gate is not None:
            orch._permission_granted = True
            gate.set()

    def _on_tool_permission_denied(payload: Any) -> None:
        _tid = str(payload.get("tool_id", "")) if isinstance(payload, dict) else ""
        resolved = bool(_tid) and resolve_tool_gate(
            _tid,
            approved=False,
            session_id=_gate_session(payload),
            action_digest=_gate_action_digest(payload),
        )
        if not resolved:
            guilogger.warning(
                "Ignoring tool.permission_denied for unknown or foreign gate %r", _tid
            )
            return
        gate = orch._permission_gate
        if gate is not None:
            orch._permission_granted = False
            gate.set()

    def _on_denial_feedback(payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        feedback = payload.get("feedback", "")
        tool_id = payload.get("tool_id", "")
        if feedback and tool_id:
            try:
                denial_msg = f"Tool permission denied. Reason: {feedback}"
                # SPEC-P2.4: Append denial feedback to message manager so model receives the operator's reason
                msg_mgr = getattr(orch, "msg_mgr", None) or getattr(orch, "message_manager", None)
                if msg_mgr is not None and hasattr(msg_mgr, "append"):
                    msg_mgr.append("user", denial_msg)

                # Also buffer into mid-run injection source so active loop picks it up immediately
                inj_source = getattr(orch, "_injection_source", None)
                if inj_source is not None and hasattr(inj_source, "_pending_injections"):
                    inj_lock = getattr(inj_source, "_agent_lock", None)
                    if inj_lock is not None and hasattr(inj_lock, "__enter__"):
                        with inj_lock:
                            inj_source._pending_injections.append(denial_msg)
                    else:
                        inj_source._pending_injections.append(denial_msg)

                if hasattr(orch, "state") and isinstance(getattr(orch, "state"), dict) and "history" in orch.state:
                    orch.state["history"].append(
                        ("system", denial_msg)
                    )
                guilogger.info(
                    f"denial_feedback: added to agent context (tool_id={tool_id})"
                )
            except Exception as e:
                guilogger.warning(f"denial_feedback: failed to add to context: {e}")

    try:
        _subscribe_tracked(orch, "tool.permission_granted", _on_tool_permission_granted)
        _subscribe_tracked(orch, "tool.permission_denied", _on_tool_permission_denied)
        _subscribe_tracked(orch, "tool.denial_feedback", _on_denial_feedback)
    except Exception:
        pass


def _register_bash_approval_subscriptions(orch: Any) -> None:
    """Register bash approval event subscriptions from the TUI."""

    def _gate_session(payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        return str(payload.get("session_id") or "")

    def _gate_action_digest(payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        return str(payload.get("action_digest") or "")

    def _on_bash_approval_granted(payload: Any) -> None:
        _tid = str(payload.get("tool_id", "")) if isinstance(payload, dict) else ""
        if not _tid or not resolve_bash_gate(
            _tid,
            approved=True,
            session_id=_gate_session(payload),
            action_digest=_gate_action_digest(payload),
        ):
            guilogger.warning(
                "Ignoring bash.approval_granted for unknown or foreign gate %r", _tid
            )

    def _on_bash_approval_denied(payload: Any) -> None:
        _tid = str(payload.get("tool_id", "")) if isinstance(payload, dict) else ""
        if not _tid or not resolve_bash_gate(
            _tid,
            approved=False,
            session_id=_gate_session(payload),
            action_digest=_gate_action_digest(payload),
        ):
            guilogger.warning(
                "Ignoring bash.approval_denied for unknown or foreign gate %r", _tid
            )

    try:
        _subscribe_tracked(orch, "bash.approval_granted", _on_bash_approval_granted)
        _subscribe_tracked(orch, "bash.approval_denied", _on_bash_approval_denied)
    except Exception:
        pass


def _init_event_subscriptions(orch: Any) -> None:
    """Register all event-bus subscribers (provider, session, permission, bash)."""

    _register_provider_event_subscriptions(orch)
    _register_session_hydration_subscription(orch)
    _register_scheduler_distill_subscription(orch)
    _register_permission_gate_subscriptions(orch)
    _register_bash_approval_subscriptions(orch)

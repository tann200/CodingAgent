"""Event-bus subscription helpers for the orchestrator bootstrap."""

from __future__ import annotations

from typing import Any

from src.core.logger import logger as guilogger
from src.core.memory.session_ids import resolve_session_id
from src.core.orchestration.approval_gate import resolve_bash_gate, resolve_tool_gate


def _subscribe_tracked(orch: Any, event_name: str, handler: Any) -> None:
    """Subscribe on orch.event_bus and record the pair for clean teardown in Orchestrator.close()."""
    subs = getattr(orch, "_event_bus_subscriptions", None)
    if not isinstance(subs, list):
        subs = []
        orch._event_bus_subscriptions = subs
    orch.event_bus.subscribe(event_name, handler)
    subs.append((event_name, handler))


def _is_chosen(provider: Any) -> bool:
    """The background asks every known server; only silence of the chosen one matters to the user."""
    from src.core.inference.llm_manager import get_provider_manager
    from src.core.inference.provider_config import canonical_provider_name

    active = str(get_provider_manager().get_active_provider_name() or "")
    return not active or canonical_provider_name(str(provider or "")) == canonical_provider_name(active)


def _register_provider_event_subscriptions(orch: Any) -> None:
    """Register provider-related event subscriptions."""

    def _on_provider_config_missing(payload: Any) -> None:
        guilogger.warning(f"Orchestrator detected missing provider config: {payload}")
        try:
            orch.event_bus.publish(
                "ui.notification",
                {
                    "level": "error",
                    "message": "No provider configured. Open settings to connect a provider.",
                },
            )
        except Exception:
            pass

    def _on_provider_status_changed(payload: Any) -> None:
        guilogger.info(f"Orchestrator: provider status changed: {payload}")
        try:
            if isinstance(payload, dict) and payload.get("status") == "disconnected" and _is_chosen(payload.get("provider")):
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
                    "session_id": resolve_session_id(
                        session_id or getattr(inst, "_current_task_id", None),
                        context="event-subscriptions",
                    ),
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

                if hasattr(orch, "state") and isinstance(orch.state, dict) and "history" in orch.state:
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
    _register_permission_gate_subscriptions(orch)
    _register_bash_approval_subscriptions(orch)

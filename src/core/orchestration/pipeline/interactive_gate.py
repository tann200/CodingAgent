"""Tool execution pipeline — Stage 2 (interactive approval gate).

Split from ``permissions.py`` to keep the pipeline modules inside the
400-LOC ratchet.  Owns the interactive half of the approval gate: the
session/digest-bound registration, the ``ToolPermissionRequired``
announcement, the wait for the answer, and the outcome reconciliation
(allow vs. deny).  The policy/autonomous reconciliation rules stay in
``permissions.py``; this module only runs the gate once they demand it.
"""

from __future__ import annotations

import logging
import sys
from typing import Any, Dict, Optional

from src.core.messaging.event_types import ToolPermissionRequired
from src.core.orchestration.pipeline.permissions import APPROVAL_TIMEOUT_SECONDS
from src.core.orchestration.tool_constants import get_effective_workdir

logger = logging.getLogger("src.core.orchestration.tool_execution_pipeline")

try:
    from src.core.logger import logger as guilogger
except Exception:
    guilogger = logger  # type: ignore[assignment]

try:
    from src.core.orchestration.approval_gate import (
        discard_tool_denied,
        is_tool_denied,
        record_approved_bash_digest,
        register_tool_gate,
    )
except Exception:

    def register_tool_gate(tool_id: str, session_id: str = "", action_digest: str = "") -> Any:  # type: ignore[misc]
        return None

    def is_tool_denied(tool_id: str, session_id: str = "", action_digest: str = "") -> bool:  # type: ignore[misc]
        return False

    def discard_tool_denied(tool_id: str) -> None:
        pass

    def record_approved_bash_digest(digest: str) -> None:
        pass


def _run_interactive_gate(
    orch: Any,
    name: str,
    args: dict,
    tool_call_id: str,
) -> Optional[Dict[str, Any]]:
    """Run the interactive approval gate; ``None`` means the call may proceed."""
    _pipe_mod = sys.modules.get("src.core.orchestration.tool_execution_pipeline")
    _reg_gate = getattr(_pipe_mod, "register_tool_gate", register_tool_gate)
    _is_denied = getattr(_pipe_mod, "is_tool_denied", is_tool_denied)
    _discard_denied = getattr(_pipe_mod, "discard_tool_denied", discard_tool_denied)
    _timeout = getattr(_pipe_mod, "APPROVAL_TIMEOUT_SECONDS", APPROVAL_TIMEOUT_SECONDS)

    gate_event = None
    try:
        from src.core.orchestration.graph.policy import compute_action_digest
        from src.core.security.redaction import redact_data as _redact_gate

        _display_args = _redact_gate({k: str(v)[:200] for k, v in args.items() if k != "content"})
        if name == "bash":
            from src.tools.command_approval import compute_bash_action_digest

            _gate_digest = compute_bash_action_digest(
                args.get("command", ""),
                workdir=args.get("workdir") or get_effective_workdir(orch),
            )
        else:
            _gate_digest = compute_action_digest(name, args)
        _gate_sid = str(getattr(orch, "_current_task_id", None) or getattr(orch, "session_id", None) or "")
        if not _gate_sid:
            return {"ok": False, "error": "Approval requires an active session."}
        gate_event = _reg_gate(tool_call_id, session_id=_gate_sid, action_digest=_gate_digest)
        orch.event_bus.publish_typed(
            ToolPermissionRequired(
                tool=name,
                args=_display_args,
                tool_id=tool_call_id,
                action_digest=_gate_digest,
            )
        )
    except Exception as perm_exc:
        guilogger.error(f"Permission gate error for '{name}' (fail-closed): {perm_exc}")
        return {"ok": False, "error": f"Permission gate unavailable for '{name}'."}

    granted = False
    try:
        if gate_event is not None and hasattr(gate_event, "wait"):
            granted = bool(gate_event.wait(timeout=_timeout))
        else:
            guilogger.error(f"Permission gate event unavailable for '{name}' (fail-closed)")
            granted = False
    except Exception:
        granted = False

    denied = True
    try:
        try:
            denied = bool(_is_denied(tool_call_id, session_id=_gate_sid, action_digest=_gate_digest))
        except TypeError:
            denied = bool(_is_denied(tool_call_id, action_digest=_gate_digest))
    except Exception:
        denied = True

    try:
        _discard_denied(tool_call_id)
    except Exception:
        pass

    if not granted or denied:
        return {"ok": False, "error": f"Tool '{name}' was denied by the user."}

    # Interactive Allow for this exact bash command: record the digest so the
    # tool dispatch honors it (Gate 3 `-c` relaxation). Only this path writes.
    if name == "bash":
        record_approved_bash_digest(_gate_digest)
    return None

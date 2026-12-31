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
import shlex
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


_SHOWN = 8000


def _whole(value: str) -> str:
    """The text a person decides about. It is never cut without saying so: the end of a command matters most."""
    text = str(value)
    return text if len(text) <= _SHOWN else f"{text[:_SHOWN]}\n[NOT SHOWN: {len(text) - _SHOWN} more characters]"


def _record_approved(orch: Any, args: dict) -> None:
    """The command and each part of a chain: the checks further on see the parts."""
    from src.tools.bash_security import split_shell_segments
    from src.tools.command_approval import compute_bash_action_digest

    command = str(args.get("command", ""))
    workdir = args.get("workdir") or get_effective_workdir(orch)
    record_approved_bash_digest(compute_bash_action_digest(command, workdir=workdir))
    try:
        parts = split_shell_segments(command)[0]
    except ValueError:
        return
    for words in parts:
        record_approved_bash_digest(compute_bash_action_digest(shlex.join(words), workdir=workdir))


def without_asking(orch: Any, name: str, args: dict, *, asked_by_rule: bool) -> bool:
    """What the user allowed for the session, and looks into the project, need no question (TUI-26).

    Only the question falls away: the checks of the tools and the sandbox still decide.
    """
    from src.core.orchestration.pipeline.permissions import _has_external_workdir
    from src.tools import session_approvals
    from src.tools.typed_command import is_typed

    command = str(args.get("command", "")) if name == "bash" else ""
    if is_typed(command):  # TUI-35: the one who would be asked has typed it
        _record_approved(orch, args)
        return True
    if _has_external_workdir(orch, args) and not session_approvals.turbo():
        return False
    if session_approvals.allowed(name, command):
        if name == "bash":
            _record_approved(orch, args)
        return True
    workdir = args.get("workdir") or get_effective_workdir(orch)
    return name == "bash" and not asked_by_rule and session_approvals.only_reads(command, workdir)


def _run_interactive_gate(
    orch: Any,
    name: str,
    args: dict,
    tool_call_id: str,
) -> Optional[Dict[str, Any]]:
    """Run the interactive approval gate; ``None`` means the call may proceed."""
    # HL-2: the caller declared that nobody can answer this run.  Refuse at
    # once with the true reason instead of waiting for an answer that cannot
    # come and blaming the user for it.  The policy and autonomous rules in
    # permissions.py already had their say before this module is reached;
    # this stays a refusal, never an allowance.
    if not getattr(orch, "answers_possible", True):
        from src.tools.command_approval import format_no_listener_denial

        return {"ok": False, "error": format_no_listener_denial(name)}

    _pipe_mod = sys.modules.get("src.core.orchestration.tool_execution_pipeline")
    _reg_gate = getattr(_pipe_mod, "register_tool_gate", register_tool_gate)
    _is_denied = getattr(_pipe_mod, "is_tool_denied", is_tool_denied)
    _discard_denied = getattr(_pipe_mod, "discard_tool_denied", discard_tool_denied)
    _timeout = getattr(_pipe_mod, "APPROVAL_TIMEOUT_SECONDS", APPROVAL_TIMEOUT_SECONDS)

    gate_event = None
    try:
        from src.core.orchestration.graph.policy import compute_action_digest
        from src.core.security.redaction import redact_data as _redact_gate

        _display_args = {
            key: _whole(value) for key, value in _redact_gate({k: str(v) for k, v in args.items() if k != "content"}).items()
        }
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
    gate_ran = gate_event is not None and hasattr(gate_event, "wait")
    try:
        if gate_ran:
            granted = bool(gate_event.wait(timeout=_timeout))
        else:
            guilogger.error(f"Permission gate event unavailable for '{name}' (fail-closed)")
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
        # HL-2: "denied by the user" stays reserved for a real denial.  A
        # wait that ended without a decision is nobody-answered, not a
        # user denial.
        if denied:
            error = f"Tool '{name}' was denied by the user."
        elif gate_ran:
            error = (
                f"Tool '{name}' was not approved: nobody answered within the "
                "approval time limit."
            )
        else:
            error = f"Tool '{name}' was not approved (permission gate unavailable)."
        return {"ok": False, "error": error}

    # Interactive Allow for this exact bash command: record the digest so the
    # tool dispatch honors it (Gate 3 `-c` relaxation). Only this path writes.
    if name == "bash":
        _record_approved(orch, args)
    return None

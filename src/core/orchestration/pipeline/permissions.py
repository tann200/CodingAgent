"""Tool execution pipeline — Stage 2: Permissions & policy guards.

Owns plan-mode, explore-mode, permission-mode, workdir confinement,
per-agent permission overrides, and the autonomous approval rules.  The
interactive gate wait lives in ``interactive_gate.py`` (size-ratchet split).
"""

from __future__ import annotations

import logging
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Collection, Dict, Optional

from src.core.orchestration.tool_constants import (
    _ACTIVE_WORKDIR_CTX,  # noqa: F401
    _LETHAL_TRIFECTA_MUTATING_TOOLS,  # noqa: F401
    _READONLY_INGESTION_ROLES,  # noqa: F401
    PERM_ORDER as _PERM_ORDER,
    PERMISSION_REQUIRED_TOOLS,
    _write_permission_audit,
    assert_lethal_trifecta_isolated,  # noqa: F401
    get_effective_workdir as get_effective_workdir,
)

logger = logging.getLogger("src.core.orchestration.tool_execution_pipeline")

try:
    from src.core.logger import logger as guilogger
except Exception:
    guilogger = logger  # type: ignore[assignment]

try:
    # clear_approved_bash_digests is still used at the top of every gate call;
    # the rest stay imported for the tool_execution_pipeline re-export chain
    # and for tests that patch the names on this module (the interactive wait
    # itself moved to interactive_gate.py).
    from src.core.orchestration.approval_gate import (
        clear_approved_bash_digests,
        discard_tool_denied,  # noqa: F401
        is_tool_denied,  # noqa: F401
        record_approved_bash_digest,  # noqa: F401
        register_tool_gate,  # noqa: F401
    )
except Exception:

    def register_tool_gate(tool_id: str, session_id: str = "", action_digest: str = "") -> Any:  # type: ignore[misc]
        return None

    def is_tool_denied(tool_id: str, session_id: str = "", action_digest: str = "") -> bool:  # type: ignore[misc]
        return False

    def discard_tool_denied(tool_id: str) -> None:
        pass

    def clear_approved_bash_digests() -> None:
        pass

    def record_approved_bash_digest(digest: str) -> None:
        pass


APPROVAL_TIMEOUT_SECONDS: float = 120.0

_ACTIVE_AGENT_CTX: ContextVar[Optional[Any]] = ContextVar(
    "_ACTIVE_AGENT_CTX", default=None
)


def _check_plan_mode_guard(orch: Any, name: str, args: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """Block write tools when plan mode is active and not yet approved.

    TUI-9: a write that only touches a plan document is not blocked.
    """
    try:
        from src.core.orchestration.plan_mode import (
            PlanMode,
            writes_only_plan_document,
        )

        plan_mode = getattr(orch, "plan_mode", None)
        if (
            plan_mode
            and getattr(plan_mode, "enabled", False)
            and name in PlanMode.BLOCKED_TOOLS
        ):
            if getattr(orch, "_plan_mode_approved", None) is not True:
                if writes_only_plan_document(name, args):
                    return None
                return {
                    "ok": False,
                    "error": (
                        f"Tool '{name}' is blocked: the current plan has not been "
                        "approved yet. Await user approval before making file changes."
                    ),
                }
    except Exception as exc:
        logger.error("plan mode security check failed for %r: %s", name, exc)
        return {
            "ok": False,
            "error": f"Security check (plan-mode) failed closed: {exc}",
        }
    return None


def _check_explore_mode_guard(orch: Any, name: str) -> Optional[Dict[str, Any]]:
    """Block non-read-only tools when explore mode is active."""
    if not getattr(orch, "explore_mode", False):
        return None

    try:
        from src.core.orchestration.role_config import is_tool_allowed_for_role

        if not is_tool_allowed_for_role(name, "analyst"):
            return {
                "ok": False,
                "error": (
                    f"Explore mode is active: tool '{name}' is not permitted. "
                    "Only read-only exploration tools (read_file, glob, grep, "
                    "find_symbol, bash, etc.) are allowed in explore mode."
                ),
            }
    except Exception as exc:
        logger.error("explore mode security check failed for %r: %s", name, exc)
        return {
            "ok": False,
            "error": f"Security check (explore-mode) failed closed: {exc}",
        }
    return None


def _check_permission_mode_guard(orch: Any, name: str, args: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """Block tools that exceed the active permission mode."""
    try:
        from src.tools.tools_config import (
            autonomous_command_allowed, get_active_permission_mode, get_tool_permission, is_autonomous,
        )
        active_mode = get_active_permission_mode()
        if active_mode is not None:
            tool_perm = get_tool_permission(name)
            active_val = getattr(active_mode, "value", str(active_mode))
            tool_val = getattr(tool_perm, "value", str(tool_perm))
            if _PERM_ORDER.get(tool_val, 4) > _PERM_ORDER.get(active_val, 4):
                # Allow verbatim workdir-bound --autonomous-approve-bash in workspace_write (never read_only).
                if (
                    name == "bash" and active_val == "workspace_write" and is_autonomous()
                    and isinstance(args, dict)
                    and autonomous_command_allowed(
                        args.get("command", ""),
                        workdir=args.get("workdir") or get_effective_workdir(orch),
                    )
                ):
                    return None
                return {"ok": False, "error": f"Tool '{name}' requires '{tool_val}' permission but active permission mode is '{active_val}'."}
    except Exception as exc:
        logger.error("permission mode security check failed for %r: %s", name, exc)
        return {"ok": False, "error": f"Security check (permission-mode) failed closed: {exc}"}
    return None


def _check_workdir_confinement(
    orch: Any,
    name: str,
    args: dict,
    *,
    permission_required_tools: Optional[Collection[str]] = None,
) -> bool:
    """Return True when the tool call requires explicit approval."""
    req_tools = (
        PERMISSION_REQUIRED_TOOLS
        if permission_required_tools is None
        else permission_required_tools
    )
    needs_gate = name in req_tools
    try:
        from src.tools.tools_config import PermissionLevel, get_tool_permission

        if get_tool_permission(name) in (PermissionLevel.DANGER, PermissionLevel.PROMPT):
            needs_gate = True
    except Exception as exc:
        logger.warning(
            "pipeline/permissions: get_tool_permission(%r) failed (%s); failing closed to needs_gate=True",
            name,
            exc,
        )
        needs_gate = True

    if _has_external_workdir(orch, args) or name == "delete_file":
        return True
    return needs_gate


def _has_external_workdir(orch: Any, args: dict) -> bool:
    workdir = get_effective_workdir(orch)
    if not workdir:
        return False
    try:
        wd_path = Path(workdir).resolve()
        for k in ("workdir", "working_dir"):
            if k in args and args[k]:
                rp = Path(args[k]).resolve()
                if rp != wd_path and not rp.is_relative_to(wd_path):
                    return True
    except Exception:
        return False
    return False


def _check_agent_permission_override(
    orch: Any,
    name: str,
    args: dict,
) -> Optional[Dict[str, Any]]:
    """Apply global + per-agent permission rules; returns error dict if denied."""
    try:
        active_agent = _ACTIVE_AGENT_CTX.get()
        if active_agent is None:
            active_agent = getattr(orch, "active_agent", None)
        global_policy = getattr(orch, "permission_policy", None)
        if global_policy is None:
            from src.core.orchestration.permission_policy import (
                get_permission_policy,
            )

            global_policy = get_permission_policy()
        merged_policy = (
            active_agent.get_merged_policy(global_policy)
            if active_agent is not None
            else global_policy
        )
        if merged_policy is not None and merged_policy.is_denied(name):
            _write_permission_audit(
                orch.working_dir, name, args, "deny", "agent_permission_rules"
            )
            return {
                "ok": False,
                "error": (
                    f"Tool '{name}' is denied by permission rules "
                    "(permissions.json / agent overrides)."
                ),
            }
    except Exception as exc:
        guilogger.error(
            "tool_execution_pipeline: _check_agent_permission_override failed (fail-closed): %s",
            exc,
        )
        return {
            "ok": False,
            "error": f"Tool '{name}' denied by agent permission check error.",
        }
    return None


def _run_permission_gate(
    orch: Any,
    name: str,
    args: dict,
    tool_call_id: str,
    needs_gate: bool,
) -> Optional[Dict[str, Any]]:
    """Run the approval gate when needed, reconciling with PermissionPolicy."""
    # Leak prevention: clear the stale approved-bash channel BEFORE evaluating;
    # only an Allow resolved by THIS call may authorize shell execution.
    clear_approved_bash_digests()

    matched_rule = None
    try:
        from src.core.orchestration.permission_policy import (
            Behavior,
            get_permission_policy,
        )

        matched_rule = get_permission_policy().matching_rule(name)
    except Exception as pol_exc:
        guilogger.error(f"PermissionPolicy evaluation failed closed for '{name}': {pol_exc}")
        return {
            "ok": False,
            "error": f"Permission policy check failed closed for '{name}'.",
        }

    if matched_rule is not None and matched_rule.behavior == Behavior.DENY:
        return {
            "ok": False,
            "error": f"Tool '{name}' is denied by a permissions.json rule.",
        }

    if matched_rule is not None and matched_rule.behavior == Behavior.ASK:
        needs_gate = True

    if not needs_gate:
        return None

    autonomous = False
    try:
        from src.tools.tools_config import is_autonomous

        autonomous = is_autonomous()
    except Exception:
        pass

    if autonomous:
        try:
            from src.tools import tools_config as _tc

            if name == "bash":
                if _tc.autonomous_command_allowed(
                    args.get("command", ""),
                    workdir=args.get("workdir") or get_effective_workdir(orch),
                ):
                    return None
            elif _tc.autonomous_approval_allowed(name):
                return None
        except Exception:
            pass
        if name == "bash":
            from src.tools.command_approval import format_autonomous_bash_denial

            _run_tests_allowed = False
            try:
                from src.tools import tools_config as _tc2

                _run_tests_allowed = bool(_tc2.autonomous_approval_allowed("run_tests"))
            except Exception:
                _run_tests_allowed = False
            return {
                "ok": False,
                "error": format_autonomous_bash_denial(
                    args.get("command", ""), run_tests_allowed=_run_tests_allowed
                ),
            }
        return {
            "ok": False,
            "error": (
                f"Tool '{name}' requires approval and is not in the autonomous "
                "approval allowlist. Add it via set_autonomous_approve() or the "
                "CODINGAGENT_AUTONOMOUS_APPROVE env var to auto-approve it."
            ),
        }

    if matched_rule is not None and matched_rule.behavior == Behavior.ALLOW and name != "delete_file" and not _has_external_workdir(orch, args):
        return None

    from src.core.orchestration.pipeline.interactive_gate import _run_interactive_gate, without_asking

    if without_asking(orch, name, args, asked_by_rule=matched_rule is not None and matched_rule.behavior == Behavior.ASK):
        return None

    return _run_interactive_gate(orch, name, args, tool_call_id)

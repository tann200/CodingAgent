"""Tools configuration module.

Provides configurable paths, permission levels, and autonomous-mode controls
used across tool modules. Override defaults via ``configure()``, CLI flags, or
``CODINGAGENT_CONTEXT_DIR`` / ``CODINGAGENT_AUTONOMOUS_APPROVE_BASH`` /
``CODINGAGENT_AUTONOMOUS_PERMISSIVE``.

Example::

    from src.tools.tools_config import configure, agent_context_path
    configure(context_dir=".coding-agent-state")
"""

from __future__ import annotations

import os
import threading
from enum import Enum
from pathlib import Path
from typing import Dict, FrozenSet, Optional


# ---------------------------------------------------------------------------
# Per-tool permission levels
# ---------------------------------------------------------------------------


class PermissionLevel(str, Enum):
    """Granularity of access required for a tool call.

    READ_ONLY       — safe reads, no side-effects; always auto-allowed.
    WORKSPACE_WRITE — writes to the working directory; auto-allowed by default.
    DANGER          — destructive or exec operations; requires user approval.
    PROMPT          — always ask the user before executing.
    ALLOW           — unconditionally allow (explicit override).
    """

    READ_ONLY = "read_only"
    WORKSPACE_WRITE = "workspace_write"
    DANGER = "danger"
    PROMPT = "prompt"
    ALLOW = "allow"


# Default permission level for tools not listed in TOOL_PERMISSIONS.
DEFAULT_PERMISSION_LEVEL = PermissionLevel.WORKSPACE_WRITE

# Per-tool permission table.  Override at runtime via set_tool_permission().
TOOL_PERMISSIONS: Dict[str, PermissionLevel] = {
    # --- read-only ---
    "read_file": PermissionLevel.READ_ONLY,
    "read_tool_output": PermissionLevel.READ_ONLY,
    "read_file_chunk": PermissionLevel.READ_ONLY,
    "read_file_bytes": PermissionLevel.READ_ONLY,
    "tail_log_file": PermissionLevel.READ_ONLY,
    "repo_overview": PermissionLevel.READ_ONLY,
    "find_files": PermissionLevel.READ_ONLY,
    "lsp_diagnostics": PermissionLevel.READ_ONLY,
    "lsp_references": PermissionLevel.READ_ONLY,
    "lsp_definition": PermissionLevel.READ_ONLY,
    "lsp_symbols": PermissionLevel.READ_ONLY,
    "lsp_hover": PermissionLevel.READ_ONLY,
    "glob": PermissionLevel.READ_ONLY,
    "grep": PermissionLevel.READ_ONLY,
    "bash_readonly": PermissionLevel.READ_ONLY,
    "list_files": PermissionLevel.READ_ONLY,
    "find_symbol": PermissionLevel.READ_ONLY,
    "search_code": PermissionLevel.READ_ONLY,
    "git_read": PermissionLevel.READ_ONLY,
    "git_status": PermissionLevel.READ_ONLY,
    "git_log": PermissionLevel.READ_ONLY,
    "git_diff": PermissionLevel.READ_ONLY,
    "read_web_page": PermissionLevel.DANGER,
    "web_search": PermissionLevel.DANGER,
    "get_memory": PermissionLevel.READ_ONLY,
    "load_skill": PermissionLevel.READ_ONLY,
    "load_tool_group": PermissionLevel.READ_ONLY,
    "list_skills": PermissionLevel.READ_ONLY,
    "summarize_structure": PermissionLevel.READ_ONLY,
    # N4/TG-2: verified to change nothing in the workspace — security_scan
    # only reads files; check_background_task only polls process state and
    # reaps its own bookkeeping; test_report only reads CI reports (its
    # Jenkins cache lives in the data directory, outside the project).
    "security_scan": PermissionLevel.READ_ONLY,
    "check_background_task": PermissionLevel.READ_ONLY,
    "test_report": PermissionLevel.READ_ONLY,
    # --- workspace write (default) ---
    "write_file": PermissionLevel.WORKSPACE_WRITE,
    "edit_file": PermissionLevel.WORKSPACE_WRITE,
    "edit_file_atomic": PermissionLevel.WORKSPACE_WRITE,
    "edit_code_block": PermissionLevel.WORKSPACE_WRITE,
    "apply_patch": PermissionLevel.WORKSPACE_WRITE,
    "multiedit": PermissionLevel.WORKSPACE_WRITE,
    "edit_by_line_range": PermissionLevel.WORKSPACE_WRITE,
    "rename_file": PermissionLevel.WORKSPACE_WRITE,
    "create_directory": PermissionLevel.WORKSPACE_WRITE,
    "delete_file": PermissionLevel.DANGER,
    "save_memory": PermissionLevel.WORKSPACE_WRITE,
    "manage_todo": PermissionLevel.WORKSPACE_WRITE,
    "git_commit": PermissionLevel.WORKSPACE_WRITE,
    "git_stash": PermissionLevel.WORKSPACE_WRITE,
    "git_restore": PermissionLevel.WORKSPACE_WRITE,
    # --- dangerous ---
    "bash": PermissionLevel.DANGER,
    "run_tests": PermissionLevel.DANGER,
    "run_js_tests": PermissionLevel.DANGER,
    "format_file": PermissionLevel.WORKSPACE_WRITE,
    # --- always prompt ---
    "submit_plan_for_review": PermissionLevel.PROMPT,
    "ask_user": PermissionLevel.PROMPT,
    # CP-15: send_user_message is read_only — it never touches the filesystem
    "send_user_message": PermissionLevel.READ_ONLY,
    "lsp_rename": PermissionLevel.PROMPT,
    # --- registered short-name tools ---
    "lsp": PermissionLevel.READ_ONLY,
}


def set_tool_permission(tool_name: str, level: PermissionLevel) -> None:
    """Override the permission level for a canonical tool at runtime."""
    canonical = resolve_tool_alias(tool_name)
    with _config_lock:
        TOOL_PERMISSIONS[canonical] = level


def get_tool_permission(tool_name: str) -> PermissionLevel:
    """Return the effective permission level for *tool_name*.

    Aliases are normalized before lookup so removing alias-specific table entries
    cannot weaken their permission gates; ``shell`` still resolves to ``bash``
    and ``patch`` to ``edit_file_atomic``.
    """
    canonical = resolve_tool_alias(tool_name)
    with _config_lock:
        if canonical in TOOL_PERMISSIONS:
            return TOOL_PERMISSIONS[canonical]
        # MCP tools (e.g. "server/tool" or "mcp_*") default to PROMPT for safety (SPEC-03)
        if "/" in canonical or canonical.startswith("mcp_") or canonical.startswith("mcp__"):
            return PermissionLevel.PROMPT
        return DEFAULT_PERMISSION_LEVEL


# ---------------------------------------------------------------------------
# Tool name aliases — normalised transparently in execute_tool()
# ---------------------------------------------------------------------------

# Tool name aliases — normalised transparently in execute_tool().
# Canonical definition lives in ``src.tools.constants`` (PHASE-4 item 4.6);
# re-exported here so existing ``tools_config.TOOL_ALIASES`` callers keep working.
from src.tools.constants import TOOL_ALIASES as _CANONICAL_TOOL_ALIASES  # noqa: E402

TOOL_ALIASES: Dict[str, str] = dict(_CANONICAL_TOOL_ALIASES)


def resolve_tool_alias(name: str) -> str:
    """Resolve a tool *name* to its canonical name via ``TOOL_ALIASES``.

    Aliases (e.g. ``run`` → ``bash``, ``ls`` → ``list_files``) are normalized
    transparently so permission/policy checks always operate on the canonical
    tool name — preventing deny-rule and approval-gate evasion via aliases.
    Unknown names are returned unchanged.
    """
    return TOOL_ALIASES.get(name, name)


# -----------------------------------------------------------------------
# Idempotency classification (P3.4)
# -----------------------------------------------------------------------

# Canonical definition lives in ``src.tools.constants``; re-exported here so
# callers reach it alongside the alias resolver it depends on.
from src.tools.constants import (  # noqa: E402
    IDEMPOTENT_TOOLS as _CANONICAL_IDEMPOTENT_TOOLS,
)
from src.tools import command_approval as _command_approval  # noqa: E402

IDEMPOTENT_TOOLS: FrozenSet[str] = _CANONICAL_IDEMPOTENT_TOOLS


def is_idempotent_tool(name: str) -> bool:
    """Return True when *name* is safe to re-execute automatically (P3.4).

    Fail-closed: only tools on the canonical allowlist qualify, so an
    unclassified or newly added tool is assumed non-idempotent.  Aliases are
    resolved first — otherwise ``run``/``shell`` would read as idempotent
    simply because no allowlist mentions them, while the tool they dispatch to
    is ``bash``.
    """
    return resolve_tool_alias(name) in IDEMPOTENT_TOOLS


# -----------------------------------------------------------------------
# Module-level state (mutable, not user-facing)
# -----------------------------------------------------------------------

_CONTEXT_DIR: str = ".codingAgent"  # PREFERRED: project-specific context directory
_DEFAULT_WORKDIR: Optional[Path] = None
_AUTONOMOUS_MODE: bool = False  # AUTO-01: global autonomous-mode flag
# HS-1: Explicit operator allowlist controlling which DANGER/PROMPT tools
# autonomous mode may auto-approve without a prompt.  When empty (default),
# autonomous mode NEVER silently suppresses approval — gated tools are denied
# instead.  An empty-string value inside the set means "all tools" (a single
# ``"*"`` entry).  Overridable at runtime via set_autonomous_approve().
_AUTONOMOUS_APPROVE: frozenset[str] = frozenset()
_ACTIVE_PERMISSION_MODE: Optional[
    PermissionLevel
] = None  # TASK-20: active mode override
# PREV-1: When True, file-write operations (write_file, edit_file_atomic) block
# until the user accepts or rejects the diff preview in the TUI.
# When False (default), writes proceed immediately and the diff is shown as
# informational output only — no Accept/Reject gate.
_REQUIRE_PREVIEW_CONFIRMATION: bool = False

# MED-3 fix: protect all module-global state with a single lock so that
# concurrent tool threads and orchestrator configure() calls don't observe
# torn values (e.g. _AUTONOMOUS_MODE written while _CONTEXT_DIR is being read).
_config_lock: threading.Lock = threading.Lock()


# -----------------------------------------------------------------------
# Public helpers
# -----------------------------------------------------------------------


def configure(
    context_dir: str = ".codingAgent",
    default_workdir: Optional[Path] = None,
    autonomous_mode: bool = False,
    require_preview_confirmation: bool = False,
    autonomous_approve: Optional[set] = None,
    autonomous_approve_commands: Optional[set] = None,
    autonomous_permissive: Optional[bool] = None,
) -> None:
    """Override default tool configuration.

    Call this **once** at startup, before any tool function is invoked.

    Parameters
    ----------
    context_dir:
        Name of the per-project directory used to store tool state
        (TODO.md, TASK_STATE.md, preferences.md, checkpoints, etc.).
        Default: ``".codingAgent"``.
    default_workdir:
        Default working directory for tool calls that do not explicitly
        pass ``workdir=``.  When *None* the default is the current working
        directory (``Path.cwd()``).
    autonomous_mode:
        When *True* the agent runs without interactive permission prompts.
        Equivalent to passing ``--autonomous`` on the command line.
    require_preview_confirmation:
        When *True*, file-write operations (write_file, edit_file_atomic)
        block and display a diff with Accept / Reject buttons before
        committing the change.  When *False* (default), writes proceed
        immediately and the diff is shown as informational output only.
    autonomous_approve:
        HS-1: explicit operator override controlling which DANGER/PROMPT
        tools autonomous mode may auto-approve.  Canonical tool names, or
        ``{"*"}`` to allow every gated tool.  This does **not** authorize
        ``bash``; shell commands require exact-command approval.  When *None*
        the current tool allowlist is left unchanged (defaults to empty).
    autonomous_approve_commands:
        Exact shell commands autonomous mode may execute without a prompt.
        Wildcards are rejected.  When *None* the current command allowlist is
        left unchanged (defaults to empty, i.e. fail-closed).
    autonomous_permissive:
        TG-8: explicit operator opt-in for long unattended runs.  When *True*,
        autonomous mode auto-approves every gated tool and every shell command
        at the approval gates (supersedes the tool allowlist and the
        exact-command list).  Command-safety layers (Gate 1/2, denylist,
        sandbox, confinement) and audit recording remain in force.  When *None*
        the current policy is left unchanged (default: off, fail-closed).
        See ``command_approval.set_autonomous_permissive``.
    """
    global _CONTEXT_DIR, _DEFAULT_WORKDIR, _AUTONOMOUS_MODE, _REQUIRE_PREVIEW_CONFIRMATION, _AUTONOMOUS_APPROVE
    with _config_lock:
        _CONTEXT_DIR = context_dir
        _DEFAULT_WORKDIR = default_workdir
        _AUTONOMOUS_MODE = autonomous_mode
        _REQUIRE_PREVIEW_CONFIRMATION = require_preview_confirmation
        if autonomous_approve is not None:
            _AUTONOMOUS_APPROVE = frozenset(autonomous_approve)
    if autonomous_approve_commands is not None:
        _command_approval.set_autonomous_approve_commands(
            autonomous_approve_commands
        )
    if autonomous_permissive is not None:
        _command_approval.set_autonomous_permissive(autonomous_permissive)


def agent_context_path(workdir: Path) -> Path:
    """Return the full path to the agent-context directory for *workdir*.

    Creates the directory if it does not exist.
    """
    with _config_lock:
        ctx_dir = _CONTEXT_DIR  # Defaults to .codingAgent

    # Always use the configured directory (.codingAgent by default).
    # Legacy directories (.agent-context, .agent) are no longer created or
    # returned — all state is written to .codingAgent only.
    configured = workdir / ctx_dir
    configured.mkdir(parents=True, exist_ok=True)
    return configured


def get_default_workdir() -> Path:
    """Return the default working directory."""
    with _config_lock:
        if _DEFAULT_WORKDIR is not None:
            return _DEFAULT_WORKDIR
    return Path.cwd()


def get_context_dir_name() -> str:
    """Return the configured agent-context directory name."""
    with _config_lock:
        return _CONTEXT_DIR


def get_audit_dir(workdir: Path) -> Path:
    """Return the directory to use for permission audit logs.

    Uses agent_context_path() for consistent behavior.
    """
    return agent_context_path(workdir if workdir else Path.cwd())


# AUTO-01: Autonomous mode helpers
def is_autonomous() -> bool:
    """Return *True* when the agent is running in autonomous (non-interactive) mode.

    Autonomous mode suppresses interactive approval prompts, but only for tools
    the operator explicitly listed in the autonomous-approval allowlist (see
    :func:`autonomous_approval_allowed`); any other gated tool is denied rather
    than auto-approved (HS-1).
    """
    # Also honour the CODINGAGENT_AUTONOMOUS env var for script-level overrides.
    if os.getenv("CODINGAGENT_AUTONOMOUS", "").lower() in ("1", "true", "yes"):
        return True
    with _config_lock:
        return _AUTONOMOUS_MODE


def set_autonomous(enabled: bool = True) -> None:
    """Enable or disable autonomous mode at runtime.

    Prefer calling ``configure(autonomous_mode=True)`` at startup; this
    function exists for dynamic switching (e.g. the TUI lets the user
    toggle the mode mid-session).
    """
    global _AUTONOMOUS_MODE
    with _config_lock:
        _AUTONOMOUS_MODE = enabled


# HS-1: Autonomous approval suppression requires an explicit operator override.
def set_autonomous_approve(tools: set) -> None:
    """Set the autonomous-approval allowlist at runtime.

    *tools* is a set of canonical tool names that autonomous mode may
    auto-approve without an interactive prompt.  Pass ``{"*"}`` to allow all
    gated (DANGER/PROMPT) tools.  Configures no allowlist by default:
    autonomous mode is fail-closed and DENIES gated tools the operator has
    not explicitly opted into.
    """
    global _AUTONOMOUS_APPROVE
    with _config_lock:
        _AUTONOMOUS_APPROVE = frozenset(tools)


def get_autonomous_approve() -> frozenset:
    """Return a copy of the current autonomous-approval allowlist."""
    with _config_lock:
        return _AUTONOMOUS_APPROVE


def autonomous_approval_allowed(name: str) -> bool:
    """Return *True* when autonomous mode may auto-approve tool *name*.

    HS-1: autonomous mode only suppresses approval prompts for tools the
    operator explicitly opted into — either at runtime via
    ``set_autonomous_approve()``/``configure(autonomous_approve=...)`` or via
    the ``CODINGAGENT_AUTONOMOUS_APPROVE`` env var (comma-separated canonical
    names, or ``*`` for all gated tools).  Aliases are resolved to the
    canonical name first so a rule keyed on ``bash`` cannot be evaded via
    ``run``/``shell``/``cmd``.  When nothing is configured this returns
    *False* for every tool (fail-closed — the approval prompt is never
    suppressed without an explicit override).

    This check does not authorize ``bash``.  Shell commands require an exact
    entry in the separate command allowlist; a broad tool entry or ``*`` must
    never suppress a shell approval gate.  Exception: the permissive
    unattended policy (TG-8, ``autonomous_permissive_enabled()``) is an
    explicit operator opt-in that auto-approves every gated tool and, via
    ``autonomous_command_allowed``, every shell command.
    """
    canonical = resolve_tool_alias(name)
    if _command_approval.autonomous_permissive_enabled():
        # TG-8 permissive unattended policy (explicit operator opt-in): every
        # gated tool is auto-approved.  Bash authorization additionally flows
        # through autonomous_command_allowed at the gate call site.
        return True
    with _config_lock:
        approved = _AUTONOMOUS_APPROVE
    if "*" in approved or canonical in approved:
        return True

    env_override = os.getenv("CODINGAGENT_AUTONOMOUS_APPROVE", "")
    for token in env_override.split(","):
        token = token.strip()
        if token == "*" or token == canonical:  # noqa: S105 -- glob wildcard comparison, not a credential
            return True
    return False


# Scoped shell-command approval (Phase 4). Broad tool approval is intentionally
# insufficient for `bash`; callers must require autonomous mode separately.
canonicalize_shell_command = _command_approval.canonicalize_shell_command
compute_bash_action_digest = _command_approval.compute_bash_action_digest
set_autonomous_approve_commands = _command_approval.set_autonomous_approve_commands
get_autonomous_approve_commands = _command_approval.get_autonomous_approve_commands
autonomous_command_allowed = _command_approval.autonomous_command_allowed
parse_scoped_bash_approvals = _command_approval.parse_scoped_bash_approvals
set_autonomous_permissive = _command_approval.set_autonomous_permissive
autonomous_permissive_enabled = _command_approval.autonomous_permissive_enabled


# PREV-1: Preview confirmation helpers
def requires_preview_confirmation() -> bool:
    """Return *True* when file writes must be confirmed by the user before
    being applied.

    When *True*, write_file and edit_file_atomic block on a diff preview gate
    until the TUI user clicks Accept or Reject.  When *False* (default), writes
    proceed immediately and the diff is displayed as informational output only.

    This is a process-global runtime flag (set via ``configure()`` or
    ``set_require_preview_confirmation()``); it is not read from
    ``.codingAgent/config.json``.
    """
    with _config_lock:
        return _REQUIRE_PREVIEW_CONFIRMATION


def set_require_preview_confirmation(enabled: bool) -> None:
    """Enable or disable the diff-preview confirmation gate at runtime."""
    global _REQUIRE_PREVIEW_CONFIRMATION
    with _config_lock:
        _REQUIRE_PREVIEW_CONFIRMATION = enabled


# TASK-20: Active permission mode helpers
def get_active_permission_mode() -> Optional[PermissionLevel]:
    """Return the active permission mode override, or *None* if not set."""
    with _config_lock:
        return _ACTIVE_PERMISSION_MODE


def set_active_permission_mode(mode: PermissionLevel) -> None:
    """Set the active permission mode at runtime.

    When set, this overrides the per-tool ``TOOL_PERMISSIONS`` table for
    tools whose level is *less restrictive* than *mode*.  For example,
    setting ``PermissionLevel.READ_ONLY`` blocks all write and danger tools
    regardless of their per-tool entry.

    Pass ``None`` to clear the override (not directly supported — call
    ``configure()`` again at startup to reset).
    """
    global _ACTIVE_PERMISSION_MODE
    with _config_lock:
        _ACTIVE_PERMISSION_MODE = mode


def reset_to_defaults() -> None:
    """Reset module-level configuration to the documented defaults.

    This is primarily intended for test code to restore deterministic
    module state between tests and avoid order-dependent failures.
    """
    global _CONTEXT_DIR, _DEFAULT_WORKDIR, _AUTONOMOUS_MODE, _ACTIVE_PERMISSION_MODE, _REQUIRE_PREVIEW_CONFIRMATION, _AUTONOMOUS_APPROVE
    with _config_lock:
        _CONTEXT_DIR = ".codingAgent"
        _DEFAULT_WORKDIR = None
        _AUTONOMOUS_MODE = False
        _ACTIVE_PERMISSION_MODE = None
        _REQUIRE_PREVIEW_CONFIRMATION = False
        _AUTONOMOUS_APPROVE = frozenset()
    _command_approval.reset_to_defaults()

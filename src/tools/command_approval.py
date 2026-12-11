"""Exact-command approval policy for autonomous shell execution.

Broad tool-level approval (``--autonomous-approve bash`` or ``*``) intentionally
does **not** authorize shell commands.  Autonomous mode only skips the shell
approval gate for an exact, operator-supplied command recorded here.

The policy is process-local and operator-controlled.  Workspace configuration,
model output, and untrusted repository content must never write to it.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Iterable, Optional

from src.core.orchestration.graph.policy import compute_action_digest
from src.tools.bash_security import canonicalize_approved_shell_command

_AUTONOMOUS_APPROVE_COMMANDS: frozenset[str] = frozenset()
_ENV_COMMANDS = "CODINGAGENT_AUTONOMOUS_APPROVE_BASH"
_lock = threading.Lock()

_INVALID_COMMAND_MESSAGE = (
    "invalid exact shell command: expected non-empty, well-quoted text; "
    "wildcards are not supported"
)


def canonicalize_shell_command(command: object) -> str:
    """Return the canonical exact-match form shared with the executor parser.

    The implementation lives in ``src.tools.bash_security`` so approval records
    and command execution derive from the same ``split_shell_segments()`` parse.
    This wrapper is retained for the stable public import path.
    """
    return canonicalize_approved_shell_command(command)


def _canonical_set(commands: Iterable[object]) -> frozenset[str]:
    result: set[str] = set()
    for command in commands:
        result.add(canonicalize_shell_command(command))
    return frozenset(result)


def set_autonomous_approve_commands(commands: Iterable[object]) -> None:
    """Replace the exact shell-command allowlist.

    Empty input clears the allowlist.  Wildcards and malformed shell text are
    rejected so they cannot silently broaden the policy.
    """
    global _AUTONOMOUS_APPROVE_COMMANDS
    canonical = _canonical_set(commands)
    with _lock:
        _AUTONOMOUS_APPROVE_COMMANDS = canonical


def get_autonomous_approve_commands() -> frozenset[str]:
    """Return a copy of the exact shell-command allowlist."""
    with _lock:
        return _AUTONOMOUS_APPROVE_COMMANDS


def _resolve_workdir(workdir: Optional[object]) -> str:
    """Return a resolved workdir string for digest binding, or ``""``."""
    if workdir is None:
        return ""
    try:
        candidate = workdir if isinstance(workdir, (str, Path)) else str(workdir)
        return str(Path(candidate).resolve())
    except (OSError, RuntimeError, TypeError, ValueError):
        return ""


def compute_bash_action_digest(
    command: object, workdir: Optional[object] = None
) -> str:
    """Digest the exact shell action bound to its resolved workdir.

    Interactive approval events and scoped approval checks use this shared
    digest.  The tool name, full canonical command, and workdir are bound; the
    random gate ID, advisory description, and model-supplied digest are not.
    """
    try:
        canonical = canonicalize_shell_command(command)
    except ValueError:
        # Malformed text is still digestible for an interactive gate, but it
        # can never match a scoped approval entry.
        canonical = str(command or "")
    return compute_action_digest(
        "bash",
        {"command": canonical, "workdir": _resolve_workdir(workdir)},
    )


def _env_commands() -> frozenset[str]:
    """Parse newline-separated exact commands from the operator env override."""
    raw = os.getenv(_ENV_COMMANDS, "")
    if not raw.strip():
        return frozenset()
    accepted: set[str] = set()
    for line in raw.splitlines():
        candidate = line.strip()
        if not candidate:
            continue
        try:
            accepted.add(canonicalize_shell_command(candidate))
        except ValueError:
            # Skip malformed/wildcard lines; they must never broaden policy.
            continue
    return frozenset(accepted)


def autonomous_command_allowed(
    command: object, workdir: Optional[object] = None
) -> bool:
    """Return whether *command* exactly matches an operator-approved command.

    Callers must separately require autonomous mode.  A workdir is not part of
    allowlist matching, but it must be resolvable so the action can be bound to
    an unambiguous execution location.
    """
    if workdir is not None and not _resolve_workdir(workdir):
        return False
    try:
        canonical = canonicalize_shell_command(command)
    except ValueError:
        return False
    with _lock:
        approved = _AUTONOMOUS_APPROVE_COMMANDS
    if canonical in approved:
        return True
    return canonical in _env_commands()


def parse_scoped_bash_approvals(values: Iterable[str]) -> frozenset[str]:
    """Validate CLI values and return canonical scoped command entries."""
    return _canonical_set(values)


def reset_to_defaults() -> None:
    """Clear exact-command approval state (used by tests and startup reset)."""
    global _AUTONOMOUS_APPROVE_COMMANDS
    with _lock:
        _AUTONOMOUS_APPROVE_COMMANDS = frozenset()


def format_autonomous_bash_denial(
    command: object, *, run_tests_allowed: bool = False
) -> str:
    """Build an actionable fail-closed error when autonomous bash is denied."""
    msg = (
        "Bash requires exact approval via --autonomous-approve-bash; "
        "broad tool allowlists do not authorize shell execution."
    )
    approved = sorted(get_autonomous_approve_commands() | _env_commands())[:8]
    if approved:
        msg += (
            " Approved exact bash commands for this session: "
            + ", ".join(approved)
            + "."
        )
    cmd_low = str(command or "").lower()
    is_test_like = any(tok in cmd_low for tok in ("pytest", "unittest", "python", "test"))
    # Only suggest run_tests when the canonical tool is actually registered.
    run_tests_registered = False
    try:
        from src.tools._registry import build_registry

        run_tests_registered = build_registry().get("run_tests") is not None
    except Exception:
        run_tests_registered = False
    if is_test_like and run_tests_allowed and run_tests_registered:
        msg += (
            " To run tests without shell approval, call the registered `run_tests` tool "
            "directly instead of retrying blocked bash commands."
        )
    elif is_test_like and run_tests_registered:
        msg += (
            " To run tests without shell approval, allowlist the registered `run_tests` tool "
            "via --autonomous-approve run_tests instead of retrying blocked bash commands."
        )
    elif is_test_like:
        msg += (
            " To run tests without shell approval, allowlist the exact bash command "
            "via --autonomous-approve-bash or run verification through the normal verification flow."
        )
    return msg

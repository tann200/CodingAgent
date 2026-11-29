"""Exact-command approval policy for autonomous shell execution.

Broad tool-level approval (``--autonomous-approve bash`` or ``*``) intentionally
does **not** authorize shell commands.  Autonomous mode only skips the shell
approval gate for an exact, operator-supplied command recorded here.

The policy is process-local and operator-controlled.  Workspace configuration,
model output, and untrusted repository content must never write to it.
"""

from __future__ import annotations

import os
import shlex
import threading
import unicodedata
from pathlib import Path
from typing import Iterable, Optional

from src.core.orchestration.graph.policy import compute_action_digest

_AUTONOMOUS_APPROVE_COMMANDS: frozenset[str] = frozenset()
_ENV_COMMANDS = "CODINGAGENT_AUTONOMOUS_APPROVE_BASH"
_lock = threading.Lock()

_INVALID_COMMAND_MESSAGE = (
    "invalid exact shell command: expected non-empty, well-quoted text; "
    "wildcards are not supported"
)


def canonicalize_shell_command(command: object) -> str:
    """Return a canonical exact-match form of *command*.

    Normalization is deliberately narrow: Unicode compatibility normalization,
    control/format stripping, and quote-aware tokenization.  No path, alias,
    environment, or shell-function resolution is performed.  Malformed shell
    text raises ``ValueError`` so callers fail closed.
    """
    if not isinstance(command, str):
        raise ValueError(_INVALID_COMMAND_MESSAGE)
    normalized = unicodedata.normalize("NFKC", command)
    cleaned = "".join(
        ch
        for ch in normalized
        if unicodedata.category(ch) not in ("Cc", "Cf") or ch in " \t\n\r"
    )
    if cleaned.strip() == "*":
        raise ValueError(_INVALID_COMMAND_MESSAGE)
    try:
        parts = shlex.split(cleaned, posix=True)
    except ValueError as exc:
        raise ValueError(_INVALID_COMMAND_MESSAGE) from exc
    if not parts:
        raise ValueError(_INVALID_COMMAND_MESSAGE)
    return shlex.join(parts)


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

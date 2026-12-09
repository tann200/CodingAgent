"""Deterministic security scanning tool for the coding agent.

Exposes the unified read-only ``security_scan`` tool backed by
``src.core.security.static_scanner`` for secret leak detection, Python AST and
polyglot SAST, dependency hygiene checks, and diff-scoped security audits.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Literal

from src.core.security.static_scanner import run_security_scan
from src.tools._tool import PermissionKind, tool

DEFAULT_WORKDIR = Path(".")


@tool(tags=["coding", "review", "security"], permission_kind=PermissionKind.READ_FILE)
def security_scan(
    action: Literal["all", "secrets", "sast", "deps", "diff"] = "all",
    path: str = ".",
    include_external: bool = False,
    workdir: Path = DEFAULT_WORKDIR,
) -> Dict[str, Any]:
    """Run deterministic security checks on the workspace (secrets, SAST, deps, or git diff).

    Args:
        action: Scan mode: ``all`` (full scan), ``secrets`` (credential/key leaks),
            ``sast`` (Python AST + JS/TS/Go/Rust dangerous sinks), ``deps`` (dependency
            hygiene), or ``diff`` (changed files in git working tree/HEAD).
        path: Relative file or directory inside the workspace to scan (default ``"."``).
        include_external: When True, also run ``ruff --select S`` if installed in the sandbox.
    """
    return run_security_scan(
        workdir=Path(workdir),
        action=action,
        path=path,
        include_external=include_external,
    )

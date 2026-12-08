"""CLI handler for ``codingagent hooks status|approve|revoke``."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List

from src.cli._helpers import print_json, resolve_workdir
from src.core.orchestration.tool_hooks import (
    approve_project_hook,
    compute_hook_sha256,
    discover_workspace_hook_files,
    is_project_hook_hash_trusted,
    revoke_project_hook,
)


def _resolve_targets(args: argparse.Namespace, workdir: Path) -> List[Path]:
    explicit = getattr(args, "path", None)
    if explicit:
        p = Path(explicit)
        resolved = p.resolve() if p.is_absolute() else (workdir / p).resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Hook file not found: {resolved}")
        if resolved != workdir and not resolved.is_relative_to(workdir):
            raise PermissionError(
                f"Refusing to manage hook outside workspace {workdir}: {resolved}"
            )
        return [resolved]
    return discover_workspace_hook_files(workdir)


def run_hooks(args: argparse.Namespace) -> int:
    """Execute ``codingagent hooks <status|approve|revoke>``."""
    action = getattr(args, "hooks_action", None) or "status"
    workdir = Path(resolve_workdir(getattr(args, "workdir", None))).resolve()
    as_json = bool(getattr(args, "json", False))

    try:
        targets = _resolve_targets(args, workdir)
    except (FileNotFoundError, PermissionError) as exc:
        if as_json:
            print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Error: {exc}")
        return 1

    if action == "status":
        rows: List[Dict[str, Any]] = []
        for path in targets:
            rows.append(
                {
                    "path": str(path.relative_to(workdir)),
                    "trusted": is_project_hook_hash_trusted(path),
                    "sha256": compute_hook_sha256(path)[:16],
                }
            )
        if as_json:
            print_json({"ok": True, "workdir": str(workdir), "hooks": rows})
        elif not rows:
            print(f"No workspace hooks found in {workdir}.")
        else:
            for row in rows:
                badge = "trusted" if row["trusted"] else "unapproved"
                print(f"[{badge:10s}] {row['path']}  (sha256:{row['sha256']})")
        return 0

    if action == "approve":
        if not targets:
            msg = f"No workspace hooks found in {workdir}."
            if as_json:
                print_json({"ok": True, "approved": [], "message": msg})
            else:
                print(msg)
            return 0
        approved: List[Dict[str, str]] = []
        for path in targets:
            digest = approve_project_hook(path, working_dir=workdir)
            approved.append({"path": str(path.relative_to(workdir)), "sha256": digest})
        if as_json:
            print_json({"ok": True, "approved": approved})
        else:
            for item in approved:
                print(f"Approved {item['path']} (sha256:{item['sha256'][:16]})")
        return 0

    if action == "revoke":
        revoked: List[str] = []
        for path in targets:
            if revoke_project_hook(path):
                revoked.append(str(path.relative_to(workdir)))
        if as_json:
            print_json({"ok": True, "revoked": revoked})
        elif not revoked:
            print("No approved workspace hook hashes matched to revoke.")
        else:
            for rel in revoked:
                print(f"Revoked {rel}")
        return 0

    print(f"Unknown hooks action: {action}")
    return 1

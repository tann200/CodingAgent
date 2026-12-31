"""
Git integration tools for the coding agent.

Provides read and write git operations so the agent can inspect history,
commit work, stash changes, and restore files — the same primitives used
by Claude Code, OpenCode, and Copilot (F19 fix).
"""

from __future__ import annotations

import subprocess
import logging
from pathlib import Path
from typing import Dict, Any, Literal, Optional

from src.tools._tool import tool, PermissionKind

logger = logging.getLogger(__name__)

# Resolves lazily to the process working directory at the time it is dereferenced.
# It is used as a parameter default for public tool functions; callers that need
# a specific directory should pass an explicit Path.
DEFAULT_WORKDIR = Path(".")


def _run_git(args: list[str], workdir: Path, timeout: int = 30) -> Dict[str, Any]:
    """Run a git command and return a normalised result dict."""
    try:
        from src.tools.git_folder import git_may_write
        from src.tools.sandbox import run_sandboxed

        with git_may_write():
            proc = run_sandboxed(
                ["git"] + args,
                cwd=Path(workdir),
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
                network=False,
            )
        from src.core.security.redaction import redact_secrets

        if proc.returncode == 0:
            return {"status": "ok", "output": redact_secrets(proc.stdout.strip())}
        return {
            "status": "error",
            "error": redact_secrets(proc.stderr.strip() or proc.stdout.strip()),
            "returncode": proc.returncode,
        }
    except FileNotFoundError:
        return {"status": "error", "error": "git not found on PATH"}
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": f"git command timed out after {timeout}s"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def _agent_folder_exclude(workdir: Path) -> Optional[str]:
    """Return the git pathspec that leaves the agent's own folder out of ``git add``.

    N4/TG-1: the agent keeps its state in the context folder (``.codingAgent``
    by default, or whatever ``configure(context_dir=...)`` set).  The name is
    read from the tool configuration, below *workdir*.  ``None`` when the
    folder is not below *workdir* — then there is nothing to leave out.
    """
    try:
        from src.tools.tools_config import agent_context_path

        rel = agent_context_path(Path(workdir)).relative_to(Path(workdir))
    except (ValueError, OSError):
        return None
    if not rel.parts:
        return None
    return f":(exclude){rel.as_posix()}"


def _under_agent_folder(rel: str, exclude: str) -> bool:
    """True when the status path *rel* is the agent folder or something below it."""
    folder = exclude[len(":(exclude)") :]
    normalized = rel.replace("\\", "/")
    return normalized == folder or normalized.startswith(folder + "/")


@tool(tags=["coding"], permission_kind=PermissionKind.GIT_READ)
def git_read(
    action: Literal["status", "diff", "log"] = "status",
    staged: bool = False,
    path: Optional[str] = None,
    max_count: int = 10,
    workdir: Path = DEFAULT_WORKDIR,
) -> Dict[str, Any]:
    """Read-only git inspection (`status`, `diff`, or `log`).

    Args:
        action: Operation to run: ``status``, ``diff``, or ``log``.
        staged: For ``diff``, show staged index changes (`--cached`).
        path: For ``diff``, limit output to a specific path.
        max_count: For ``log``, maximum commits to return (default 10).
    """
    act = (action or "").strip().lower()
    if act == "status":
        return git_status(workdir=workdir)
    if act == "diff":
        return git_diff(workdir=workdir, staged=staged, path=path)
    if act == "log":
        return git_log(workdir=workdir, max_count=max_count)
    return {
        "status": "error",
        "error": f"Unknown git_read action {action!r}. Expected 'status', 'diff', or 'log'.",
    }


def git_status(workdir: Path = DEFAULT_WORKDIR) -> Dict[str, Any]:
    """
    Return the working-tree status in short format.

    Output mirrors `git status --short` — each line is `XY filename` where
    X = index status, Y = working-tree status (space = unmodified, M = modified,
    A = added, D = deleted, ? = untracked).
    """
    result = _run_git(["status", "--short", "--branch"], workdir)
    if result["status"] == "ok":
        lines = result["output"].splitlines()
        branch_line = lines[0] if lines else ""
        file_lines = lines[1:] if len(lines) > 1 else []
        return {
            "status": "ok",
            "branch": branch_line[3:] if branch_line.startswith("## ") else branch_line,
            "files": file_lines,
            "output": result["output"],
        }
    return result


def git_log(
    workdir: Path = DEFAULT_WORKDIR,
    max_count: int = 10,
) -> Dict[str, Any]:
    """
    Return the last `max_count` commits in one-line format.

    Each entry is `<hash> <subject>`.
    """
    result = _run_git(
        ["log", f"--max-count={max_count}", "--oneline", "--no-decorate"],
        workdir,
    )
    if result["status"] == "ok":
        commits = [ln for ln in result["output"].splitlines() if ln.strip()]
        return {"status": "ok", "commits": commits}
    return result


def git_diff(
    workdir: Path = DEFAULT_WORKDIR,
    staged: bool = False,
    path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Return unified diff of working-tree (or staged) changes.

    Args:
        staged: If True, show staged (index) diff (`git diff --cached`).
        path: Limit diff to this path (optional).
    """
    from src.core.security.redaction import is_secret_path, redact_secrets
    from src.tools._path_utils import safe_resolve
    from src.tools._workspace_guard import check_file_safety

    args = ["diff"]
    if staged:
        args.append("--cached")
    if path:
        try:
            resolved = safe_resolve(path, Path(workdir))
        except (PermissionError, ValueError) as exc:
            return {"status": "error", "error": str(exc)}
        safety_err = check_file_safety(str(resolved), workdir=Path(workdir), for_write=False)
        if safety_err is not None:
            return safety_err
        if is_secret_path(resolved):
            return {
                "status": "error",
                "error": f"Access denied: '{path}' is a protected secret file.",
            }
        args += ["--", path]
    result = _run_git(args, workdir)
    if result["status"] == "ok":
        return {"status": "ok", "diff": redact_secrets(result["output"])}
    return result


@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.GIT_WRITE)
def git_commit(
    message: str,
    workdir: Path = DEFAULT_WORKDIR,
    add_all: bool = False,
) -> Dict[str, Any]:
    """
    Stage changes and create a commit with the given message.

    Args:
        message: Commit message (required, must be non-empty).
        add_all: If True, run `git add -A` before committing. Default is False
                 to prevent accidental mass-commits; explicitly specify files
                 to stage or use git add for specific files.
    """
    if not message or not message.strip():
        return {"status": "error", "error": "Commit message must not be empty."}

    if add_all:
        from src.core.security.redaction import is_secret_path

        # N4/TG-1: the agent folder is left out of the staging; a file there
        # that the user committed before stays as it is.
        exclude = _agent_folder_exclude(workdir)

        pre_status = _run_git(["status", "--porcelain"], workdir)
        if pre_status["status"] == "ok":
            for ln in pre_status["output"].splitlines():
                rel = ln[3:].strip().strip('"') if len(ln) > 3 else ""
                if not rel:
                    continue
                if exclude is not None and _under_agent_folder(rel, exclude):
                    # Left out of the staging, so it cannot enter the commit.
                    continue
                if is_secret_path(rel):
                    return {
                        "status": "error",
                        "error": f"Refusing git_commit(add_all=True): would stage protected secret path '{rel}'.",
                    }
        add_args = ["add", "-A", "--", "."]
        # git refuses to be given a path that it ignores, even to leave it out.
        folder = exclude[len(":(exclude)") :] if exclude is not None else ""
        if folder and _run_git(["check-ignore", "-q", "--no-index", "--", folder], workdir)["status"] != "ok":
            add_args.append(f":(exclude){folder}")
            folder = ""
        add_result = _run_git(add_args, workdir)
        if add_result["status"] != "ok":
            return add_result
        if folder and _run_git(["ls-files", "--", folder], workdir)["output"].strip():
            _run_git(["reset", "-q", "--", folder], workdir)  # ignored, but a file of it is in the repository

        # N4/TG-1: nothing outside the agent folder changed — say so; do not
        # make an empty commit.
        staged = _run_git(["diff", "--cached", "--name-only"], workdir)
        if staged["status"] == "ok" and not staged["output"].strip():
            dirty = _run_git(["status", "--porcelain"], workdir)
            message = (
                "Nothing to commit outside the agent folder."
                if dirty["status"] == "ok" and dirty["output"].strip()
                else "Nothing to commit, working tree clean."
            )
            return {"status": "no_change", "output": message}

    # D-04: Idempotency guard — abort early if the tree is already clean
    status_result = _run_git(["status", "--porcelain"], workdir)
    if status_result["status"] == "ok" and not status_result["output"].strip():
        return {
            "status": "no_change",
            "output": "Nothing to commit, working tree clean.",
        }

    result = _run_git(["commit", "-m", message.strip()], workdir)
    if result["status"] == "ok":
        # Extract the commit hash from output like "[main abc1234] message"
        first_line = result["output"].splitlines()[0] if result["output"] else ""
        return {"status": "ok", "output": result["output"], "summary": first_line}
    return result


@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.GIT_WRITE)
def git_stash(
    workdir: Path = DEFAULT_WORKDIR,
    message: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Stash all local modifications.

    Args:
        message: Optional stash description.
    """
    args = ["stash", "push", "--include-untracked"]
    if message:
        args += ["-m", message]
    return _run_git(args, workdir)


@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.GIT_WRITE)
def git_restore(
    path: str,
    workdir: Path = DEFAULT_WORKDIR,
    staged: bool = False,
) -> Dict[str, Any]:
    """
    Discard working-tree changes to a file (`git restore`).

    Args:
        path: File path relative to workdir.
        staged: If True, unstage the file (`git restore --staged`).
    """
    if not path or not path.strip():
        return {"status": "error", "error": "path must not be empty."}
    from src.tools._file_io import _pre_write_check

    try:
        checked_path, pre_err = _pre_write_check(
            path,
            Path(workdir),
            operation="git_restore",
            check_binary=False,
            check_read=False,
        )
    except PermissionError as exc:
        return {"status": "error", "error": str(exc)}
    if pre_err is not None or checked_path is None:
        return pre_err or {"status": "error", "error": "Pre-write check failed"}
    if checked_path.is_dir():
        return {
            "status": "error",
            "error": "git_restore only supports restoring individual files, not directories (prevents bypassing protected/deny_write guards).",
        }
    args = ["restore"]
    if staged:
        args.append("--staged")
    args.extend(["--", path])
    result = _run_git(args, workdir)
    if result["status"] == "ok":
        return {"status": "ok", "path": path, "output": result.get("output", "")}
    return result

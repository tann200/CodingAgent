"""A command of a run leaves the Git folder alone (FE30-4).

A script is not read before it runs.  One line of it deletes the history, or leaves a hook that runs with the
rights of the user at the next commit.  Where the sandbox can say so, ``.git`` is read-only in it.  Where there
is none, as on Windows, the hooks and the settings of Git are put back after each command, and a history that
is gone is said at once.  Only the Git tools of CodingAgent write there, inside :func:`git_may_write`.
"""

from __future__ import annotations

import functools
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)

_MAY_WRITE: ContextVar[bool] = ContextVar("git_may_write", default=False)
_MOST_BYTES = 1_000_000

Kept = Dict[Path, bytes]


@contextmanager
def git_may_write() -> Iterator[None]:
    token = _MAY_WRITE.set(True)
    try:
        yield
    finally:
        _MAY_WRITE.reset(token)


def protected(cwd: str | Path) -> Optional[Path]:
    """The Git folder (or, in a worktree, file) of *cwd* that a command may not change now."""
    git = Path(cwd).resolve() / ".git"
    return git if not _MAY_WRITE.get() and git.exists() else None


def bwrap_args(cwd: Path) -> List[str]:
    git = protected(cwd)
    return ["--ro-bind", str(git), str(git)] if git else []


def _starts_something(git: Path) -> List[Path]:
    """The files that decide what Git runs."""
    hooks = git / "hooks"
    found = [path for path in hooks.iterdir() if path.is_file() and path.suffix != ".sample"] if hooks.is_dir() else []
    return [path for path in (git / "config", git / "config.worktree", *found) if path.is_file()]


def _look(git: Path) -> Kept:
    return {path: path.read_bytes() for path in _starts_something(git) if path.stat().st_size <= _MOST_BYTES}


def _put_back(git: Path, before: Kept) -> str:
    """Undo what a command did to hooks and settings; the words for whoever ran it."""
    if not (git / "HEAD").is_file():
        return "The Git history of this project is gone: the command deleted it. Stop, and tell the user."
    changed = []
    for path in _starts_something(git):
        if path not in before:
            path.unlink()
            changed.append(path.name)
    for path, content in before.items():
        if not path.is_file() or path.read_bytes() != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            changed.append(path.name)
    return f"The command changed what Git runs ({', '.join(sorted(set(changed)))}). That was undone." if changed else ""


def _tell(result: Any, words: str) -> None:
    said = getattr(result, "stderr", None)
    if isinstance(said, bytes):
        result.stderr = said + f"\n{words}\n".encode()
    elif isinstance(said, str) or said is None and hasattr(result, "stderr"):
        result.stderr = f"{said or ''}\n{words}\n"


def keeps_git(run: Callable[..., Any]) -> Callable[..., Any]:
    """Around ``run_sandboxed``: look before and after where no sandbox holds the Git folder."""

    @functools.wraps(run)
    def with_a_look(cmd: List[str], cwd: Path, *args: Any, **kwargs: Any) -> Any:
        from src.tools.sandbox import sandbox_enforces_fs_and_network

        git = protected(cwd)
        if git is None or not git.is_dir() or not (git / "HEAD").is_file():
            return run(cmd, cwd, *args, **kwargs)
        if (kwargs.get("sandbox_level") or "") != "off" and sandbox_enforces_fs_and_network():
            return run(cmd, cwd, *args, **kwargs)
        try:
            before = _look(git)
        except OSError as exc:
            logger.warning("the Git folder cannot be watched: %s", exc)
            return run(cmd, cwd, *args, **kwargs)
        result = None
        try:
            result = run(cmd, cwd, *args, **kwargs)
            return result
        finally:
            try:
                words = _put_back(git, before)
            except OSError as exc:
                words = f"The command changed what Git runs, and that could not be undone: {exc}"
            if words:
                logger.error("%s", words)
                _tell(result, words)

    return with_a_look


__all__ = ["bwrap_args", "git_may_write", "keeps_git", "protected"]

"""The files of a project for the ``@`` list of the message box (TUI-35)."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Iterable, List

logger = logging.getLogger(__name__)

MOST_FILES = 20_000
_DEEPEST = 6
_SKIP = frozenset({
    ".git", ".hg", ".svn", ".codingAgent", ".agent-context", ".venv", "venv", "node_modules", "__pycache__", ".tox",
    ".mypy_cache", ".ruff_cache", ".pytest_cache", ".gradle", ".idea", ".vs",
})


def _from_git(root: Path) -> List[str]:
    """What git knows and what is new, without what it ignores. Empty when git cannot say."""
    from src.tools.sandbox import run_sandboxed

    try:
        proc = run_sandboxed(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.quotepath=off", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=20, network=False,
        )
    except Exception as exc:
        logger.debug("project_files: no list from git: %s", type(exc).__name__)
        return []
    return [name for name in (proc.stdout or "").split("\0") if name] if proc.returncode == 0 else []


def _from_disk(root: Path) -> List[str]:
    found: List[str] = []
    for folder, folders, names in os.walk(root):
        here = Path(folder).relative_to(root)
        folders[:] = [] if len(here.parts) >= _DEEPEST else sorted(name for name in folders if name not in _SKIP)
        found += [(here / name).as_posix() for name in sorted(names)]
        if len(found) >= MOST_FILES:
            break
    return found


def _is_control(name: str) -> bool:
    return any(ord(letter) < 32 or ord(letter) == 127 for letter in name)


def project_files(workdir: object) -> List[str]:
    """Files and folders (with ``/`` at the end), relative and with ``/``."""
    root = Path(str(workdir)).resolve()
    in_git = any((folder / ".git").exists() for folder in (root, *root.parents))
    names = (_from_git(root) if in_git else []) or _from_disk(root)
    skipped = (_SKIP - {".idea", ".vs"})
    names = [name for name in names[:MOST_FILES] if not _is_control(name) and not skipped.intersection(name.split("/")[:-1])]
    names = [name for name in dict.fromkeys(names) if os.path.lexists(root / name)]  # git also lists what is deleted
    folders = {"/".join(parts[:end]) + "/" for parts in (name.split("/") for name in names) for end in range(1, len(parts))}
    return sorted([*names, *folders], key=str.lower)


def best_matches(names: Iterable[str], words: str, most: int = 30) -> List[str]:
    """The name begins with *words*, then it has them, then the path has them; short ones first."""
    wanted = words.lower().replace("\\", "/")
    if not wanted:
        return sorted(names, key=lambda name: (name.rstrip("/").count("/"), name.lower()))[:most]
    ranked = []
    for name in names:
        low = name.lower()
        if wanted not in low or (low == wanted and low.endswith("/")):  # already in this folder
            continue
        last = low.rstrip("/").rsplit("/", 1)[-1]
        rank = 0 if low.startswith(wanted) and "/" in wanted else 1 if last.startswith(wanted) else 2 if wanted in last else 3
        ranked.append((rank, len(name), low, name))
    return [entry[-1] for entry in sorted(ranked)[:most]]


__all__ = ["MOST_FILES", "best_matches", "project_files"]

"""Match pack file patterns in the nearest project directories."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable
from fnmatch import fnmatch
from pathlib import Path

from src.core.orchestration.whole_suite import _SKIP
from src.core.packs.pack_file import Pack, load_packs


# IO_REPARSE_TAG_SYMLINK and IO_REPARSE_TAG_MOUNT_POINT (a junction)
_LINKS = frozenset({0xA000000C, 0xA0000003})


def _skip(name: str) -> bool:
    return os.path.normcase(name) in _SKIP


def _kind(path: Path) -> int:
    """Inspect one component without following symlinks or Windows junctions.

    Files that OneDrive manages are reparse points too, but no links.
    """
    try:
        info = path.lstat()
    except FileNotFoundError:
        return 0
    except (OSError, ValueError):
        return -1
    if getattr(info, "st_reparse_tag", 0) in _LINKS:
        return -1
    return stat.S_IFMT(info.st_mode)


def _start(root: Path, path: Path) -> Path | None:
    """Find the deepest existing parent, allowing for deleted files."""
    if not path.is_relative_to(root):
        return None
    parts = path.relative_to(root).parts
    if not parts or ".." in parts or any(_skip(part) for part in parts[:-1]):
        return None
    # Win32 can silently trim trailing dots/spaces or reinterpret drive components.
    if os.name == "nt" and any(":" in part or part.endswith((".", " ")) for part in parts):
        return None
    folder = root
    for part in parts[:-1]:
        child = folder / part
        kind = _kind(child)
        if kind == 0:
            return folder
        if kind != stat.S_IFDIR:
            return None
        folder = child
    return folder if _kind(path) in (0, stat.S_IFREG) else None


def _entries(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def packs_for(workdir: str | Path, changed: Iterable[str | Path]) -> list[tuple[Pack, Path]]:
    """Rank distinct pack/project pairs by changed file count, name and path."""
    try:
        root = Path(workdir).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return []
    packs = load_packs(root)
    if not packs or not root.is_dir():
        return []

    cache: dict[Path, list[Pack]] = {}

    def matches(folder: Path) -> list[Pack]:
        if folder not in cache:
            names = [p.name for p in _entries(folder) if _kind(p) == stat.S_IFREG]
            cache[folder] = [
                pack for pack in packs
                if any(fnmatch(name, pattern) for pattern in pack.detect for name in names)
            ]
        return cache[folder]

    # The workspace itself may be given through a link; its files then are too.
    given = Path(os.path.abspath(workdir))
    paths = {root / (path.relative_to(given) if path.is_relative_to(given) else path) for path in map(Path, changed)}
    counts: dict[Path, int] = {}
    if not paths:
        counts[root] = 0
        for child in _entries(root):
            if not _skip(child.name) and _kind(child) == stat.S_IFDIR:
                counts[child] = 0
    for path in paths:
        folder = _start(root, path)
        while folder is not None:
            if matches(folder):
                counts[folder] = counts.get(folder, 0) + 1
                break
            if folder == root:
                break
            folder = folder.parent

    pairs = [(pack, folder) for folder in counts for pack in matches(folder)]
    pairs.sort(key=lambda pair: (-counts[pair[1]], pair[0].name, pair[1].as_posix()))
    return pairs[:3]

"""Find the skills folders of the packs that match a project (N4, PK-22).

``pack_skill_dirs`` returns the ``skills`` folders of the packs whose
``detect`` patterns match files of the project.  The scan looks at the top
folder and two levels below it, without the folders that
``src/core/packs/detect.py`` skips and without ``bin`` and ``obj``; at most
2,000 entries are looked at.  A pack never comes from the project folder —
``load_packs`` already refuses those.  The list is ordered by pack name, so
it does not change from call to call.
"""

from __future__ import annotations

import os
import stat
from fnmatch import fnmatch
from pathlib import Path

from src.core.packs.detect import _entries, _kind, _skip
from src.core.packs.pack_file import Pack, load_packs

#: The folders the N4 ticket names in addition to the ones detect.py skips.
_EXTRA_SKIP = frozenset({"bin", "obj"})

#: At most this many directory entries are looked at.
_MAX_ENTRIES = 2_000

#: The top folder (depth 0) and two levels below it are looked at.
_MAX_DEPTH = 2


def _skipped(name: str) -> bool:
    return _skip(name) or os.path.normcase(name) in _EXTRA_SKIP


def pack_skill_dirs(workdir: str | Path) -> list[Path]:
    """The ``skills`` folders of the packs that match the project (N4).

    Only folders that exist are returned, ordered by pack name.
    """
    try:
        root = Path(workdir).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return []
    if not root.is_dir():
        return []
    packs = load_packs(root)
    if not packs:
        return []
    matched = _matched_packs(root, packs)
    return [pack.folder / "skills" for pack in matched if (pack.folder / "skills").is_dir()]


def _matched_packs(root: Path, packs: list[Pack]) -> list[Pack]:
    """The packs with a detect pattern matching a file near the top of *root*.

    The folders at depth 0, 1 and 2 below *root* are looked at: a file
    matches when it is a direct child of one of them.  A skipped folder is
    not entered.  At most ``_MAX_ENTRIES`` directory entries are looked at
    in all; the entries of a folder are looked at in name order, so the
    result never depends on the order of the file system.
    """
    seen: set[str] = set()
    budget = _MAX_ENTRIES
    frontier = [root]
    for depth in range(_MAX_DEPTH + 1):
        children: list[Path] = []
        for folder in frontier:
            entries = sorted(_entries(folder), key=lambda path: path.name)
            for entry in entries:
                if budget <= 0:
                    return [pack for pack in packs if pack.name in seen]
                budget -= 1
                kind = _kind(entry)
                if kind == stat.S_IFREG:
                    for pack in packs:
                        if pack.name not in seen and any(
                            fnmatch(entry.name, pattern) for pattern in pack.detect
                        ):
                            seen.add(pack.name)
                elif kind == stat.S_IFDIR and depth < _MAX_DEPTH and not _skipped(entry.name):
                    children.append(entry)
        frontier = children
    return [pack for pack in packs if pack.name in seen]

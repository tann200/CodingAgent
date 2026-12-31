"""The copy of the project the quality checks run in (D3).

The proof and the stability check copy the project into a temporary folder,
run the tests there and never touch the real project, also not for a second.
``with project_copy(root) as copy:`` makes the copy and removes it when the
block ends, however the block ends.  ``.git``, ``node_modules``, ``bin``,
``obj``, ``target`` and the caches of every kind are left out of the copy,
and ``node_modules`` is linked into it so the tests find their packages (a
junction on Windows, where a symlink needs rights).  A project of more than
2,000 files or 200 MB raises ``CopyError``: it is not checked, and that is
said.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Tuple

#: Directories a copy leaves out: the repository, packages (linked instead),
#: build outputs and caches of every kind.
_SKIP = (
    ".git", "node_modules", "bin", "obj", "target", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv", "dist",
    ".tox", ".nox", "coverage", ".next", ".nuxt", ".cache", "*.egg-info",
)
_MAX_FILES = 2000
_MAX_BYTES = 200 * 1024 * 1024


class CopyError(Exception):
    """The copy could not be made.

    ``too_big``: the project is over the limit of files or bytes; otherwise
    the copy itself failed.  Neither is a test result — the caller says so.
    """

    def __init__(self, reason: str, *, too_big: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.too_big = too_big


def _tree_size(root: Path) -> Tuple[int, int]:
    """``(files, bytes)`` of what a copy would hold."""
    files = size = 0
    for current, folders, names in os.walk(root):
        folders[:] = [
            name for name in folders
            if name not in _SKIP and not name.startswith(".git") and not name.endswith(".egg-info")
        ]
        for name in names:
            if name in _SKIP:
                continue
            path = Path(current) / name
            try:
                if path.is_symlink():
                    continue
                size += path.stat().st_size
            except OSError:
                continue
            files += 1
    return files, size


def _link(source: Path, link: Path) -> None:
    """A directory link into the copy: a symlink where allowed, a junction
    on Windows, which needs no rights."""
    try:
        link.symlink_to(source, target_is_directory=True)
        return
    except OSError:
        if os.name != "nt":
            return
    _junction(source, link)


def _junction(source: Path, link: Path) -> None:
    """Not through ``cmd /c mklink``: a "&" in the name of a folder would be a command there."""
    import _winapi

    try:
        _winapi.CreateJunction(str(source), str(link))  # type: ignore[attr-defined,unused-ignore]
    except OSError:
        return


@contextmanager
def project_copy(root: Path) -> Iterator[Path]:
    """The project copied into a temporary folder: ``with project_copy(root)
    as copy:``.  The copy is removed when the block ends, however it ends.
    ``CopyError`` when the project is over the limit or the copy fails."""
    files, size = _tree_size(root)
    if files > _MAX_FILES or size > _MAX_BYTES:
        raise CopyError(
            f"{files} files and {size // (1024 * 1024)} MB, over the limit of "
            f"{_MAX_FILES} files or {_MAX_BYTES // (1024 * 1024)} MB",
            too_big=True,
        )
    temp = Path(tempfile.mkdtemp(prefix="codingagent-proof-"))
    try:
        copy = temp / "project"
        try:
            shutil.copytree(root, copy, ignore=shutil.ignore_patterns(*_SKIP), symlinks=True)
        except (OSError, shutil.Error) as exc:
            raise CopyError(f"the copy failed: {exc}") from exc
        packages = root / "node_modules"
        if packages.is_dir():
            _link(packages, copy / "node_modules")
        yield copy
    finally:
        shutil.rmtree(temp, ignore_errors=True)


__all__ = ["CopyError", "project_copy"]

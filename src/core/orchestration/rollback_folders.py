"""Removing the folders that an undone step created (FA26-73).

Files of the step are gone before their folder is.  Anything else in it may belong to the
user and stays, with the folder; caches and build output are made again by their tools.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, List


def created_folders_last(snapshots: List[Any], root: Path) -> List[Any]:
    """The same entries; folders that did not exist before come last, the deepest first."""
    def is_new_folder(snap: Any) -> bool:
        folder = root / snap.path
        return not snap.exists and not snap.remove_empty_directory and folder.is_dir() and not folder.is_symlink()

    late = [snap for snap in snapshots if is_new_folder(snap)]
    names = {id(snap) for snap in late}
    late.sort(key=lambda snap: len(Path(snap.path).parts), reverse=True)
    return [snap for snap in snapshots if id(snap) not in names] + late


def remove_created_folder(folder: Path, root: Path) -> None:
    """Remove *folder*; ``OSError`` when something in it is not of the step."""
    from src.core.orchestration.graph.build_output import is_build_folder

    for child in list(folder.iterdir()):
        if child.is_dir() and not child.is_symlink() and is_build_folder(root.resolve(), child.resolve()):
            shutil.rmtree(child)
        elif child.is_dir() and not child.is_symlink():
            remove_created_folder(child, root)  # a folder in between, made along with a file
    folder.rmdir()


__all__ = ["created_folders_last", "remove_created_folder"]

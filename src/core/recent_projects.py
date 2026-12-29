"""The projects of the user, newest first. Kept with the settings of the user, never in a project."""

from __future__ import annotations

import json
import os
from pathlib import Path

from src.core.io_utils import atomic_write_json
from src.core.paths import get_data_dir

_LIMIT = 20
_NEARBY_LIMIT = 30


def _file() -> Path:
    return get_data_dir() / "recent_projects.json"


def is_project(folder: Path) -> bool:
    """A folder to work in: not a whole drive and not the home folder."""
    try:
        path = folder.resolve()
        return path.is_dir() and path != path.parent and path != Path.home().resolve()
    except (OSError, RuntimeError, ValueError):
        return False


def recent_projects() -> list[str]:
    """Projects that were opened and still exist."""
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in saved if isinstance(p, str) and is_project(Path(p))] if isinstance(saved, list) else []


def remember_project(folder: Path) -> None:
    """Put *folder* first. A list that cannot be written is no reason to stop."""
    if not is_project(folder):
        return
    path = str(folder.resolve())
    key = os.path.normcase(path)
    rest = [p for p in recent_projects() if os.path.normcase(p) != key]
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(_file(), [path, *rest][:_LIMIT], mode=0o600)
    except OSError:
        return


def nearby_projects() -> list[str]:
    """Repositories beside CodingAgent and beside the projects that are known, for the first start."""
    known = recent_projects()
    places = dict.fromkeys([Path(__file__).resolve().parents[2].parent, *(Path(p).parent for p in known)])
    seen, found = {os.path.normcase(p) for p in known}, []
    for place in places:
        try:
            folders = sorted(place.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for folder in folders:
            key = os.path.normcase(str(folder))
            if key not in seen and (folder / ".git").exists() and is_project(folder):
                seen.add(key)
                found.append(str(folder))
    return found[:_NEARBY_LIMIT]

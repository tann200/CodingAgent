"""Give back the files of one prompt, and bring the change again (TUI-34).

The snapshot of a run is deleted when its work is kept.  Before that, the files are
remembered here as they were and as the run left them: in memory only, for this process.
A file that is not as it was left is never touched; it is named instead.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.core.orchestration._rollback_helpers import FileSnapshot, _is_safe_snapshot_target, _read_snapshot_payload
from src.core.orchestration.rollback_manager import NEW_FOLDERS_KEY, RollbackManager

logger = logging.getLogger(__name__)

MOST_CHARS = 50_000_000
_ATTR = "_turn_files"
_FOLDER = "__DIRECTORY__"

_State = Optional[Tuple[int, int]]


@dataclass
class TurnFiles:
    """What one prompt changed: for each path the file before, and as the run left it."""

    root: Path
    files: Dict[str, Tuple[FileSnapshot, FileSnapshot]] = field(default_factory=dict)
    #: Changed by a command: there is no copy of the file before.
    outside: List[str] = field(default_factory=list)
    #: The change was too large to be remembered.
    lost: bool = False
    known: Dict[str, _State] = field(default_factory=dict)
    #: In a step that was undone by the engine: as before, only with a new time.
    undone: set[str] = field(default_factory=set)

    @property
    def size(self) -> int:
        return sum(len(item.content or "") for pair in self.files.values() for item in pair)

    def forget(self) -> None:
        self.lost = self.lost or bool(self.files)
        self.files = {}


@dataclass
class PutBack:
    done: List[str] = field(default_factory=list)
    #: Changed since then by somebody else, and so not touched.
    left: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)


def _stat(path: str) -> _State:
    try:
        found = Path(path).stat()
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size


def _session_files(orch: Any) -> List[str]:
    paths = getattr(orch, "_session_modified_files", None)
    return [str(path) for path in list(paths)] if isinstance(paths, (set, list, tuple)) else []


def begin_turn(orch: Any) -> None:
    root = Path(str(getattr(orch, "working_dir", None) or ".")).resolve()
    setattr(orch, _ATTR, TurnFiles(root, known={path: _stat(path) for path in _session_files(orch)}))


def finish_turn(orch: Any) -> Optional[TurnFiles]:
    turn = getattr(orch, _ATTR, None)
    setattr(orch, _ATTR, None)
    if not isinstance(turn, TurnFiles):
        return None
    for path in _session_files(orch):
        if path in turn.known and turn.known[path] == _stat(path):
            continue
        try:
            absolute = Path(path) if Path(path).is_absolute() else turn.root / path
            name = absolute.resolve().relative_to(turn.root).as_posix()
        except (OSError, ValueError):
            continue
        if name not in turn.files and name not in turn.undone:
            turn.outside.append(name)
    turn.outside.sort()
    turn.known = {}
    if turn.size > MOST_CHARS:
        turn.forget()
    return turn


def _now(root: Path, name: str) -> Optional[FileSnapshot]:
    """The path as it is now; ``None`` when it cannot be read or is not to be read."""
    path = root / name
    try:
        if path.is_symlink() or path.resolve() != root / Path(name):
            return None
        if path.is_dir():
            return FileSnapshot(path=name, content=_FOLDER)
        if not path.exists():
            return FileSnapshot(path=name, exists=False)
        if not _is_safe_snapshot_target(path, root):
            return None
        content, encoding, _raw = _read_snapshot_payload(path)
        return FileSnapshot(path=name, content=content, encoding=encoding, checksum="kept", mode=path.stat().st_mode & 0o777)
    except (OSError, RuntimeError):
        return None


def _is_folder(item: FileSnapshot) -> bool:
    return item.content == _FOLDER and not item.checksum


def _same(one: FileSnapshot, other: FileSnapshot) -> bool:
    if not one.exists or not other.exists:
        return one.exists == other.exists
    return (one.content, one.encoding, _is_folder(one)) == (other.content, other.encoding, _is_folder(other))


def step_files(orch: Any) -> Dict[str, Tuple[FileSnapshot, FileSnapshot]]:
    """The files of the open step.  Called before its snapshot is deleted; never raises."""
    turn, step = getattr(orch, _ATTR, None), getattr(orch, "_step_snapshot_id", None)
    manager = getattr(orch, "rollback_manager", None)
    if not isinstance(turn, TurnFiles) or not step or manager is None:
        return {}
    found: Dict[str, Tuple[FileSnapshot, FileSnapshot]] = {}
    try:
        entries, about = manager._load_snapshot_data(step)
        folders = [
            FileSnapshot(path=str(name), exists=False, remove_empty_directory=True) for name in about.get(NEW_FOLDERS_KEY) or ()
        ]
        for before in [*(entries or ()), *folders]:
            name = Path(before.path).as_posix()
            after = _now(turn.root, name)
            if after is not None and name not in found and not _same(before, after):
                found[name] = (before, after)
    except Exception as exc:
        logger.warning("turn_undo: the files of the run are not remembered: %s", type(exc).__name__)
        return {}
    return found


def remember_step(orch: Any, found: Dict[str, Tuple[FileSnapshot, FileSnapshot]]) -> None:
    """The step was kept: its files belong to the prompt.  A later step continues an earlier one."""
    turn = getattr(orch, _ATTR, None)
    if isinstance(turn, TurnFiles):
        for name, (before, after) in found.items():
            turn.files[name] = (turn.files[name][0] if name in turn.files else before, after)


def note_undone_step(orch: Any) -> None:
    turn = getattr(orch, _ATTR, None)
    if isinstance(turn, TurnFiles):
        turn.undone.update(step_files(orch))


def _folder_can_go(root: Path, name: str, going: Iterable[str]) -> bool:
    """Nothing is in it that the change did not make."""
    known = set(going)
    try:
        return all(child.relative_to(root).as_posix() in known for child in (root / name).rglob("*"))
    except OSError:
        return False


def put_back(turn: TurnFiles, *, again: bool = False) -> PutBack:
    """Undo the change of *turn*, or make it *again*."""
    result, wanted = PutBack(), []
    for name, (before, after) in sorted(turn.files.items()):
        want, expected = (after, before) if again else (before, after)
        now = _now(turn.root, name)
        if now is None or not (_same(now, expected) or _same(now, want)):
            result.left.append(name)
        elif not _same(now, want):
            if _is_folder(now) and not want.exists and not _folder_can_go(turn.root, name, turn.files):
                continue  # something of the user is in the folder: it stays
            wanted.append(want)
    if wanted:
        manager = RollbackManager(str(turn.root), private=True)
        manager.snapshots["turn"] = wanted
        failed = {str(item.get("path")) for item in manager.rollback("turn", force=True, reason="turn_undo").get("failed_files") or ()}
        folders = {name for name, pair in turn.files.items() if any(_is_folder(item) for item in pair)}
        for item in wanted:
            name = Path(item.path).as_posix()
            if item.path in failed:
                result.failed.append(name)
            elif name not in folders:
                result.done.append(name)
    return result


__all__ = ["MOST_CHARS", "PutBack", "TurnFiles", "begin_turn", "finish_turn", "note_undone_step", "put_back", "remember_step", "step_files"]

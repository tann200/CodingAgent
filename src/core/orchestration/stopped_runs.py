"""A run that was killed leaves its files half changed; the next start says so (FE30-7).

A power cut, a closed terminal or ``kill -9`` runs no last words.  So each run leaves a small file in
``.codingAgent/running`` while it works.  One whose process is gone becomes a note of unfinished work, with
what the run had changed, and can be gone on with like any other.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

from src.core.io_utils import is_private_mode
from src.core.security.redaction import redact_secrets

logger = logging.getLogger(__name__)

_FOLDER = Path(".codingAgent") / "running"
_ATTR = "_running_file"
#: The number of a dead process is given to another one some day.
_LONGEST_S = 7 * 24 * 3600


def _write(path: Path, note: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")


@contextmanager
def noted_while_running(orch: Any, messages: Any) -> Iterator[None]:
    """Trouble with the note never stops the run."""
    folder = getattr(orch, "working_dir", None)
    if not folder or is_private_mode() or getattr(orch, "private", False) is True:
        yield
        return
    path = Path(str(folder)) / _FOLDER / f"{os.getpid()}-{uuid.uuid4().hex[:8]}.json"
    task = messages[-1].get("content") if isinstance(messages, list) and messages and isinstance(messages[-1], dict) else ""
    note = {"pid": os.getpid(), "task": redact_secrets(task)[:20_000] if isinstance(task, str) else ""}
    try:
        _write(path, note)
        setattr(orch, _ATTR, (path, note))
    except OSError as exc:
        logger.debug("the run is not noted: %s", exc)
    try:
        yield
    finally:
        setattr(orch, _ATTR, None)
        path.unlink(missing_ok=True)


def note_step(orch: Any, step: str) -> None:
    """The snapshot that holds the files as they were."""
    noted = getattr(orch, _ATTR, None)
    if isinstance(noted, tuple):
        try:
            _write(noted[0], {**noted[1], "step": step})
        except OSError as exc:
            logger.debug("the step is not noted: %s", exc)


def _is_over(path: Path, note: Dict[str, Any]) -> bool:
    from src.tools.file_lock import _process_alive

    pid = note.get("pid")
    if type(pid) is not int or pid <= 0:
        return True
    if pid == os.getpid():
        return False
    return not _process_alive(pid) or time.time() - path.stat().st_mtime > _LONGEST_S


def take_up_stopped_runs(root: Path) -> str:
    """Note the work of runs that were killed; the words for the user, or ""."""
    from src.core.orchestration.rollback_manager import RollbackManager
    from src.core.orchestration.unfinished import _changes, _note

    root = Path(root).resolve()
    numbers: List[int] = []
    files: List[str] = []
    for path in sorted((root / _FOLDER).glob("*.json")) if not is_private_mode() else []:
        try:
            note = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(note, dict) or not _is_over(path, note):
                continue
            path.unlink()  # first: two starts at once note it only once
            if not isinstance(note.get("step"), str):
                continue
            orch = SimpleNamespace(rollback_manager=RollbackManager(str(root)), _step_snapshot_id=note["step"])
            names, patch = _changes(orch, root)
            if not names:
                continue
            why = [{"check": "run", "details": "The program was stopped in the middle of the work. Nothing was checked."}]
            numbers.append(_note(root, str(note.get("task") or "(the task is not known)"), names, why, patch)["number"])
            files += names
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("a stopped run could not be noted: %s", type(exc).__name__)
    if not numbers:
        return ""
    more = f", and {len(files) - 5} more" if len(files) > 5 else ""
    return (
        f"The last run was stopped in the middle and left changes in {', '.join(files[:5])}{more}. "
        f"Go on: /unfinished {numbers[-1]} or codingagent --unfinished {numbers[-1]}. What it changed: .codingAgent/unfinished/{numbers[-1]}.patch"
    )


__all__ = ["note_step", "noted_while_running", "take_up_stopped_runs"]

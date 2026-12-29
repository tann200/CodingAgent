"""FA26-10: a deletion publishes FileDeleted.

`delete_file` carries side_effects=["write"], so it lands in the write
branch of post_hooks._record_file_side_effects; the dedicated
`elif name == "delete_file"` branch that published FileDeleted never
ran (the tasklist trap names it).  The TUI subscribes to FileDeleted
(_on_file_deleted posts "[deleted] <path>"), so its deletion indicator
was dead.  The write branch now publishes FileDeleted for a deletion
that really removed the file — and not FileModified beside it, the
[deleted] signal is the truthful one — and FileModified for every other
write.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, List
from unittest.mock import MagicMock

from src.core.messaging.event_types import FileDeleted, FileModified
from src.core.orchestration.pipeline.post_hooks import _record_file_side_effects


def _make_orch(wd: Path) -> Any:
    orch = MagicMock()
    orch.working_dir = str(wd)
    orch._session_modified_files = set()
    orch._session_deleted_files = set()
    orch.event_bus = MagicMock()
    return orch


def _published(orch: Any) -> List[Any]:
    return [call.args[0] for call in orch.event_bus.publish_typed.call_args_list]


def test_a_deletion_publishes_file_deleted(tmp_path: Path) -> None:
    (tmp_path / "gone.py").write_text("A = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path)
    (tmp_path / "gone.py").unlink()  # delete_file removed it
    _record_file_side_effects(
        orch,
        "delete_file",
        {"path": "gone.py"},
        {"side_effects": ["write"]},
        "gone.py",
        contextlib.nullcontext(),
        res={"status": "ok"},
    )
    events = _published(orch)
    deleted = [e for e in events if isinstance(e, FileDeleted)]
    assert len(deleted) == 1
    assert deleted[0].path == str((tmp_path / "gone.py").resolve())
    # A deletion is not also a modification.
    assert not any(isinstance(e, FileModified) for e in events)


def test_a_write_publishes_file_modified(tmp_path: Path) -> None:
    (tmp_path / "stay.py").write_text("B = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path)
    _record_file_side_effects(
        orch,
        "write_file",
        {"path": "stay.py"},
        {"side_effects": ["write"]},
        "stay.py",
        contextlib.nullcontext(),
        res={"status": "ok"},
    )
    events = _published(orch)
    assert any(isinstance(e, FileModified) for e in events)
    assert not any(isinstance(e, FileDeleted) for e in events)


def test_a_delete_file_that_left_the_file_publishes_modified(
    tmp_path: Path,
) -> None:
    """The write-branch audit edge: a delete_file call that left the
    file behind is a modification, not a deletion, and is not audited."""
    (tmp_path / "left.py").write_text("C = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path)
    _record_file_side_effects(
        orch,
        "delete_file",
        {"path": "left.py"},
        {"side_effects": ["write"]},
        "left.py",
        contextlib.nullcontext(),
        res={"status": "ok"},
    )
    events = _published(orch)
    assert any(isinstance(e, FileModified) for e in events)
    assert not any(isinstance(e, FileDeleted) for e in events)
    assert str((tmp_path / "left.py").resolve()) not in orch._session_deleted_files

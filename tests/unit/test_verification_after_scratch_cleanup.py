"""FA26-5 regression: verification accepts AUDITED deletions only.

Audit 2026-12-26: ``scan_files_for_verification`` tolerated exactly one
deleted file (the ``deletion_verification`` path); every other removal
from a scratch-cleanup run counted as ``missing`` and failed the whole
verification (status ``error`` under ``require_complete``).  The card
fix:

1. ``task_lifecycle`` resets ``orch._session_deleted_files`` per task.
2. ``post_hooks._record_file_side_effects`` -- in the REACHABLE
   ``"write" in side_effects`` branch (``delete_file`` carries
   ``side_effects=["write"]``; the dedicated ``elif name ==
   "delete_file"`` branch never runs, FA26-10) -- records the resolved
   path only when the file is actually gone; a ``delete_file`` that
   left the file behind is discarded.
3. ``static_scanner.scan_files_for_verification`` accepts
   ``confirmed_deletions: Iterable[str] = ()``.
4. ``verification_node`` passes the session set.

Traps honoured: a file that vanished WITHOUT ``delete_file`` must still
fail (unaudited vanish -> ``gaps["missing"]``); a re-created file is
scanned normally (the deletion set only exempts files that are missing).
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from src.core.orchestration.pipeline.post_hooks import _record_file_side_effects
from src.core.security.static_scanner import scan_files_for_verification


def _make_orch(wd: Path) -> Any:
    """Minimal orchestrator stand-in for the file-side-effects hook."""
    orch = MagicMock()
    orch.working_dir = str(wd)
    orch._session_modified_files = set()
    orch._session_deleted_files = set()  # post task-start reset (FA26-5 step 1)
    orch.event_bus = MagicMock()
    return orch


def _delete_file_hook(orch: Any, rel_path: str) -> None:
    """Drive the real post-hook path a successful ``delete_file`` reaches.

    ``delete_file`` is registered with ``side_effects=["write"]``, so it
    lands in the write branch -- exactly the branch the card amends.
    """
    _record_file_side_effects(
        orch,
        "delete_file",
        {"path": rel_path},
        {"side_effects": ["write"]},
        rel_path,
        contextlib.nullcontext(),
        res={"status": "ok"},
    )


def test_two_audited_deletions_pass_verification(tmp_path: Path) -> None:
    """Card scenario: two delete_file-audited removals no longer fail verification."""
    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text("VALUE = 1\n", encoding="utf-8")

    orch = _make_orch(tmp_path)
    (tmp_path / "a.py").unlink()
    (tmp_path / "b.py").unlink()
    _delete_file_hook(orch, "a.py")
    _delete_file_hook(orch, "b.py")

    # Both audited paths recorded (resolved, as post_hooks records them).
    assert len(orch._session_deleted_files) == 2
    assert {str((tmp_path / n).resolve()) for n in ("a.py", "b.py")} == set(
        orch._session_deleted_files
    )

    result = scan_files_for_verification(
        [str((tmp_path / n).resolve()) for n in ("a.py", "b.py", "c.py")],
        tmp_path,
        require_complete=True,
        confirmed_deletions=orch._session_deleted_files,
    )
    assert result["status"] == "ok", result
    assert result["checked_files"] == 1  # only c.py was scanned
    assert result["excluded"].get("confirmed_deletion") == 2
    assert not result.get("unverified")


def test_unaudited_vanished_file_fails_verification(tmp_path: Path) -> None:
    """Card trap: a file that vanished WITHOUT delete_file must still fail."""
    (tmp_path / "x.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "y.py").write_text("VALUE = 2\n", encoding="utf-8")
    (tmp_path / "y.py").unlink()  # e.g. removed via bash -- never audited

    strict = scan_files_for_verification(
        ["x.py", "y.py"], tmp_path, require_complete=True, confirmed_deletions=()
    )
    assert strict["status"] == "error", strict
    assert strict.get("unverified", {}).get("missing") == 1

    loose = scan_files_for_verification(
        ["x.py", "y.py"], tmp_path, confirmed_deletions=()
    )
    assert loose["status"] == "incomplete", loose


def test_recreated_file_is_scanned(tmp_path: Path) -> None:
    """Card scenario: a re-created file is scanned, not exempted by the set."""
    (tmp_path / "r.py").write_text("OLD = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path)
    (tmp_path / "r.py").unlink()
    _delete_file_hook(orch, "r.py")
    assert orch._session_deleted_files, "the deletion must be audited first"

    (tmp_path / "r.py").write_text("NEW = 2\n", encoding="utf-8")  # re-created
    result = scan_files_for_verification(
        ["r.py"], tmp_path, confirmed_deletions=orch._session_deleted_files
    )
    assert result["status"] == "ok", result
    assert result["checked_files"] == 1  # present again -> scanned
    assert "confirmed_deletion" not in result["excluded"]


def test_delete_hook_records_only_gone_files(tmp_path: Path) -> None:
    """The write-branch audit: record only real removals; other tools never."""
    (tmp_path / "gone.py").write_text("A = 1\n", encoding="utf-8")
    (tmp_path / "stay.py").write_text("B = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path)

    (tmp_path / "gone.py").unlink()
    _delete_file_hook(orch, "gone.py")  # file gone -> recorded
    _delete_file_hook(orch, "stay.py")  # file still there -> discarded

    recorded = {Path(p) for p in orch._session_deleted_files}
    assert (tmp_path / "gone.py").resolve() in recorded
    assert (tmp_path / "stay.py").resolve() not in recorded

    # A non-delete write tool touches modified-files tracking only.
    _record_file_side_effects(
        orch,
        "write_file",
        {"path": "stay.py"},
        {"side_effects": ["write"]},
        "stay.py",
        contextlib.nullcontext(),
        res={"status": "ok"},
    )
    recorded = {Path(p) for p in orch._session_deleted_files}
    assert (tmp_path / "stay.py").resolve() not in recorded
    assert str((tmp_path / "stay.py").resolve()) in orch._session_modified_files


def test_re_creation_clears_the_deleted_mark(tmp_path: Path) -> None:
    """FA26-14: a write tool that re-creates a deleted file clears its mark.

    The stale mark's harm: the deletion set is only consulted for MISSING
    files, so a re-created file is scanned normally -- but the stale mark
    lets a SECOND, unaudited vanish pass as a confirmed deletion.  With
    the discard, the FA26-5 trap holds again.
    """
    (tmp_path / "r.py").write_text("OLD = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path)
    (tmp_path / "r.py").unlink()
    _delete_file_hook(orch, "r.py")
    assert str((tmp_path / "r.py").resolve()) in orch._session_deleted_files

    (tmp_path / "r.py").write_text("NEW = 2\n", encoding="utf-8")  # re-created
    _record_file_side_effects(
        orch,
        "write_file",
        {"path": "r.py"},
        {"side_effects": ["write"]},
        "r.py",
        contextlib.nullcontext(),
        res={"status": "ok"},
    )
    assert str((tmp_path / "r.py").resolve()) not in orch._session_deleted_files

    (tmp_path / "r.py").unlink()  # vanishes again, NOT via delete_file
    strict = scan_files_for_verification(
        ["r.py"],
        tmp_path,
        require_complete=True,
        confirmed_deletions=orch._session_deleted_files,
    )
    assert strict["status"] == "error", strict
    assert strict.get("unverified", {}).get("missing") == 1


def test_files_under_an_audited_deleted_folder_pass_verification(tmp_path: Path) -> None:
    """Q10(1)/D11: ``delete_file`` on a folder audits the FOLDER path only; the
    files inside it vanish with it and count as confirmed deletions, not
    ``missing`` -- the run's note must not say "N file(s) could not be read".
    """
    import shutil

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "a.py").write_text("A = 1\n", encoding="utf-8")
    (scratch / "b.py").write_text("B = 2\n", encoding="utf-8")
    (tmp_path / "keep.py").write_text("K = 3\n", encoding="utf-8")

    orch = _make_orch(tmp_path)
    shutil.rmtree(scratch)
    _delete_file_hook(orch, "scratch")  # the folder is gone -> audited
    assert str((tmp_path / "scratch").resolve()) in orch._session_deleted_files

    result = scan_files_for_verification(
        ["scratch/a.py", "scratch/b.py", "keep.py"],
        tmp_path,
        require_complete=True,
        confirmed_deletions=orch._session_deleted_files,
    )
    assert result["status"] == "ok", result
    assert result["checked_files"] == 1  # only keep.py was scanned
    assert result["excluded"].get("confirmed_deletion") == 2
    assert not result.get("unverified")


def test_files_under_an_unaudited_deleted_folder_still_fail(tmp_path: Path) -> None:
    """The FA26-5 trap holds under the Q10(1) rule: a folder removed WITHOUT
    ``delete_file`` is not audited, so its files still count as missing.
    """
    import shutil

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "a.py").write_text("A = 1\n", encoding="utf-8")
    shutil.rmtree(scratch)  # removed via bash -- never audited

    strict = scan_files_for_verification(
        ["scratch/a.py"], tmp_path, require_complete=True, confirmed_deletions=()
    )
    assert strict["status"] == "error", strict
    assert strict.get("unverified", {}).get("missing") == 1


def test_rename_over_a_deleted_path_clears_the_mark(tmp_path: Path) -> None:
    """FA26-14 edge: renaming onto a deleted path re-creates it; the mark goes."""
    (tmp_path / "x.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / "y.py").write_text("Y = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path)
    (tmp_path / "y.py").unlink()
    _delete_file_hook(orch, "y.py")
    assert str((tmp_path / "y.py").resolve()) in orch._session_deleted_files

    (tmp_path / "y.py").write_text("Y = 2\n", encoding="utf-8")  # the rename re-creates the target
    _record_file_side_effects(
        orch,
        "rename_file",
        {"path": "x.py", "new_path": "y.py"},
        {"side_effects": ["write"]},
        "x.py",
        contextlib.nullcontext(),
        res={"status": "ok"},
    )
    assert str((tmp_path / "y.py").resolve()) not in orch._session_deleted_files

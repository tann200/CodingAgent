"""FU23-H6 regression tests: snapshot journal persistence must fail closed.

Covers:
- append_to_snapshot returns False (and rolls back the in-memory journal)
  when disk persistence fails, instead of returning success.
- _load_snapshot_data distinguishes a corrupt journal from a missing one.
- rollback()/preview_rollback() report corrupt journals distinctly from
  "not found" so a lost capture never masquerades as "never captured".
- capture_preimages honors the metadata re-persist receipt.
- Stale *.tmp journal writes are swept at startup.
"""

from pathlib import Path

import pytest

from src.core.orchestration._rollback_helpers import JOURNAL_CORRUPT_KEY
from src.core.orchestration.rollback_manager import RollbackManager


def _manager(tmp_path: Path, *files: str) -> RollbackManager:
    mgr = RollbackManager(str(tmp_path))
    for name in files:
        (tmp_path / name).write_text(f"original {name}", encoding="utf-8")
    return mgr


class TestAppendPersistenceFailClosed:
    def test_append_returns_false_and_rolls_back_memory_on_persist_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        mgr = _manager(tmp_path, "a.py", "b.py")
        snap_id = mgr.snapshot_files(["a.py"])
        before = list(mgr.snapshots[snap_id])

        monkeypatch.setattr(mgr, "_persist_snapshot_disk", lambda *a, **k: False)
        assert mgr.append_to_snapshot(snap_id, "b.py") is False
        # In-memory journal must not have advanced past disk.
        assert mgr.snapshots[snap_id] == before

    def test_append_pops_newly_created_entry_on_persist_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        mgr = _manager(tmp_path, "x.py")
        monkeypatch.setattr(mgr, "_persist_snapshot_disk", lambda *a, **k: False)
        assert mgr.append_to_snapshot("step_new", "x.py") is False
        assert "step_new" not in mgr.snapshots

    def test_append_persists_journal_atomically_on_success(self, tmp_path: Path):
        mgr = _manager(tmp_path, "a.py", "b.py")
        snap_id = mgr.snapshot_files(["a.py"])
        assert mgr.append_to_snapshot(snap_id, "b.py") is True
        journal = mgr.snapshot_dir / f"{snap_id}.json"
        assert journal.exists()
        # No leftover temp files from the removed multi-tier writer.
        assert not list(mgr.snapshot_dir.glob("*.tmp"))
        import json

        data = json.loads(journal.read_text(encoding="utf-8"))
        assert {f["path"] for f in data["files"]} == {"a.py", "b.py"}


class TestCorruptVsMissingJournal:
    def test_load_distinguishes_corrupt_from_missing(self, tmp_path: Path):
        mgr = _manager(tmp_path, "a.py")
        snap_id = mgr.snapshot_files(["a.py"])

        missing_snaps, missing_meta = mgr._load_snapshot_data("never_captured_999")
        assert missing_snaps is None
        assert JOURNAL_CORRUPT_KEY not in missing_meta

        # Simulate a crash: journal on disk is corrupt and no in-memory copy.
        (mgr.snapshot_dir / f"{snap_id}.json").write_text("{not json", encoding="utf-8")
        fresh = RollbackManager(str(tmp_path))
        corrupt_snaps, corrupt_meta = fresh._load_snapshot_data(snap_id)
        assert corrupt_snaps is None
        assert corrupt_meta.get(JOURNAL_CORRUPT_KEY) is True

    def test_rollback_reports_corrupt_journal_distinctly(self, tmp_path: Path):
        mgr = _manager(tmp_path, "a.py")
        snap_id = mgr.snapshot_files(["a.py"])
        (mgr.snapshot_dir / f"{snap_id}.json").write_text("{not json", encoding="utf-8")
        fresh = RollbackManager(str(tmp_path))

        result = fresh.rollback(snap_id)
        assert result.get("ok") is False
        assert "corrupt" in result.get("error", "")

        missing = fresh.rollback("never_captured_999")
        assert missing.get("ok") is False
        assert "not found" in missing.get("error", "")

    def test_preview_reports_corrupt_journal_distinctly(self, tmp_path: Path):
        mgr = _manager(tmp_path, "a.py")
        snap_id = mgr.snapshot_files(["a.py"])
        (mgr.snapshot_dir / f"{snap_id}.json").write_text("[", encoding="utf-8")
        fresh = RollbackManager(str(tmp_path))

        result = fresh.preview_rollback(snap_id)
        assert result.get("ok") is False
        assert "corrupt" in result.get("error", "")


class TestCapturePreimagesMetadataReceipt:
    def test_metadata_repersist_failure_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        mgr = _manager(tmp_path, "a.py")
        snap_id = mgr.capture_preimages(["a.py"], snapshot_id="step_meta")
        assert snap_id == "step_meta"

        # Same target again: entry set unchanged -> metadata-only re-persist,
        # which must fail closed when the receipt says False.
        monkeypatch.setattr(mgr, "_persist_snapshot_disk", lambda *a, **k: False)
        with pytest.raises(OSError):
            mgr.capture_preimages(["a.py"], snapshot_id="step_meta")


class TestStartupTmpSweep:
    def test_stale_tmp_files_swept_at_startup(self, tmp_path: Path):
        mgr = _manager(tmp_path, "a.py")
        stale = mgr.snapshot_dir / "interrupted_write_123.tmp"
        stale.write_text("partial journal", encoding="utf-8")

        mgr2 = RollbackManager(str(tmp_path))
        assert not stale.exists()
        assert mgr2.snapshot_dir.exists()

    def test_private_mode_manager_does_not_create_snapshot_dir(
        self, tmp_path: Path
    ):
        priv = tmp_path / "priv_ws"
        priv.mkdir()
        mgr = RollbackManager(str(priv), private=True)
        assert not mgr.snapshot_dir.exists()

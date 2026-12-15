"""DP-7a: rollback preimage/revision association and conflict-aware restore."""

from __future__ import annotations

import json
from pathlib import Path

from src.core.orchestration.rollback_manager import RollbackManager


def test_preview_blocks_when_target_changed_after_snapshot(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("original", encoding="utf-8")
    (tmp_path / "b.txt").write_text("keep", encoding="utf-8")
    mgr = RollbackManager(str(tmp_path))

    sid = mgr.capture_preimages(["a.txt", "b.txt"], expected_revision=1, step_id="step-1")
    (tmp_path / "a.txt").write_text("mutated", encoding="utf-8")
    (tmp_path / "b.txt").write_text("keep-but-touched", encoding="utf-8")
    mgr.record_snapshot_post_state(sid, tracked_paths=["a.txt", "b.txt"], revision=1)

    # User/another step changed a.txt after the snapshot's post-mutation state.
    (tmp_path / "a.txt").write_text("user change", encoding="utf-8")

    preview = mgr.preview_rollback(sid, current_revision=1)
    assert preview["ok"] is True
    assert preview["can_restore"] is False
    assert any(c["path"] == "a.txt" for c in preview["conflicts"])
    assert "b.txt" in preview["restorable_paths"]

    result = mgr.rollback(sid, current_revision=1)
    assert result["ok"] is False
    assert result["error_code"] == "rollback_conflict"
    # Conflicted target must survive untouched; no partial restore.
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "user change"
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "keep-but-touched"


def test_rollback_restores_unchanged_targets_and_records_metadata(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("original", encoding="utf-8")
    mgr = RollbackManager(str(tmp_path))

    sid = mgr.capture_preimages(["a.txt"], expected_revision=2, step_id="step-2")
    (tmp_path / "a.txt").write_text("mutated", encoding="utf-8")
    mgr.record_snapshot_post_state(sid, tracked_paths=["a.txt"], revision=2)

    preview = mgr.preview_rollback(sid, current_revision=2)
    assert preview["ok"] is True
    assert preview["can_restore"] is True
    assert preview["conflicts"] == []
    assert preview["metadata"]["expected_post_edit_revision"] == 2

    result = mgr.rollback(sid, current_revision=2)
    assert result["ok"] is True
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "original"

    # Metadata persisted on disk (no content leakage beyond paths/fingerprints).
    data = json.loads((mgr.snapshot_dir / f"{sid}.json").read_text(encoding="utf-8"))
    assert data["metadata"]["expected_post_edit_revision"] == 2
    assert data["metadata"]["step_id"] == "step-2"
    assert "post_mutation_hashes" in data["metadata"]
    assert "original" not in json.dumps(data["metadata"])


def test_legacy_snapshot_without_post_state_remains_restorable(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("original", encoding="utf-8")
    mgr = RollbackManager(str(tmp_path))
    sid = mgr.snapshot_files(["a.txt"])
    (tmp_path / "a.txt").write_text("mutated", encoding="utf-8")

    preview = mgr.preview_rollback(sid)
    assert preview["ok"] is True
    assert preview["can_restore"] is True

    result = mgr.rollback(sid)
    assert result["ok"] is True
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "original"


def test_force_override_restores_despite_conflict(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("original", encoding="utf-8")
    mgr = RollbackManager(str(tmp_path))
    sid = mgr.capture_preimages(["a.txt"], expected_revision=1)
    (tmp_path / "a.txt").write_text("mutated", encoding="utf-8")
    mgr.record_snapshot_post_state(sid, tracked_paths=["a.txt"], revision=1)
    (tmp_path / "a.txt").write_text("user change", encoding="utf-8")

    result = mgr.rollback(sid, current_revision=1, force=True)
    assert result["ok"] is True
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "original"

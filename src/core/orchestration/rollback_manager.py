"""
Automated Rollback Manager for CodingAgent.

This module provides automated rollback functionality when verification fails,
allowing the agent to recover to a previous state.
"""

import base64
import hashlib
import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.orchestration.rollback_folders import created_folders_last, remove_created_folder
from src.core.orchestration._rollback_helpers import (
    JOURNAL_CORRUPT_KEY,
    FileSnapshot,
    _is_safe_snapshot_target,
    _read_snapshot_payload,
    _snapshot_from_dict,
    _snapshot_to_dict,
    _validate_snapshot_id,
)
from src.tools._path_utils import safe_resolve

logger = logging.getLogger(__name__)


#: Metadata: folders that did not exist before a new file was written (TUI-34).
NEW_FOLDERS_KEY = "new_folders"


class RollbackManager:
    """
    Manages automated rollback on verification failure.

    Enhanced for DAG support:
    - Tracks snapshots by step_id for wave-based rollback
    - Supports atomic multi-file commits per step
    - Allows rollback to specific step without affecting others

    Usage:
        rollback_mgr = RollbackManager(workdir)

        # Before making changes
        rollback_mgr.snapshot_files(["src/main.py", "src/utils.py"])

        # After verification fails
        if not verification_passed:
            rollback_mgr.rollback()
    """

    def __init__(self, workdir: str, *, private: bool = False):
        self.workdir = Path(workdir)
        self.private = bool(private)
        if self.private:
            self.snapshot_dir = self.workdir / ".codingAgent" / "snapshots"
        else:
            try:
                from src.tools.tools_config import agent_context_path

                self.snapshot_dir = agent_context_path(self.workdir) / "snapshots"
            except Exception:
                self.snapshot_dir = self.workdir / ".codingAgent" / "snapshots"
            self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        # FU23-H6: remove temp files left by interrupted journal writes.
        for stale_tmp in self.snapshot_dir.glob("*.tmp"):
            try:
                stale_tmp.unlink()
            except OSError:
                pass
        self.current_snapshot: Optional[str] = None
        self.snapshots: Dict[str, List[FileSnapshot]] = {}
        self._private_metadata: Dict[str, Dict[str, Any]] = {}
        self._step_to_snapshot: Dict[str, str] = {}

    def _compute_checksum(self, content: str) -> str:
        """Compute a simple checksum for file content."""
        return hashlib.md5(content.encode(), usedforsecurity=False).hexdigest()

    _SKIP_SNAPSHOT_DIRS = frozenset(
        {
            ".codingAgent",
            ".agent-context",
            ".git",
            ".venv",
            "venv",
            "node_modules",
            "__pycache__",
        }
    )
    _MAX_SNAPSHOT_FILE_BYTES = 5 * 1024 * 1024

    def _snapshot_directory_children(
        self, dir_path: Path, *, require_complete: bool = False,
    ) -> List[FileSnapshot]:
        """Recursively snapshot all items inside a directory (excluding internal dirs/large files)."""
        snaps: List[FileSnapshot] = []

        def on_error(error: OSError) -> None:
            if require_complete:
                raise error

        try:
            snap_root = self.snapshot_dir.resolve()
        except Exception:
            snap_root = self.snapshot_dir
        try:
            for root_str, dirnames, filenames in os.walk(dir_path, onerror=on_error):
                if require_complete and any(
                    d in self._SKIP_SNAPSHOT_DIRS or (Path(root_str) / d).resolve() == snap_root
                    for d in dirnames
                ):
                    raise OSError("directory includes an excluded subtree")
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if d not in self._SKIP_SNAPSHOT_DIRS
                    and (Path(root_str) / d).resolve() != snap_root
                )
                for entry_name in dirnames + sorted(filenames):
                    child = Path(root_str) / entry_name
                    if not _is_safe_snapshot_target(child, self.workdir):
                        if require_complete:
                            raise OSError("directory includes an unsafe snapshot target")
                        logger.debug("Skipping unsafe/symlink/secret child in snapshot: %s", child)
                        continue
                    try:
                        rel_p = child.relative_to(self.workdir).as_posix()
                    except Exception:
                        rel_p = str(child)
                    if child.is_dir():
                        snaps.append(
                            FileSnapshot(
                                path=rel_p,
                                content="__DIRECTORY__",
                                timestamp=datetime.now().isoformat(),
                                checksum="",
                                exists=True,
                            )
                        )
                    elif child.is_file():
                        try:
                            st = child.stat()
                            if st.st_size > self._MAX_SNAPSHOT_FILE_BYTES:
                                if require_complete:
                                    raise OSError("directory includes an oversized snapshot target")
                                logger.debug(
                                    "Skipping oversized file in snapshot (%d bytes): %s",
                                    st.st_size,
                                    rel_p,
                                )
                                continue
                            child_content, child_enc, child_raw = _read_snapshot_payload(child)
                            snaps.append(
                                FileSnapshot(
                                    path=rel_p,
                                    content=child_content,
                                    timestamp=datetime.now().isoformat(),
                                    checksum=hashlib.sha256(child_raw).hexdigest()[:16],
                                    exists=True,
                                    encoding=child_enc,
                                    mode=st.st_mode & 0o777,
                                )
                            )
                        except Exception as err:
                            if require_complete:
                                raise
                            logger.warning(f"Failed to snapshot directory child {rel_p}: {err}")
                    elif require_complete:
                        raise OSError("directory includes an unsupported snapshot target")
        except Exception as e:
            if require_complete:
                raise
            logger.warning(f"Failed to scan directory {dir_path}: {e}")
        return snaps

    def _normalize_rel_path(self, resolved_path: Path) -> str:
        """Return canonical workspace-relative POSIX path for snapshot deduplication."""
        try:
            return resolved_path.resolve().relative_to(self.workdir.resolve()).as_posix()
        except Exception:
            try:
                return resolved_path.relative_to(self.workdir).as_posix()
            except Exception:
                return resolved_path.as_posix()

    def snapshot_files(
        self, file_paths: List[str], snapshot_id: Optional[str] = None
    ) -> str:
        """
        Take a snapshot of the specified files.

        Args:
            file_paths: List of file paths to snapshot
            snapshot_id: Optional ID for this snapshot (generated if not provided)

        Returns:
            Snapshot ID
        """
        snapshot_id = _validate_snapshot_id(
            snapshot_id or datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        )
        snapshots: List[FileSnapshot] = []
        seen_paths: set[str] = set()

        for file_path in file_paths:
            raw_candidate = (
                Path(file_path)
                if Path(file_path).is_absolute()
                else self.workdir / file_path
            )
            if raw_candidate.is_symlink():
                logger.warning(f"snapshot_files: symlink '{file_path}' skipped")
                continue
            try:
                path = safe_resolve(file_path, self.workdir)
            except (PermissionError, ValueError):
                logger.warning(
                    f"snapshot_files: path '{file_path}' escapes workspace — skipping"
                )
                continue
            if path.exists() and not _is_safe_snapshot_target(path, self.workdir):
                logger.warning(f"snapshot_files: unsafe/secret path '{file_path}' skipped")
                continue
            norm_path = self._normalize_rel_path(path)
            if norm_path in seen_paths:
                continue
            seen_paths.add(norm_path)
            if not path.exists():
                snapshots.append(
                    FileSnapshot(
                        path=norm_path,
                        content=None,
                        timestamp=datetime.now().isoformat(),
                        checksum="",
                        exists=False,
                    )
                )
                continue

            if path.is_dir():
                snapshots.append(
                    FileSnapshot(
                        path=norm_path,
                        content="__DIRECTORY__",
                        timestamp=datetime.now().isoformat(),
                        checksum="",
                        exists=True,
                    )
                )
                for child_snap in self._snapshot_directory_children(path):
                    if child_snap.path not in seen_paths:
                        snapshots.append(child_snap)
                        seen_paths.add(child_snap.path)
                continue

            try:
                st_mode = path.stat().st_mode & 0o777
                content, enc, raw_bytes = _read_snapshot_payload(path)
                snapshots.append(
                    FileSnapshot(
                        path=norm_path,
                        content=content,
                        timestamp=datetime.now().isoformat(),
                        checksum=hashlib.sha256(raw_bytes).hexdigest()[:16],
                        exists=True,
                        encoding=enc,
                        mode=st_mode,
                    )
                )
            except Exception as e:
                logger.warning(f"Failed to snapshot {file_path}: {e}")

        if self._persist_snapshot_disk(snapshot_id, snapshots) is not True:
            raise OSError("could not persist snapshot journal")
        self.snapshots[snapshot_id] = snapshots
        self.current_snapshot = snapshot_id
        return snapshot_id


    def _load_snapshot_data(self, snapshot_id: str) -> tuple[Optional[List[FileSnapshot]], Dict[str, Any]]:
        """Load snapshot file entries and metadata from memory or disk."""
        try:
            sid = _validate_snapshot_id(snapshot_id)
        except ValueError:
            return None, {}
        if self.private:
            return self.snapshots.get(sid), dict(self._private_metadata.get(sid, {}))
        if sid in self.snapshots:
            meta: Dict[str, Any] = {}
            snapshot_file = self.snapshot_dir / f"{sid}.json"
            if snapshot_file.exists():
                try:
                    data = json.loads(snapshot_file.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and isinstance(data.get("metadata"), dict):
                        meta = dict(data["metadata"])
                except Exception as e:
                    logger.warning("snapshot journal %s.json metadata unreadable: %s", sid, e)
                    meta = {}
            return self.snapshots[sid], meta
        snapshot_file = self.snapshot_dir / f"{sid}.json"
        if not snapshot_file.exists():
            return None, {}
        try:
            data = json.loads(snapshot_file.read_text(encoding="utf-8"))
            snaps = [_snapshot_from_dict(f) for f in data.get("files", [])]
            meta = dict(data.get("metadata") or {}) if isinstance(data.get("metadata"), dict) else {}
            self.snapshots[sid] = snaps
            return snaps, meta
        except Exception as e:
            # FU23-H6: a corrupt journal must not be reported as "never captured".
            logger.error("snapshot journal %s.json is corrupt: %s", sid, e)
            return None, {JOURNAL_CORRUPT_KEY: True}

    def get_snapshot_metadata(self, snapshot_id: str) -> Dict[str, Any]:
        """Return stored metadata for a snapshot (empty dict when absent)."""
        snaps, meta = self._load_snapshot_data(snapshot_id)
        if snaps is None:
            return {}
        return meta

    def _current_file_fingerprint(self, file_path: Path) -> Optional[str]:
        """Return a stable content fingerprint for conflict detection."""
        if not file_path.exists():
            return "__MISSING__"
        if file_path.is_dir():
            return "__DIRECTORY__"
        try:
            raw = file_path.read_bytes()
        except Exception:
            return None
        return hashlib.sha256(raw).hexdigest()[:16]

    def record_post_mutation_state(
        self,
        snapshot_id: str,
        *,
        paths: Optional[List[str]] = None,
        revision: Optional[int] = None,
    ) -> bool:
        """Record post-mutation file fingerprints/revision for a snapshot (DP-7a)."""
        try:
            sid = _validate_snapshot_id(snapshot_id)
        except ValueError:
            return False
        snaps, meta = self._load_snapshot_data(sid)
        if snaps is None:
            return False
        tracked = paths or [s.path for s in snaps if not s.remove_empty_directory]
        post: Dict[str, Any] = dict(meta.get("post_mutation_hashes") or {})
        for raw in tracked:
            try:
                resolved = safe_resolve(raw, self.workdir)
            except Exception:
                continue
            if not _is_safe_snapshot_target(resolved, self.workdir) and resolved.exists():
                continue
            try:
                rel = self._normalize_rel_path(resolved)
            except Exception:
                rel = str(raw)
            post[rel] = self._current_file_fingerprint(resolved)
        meta = dict(meta)
        meta["post_mutation_hashes"] = post
        if revision is not None:
            try:
                meta["expected_post_edit_revision"] = max(0, int(revision))
            except Exception:
                pass
        meta.setdefault("recorded_post_mutation_at", datetime.now().isoformat())
        return self._persist_snapshot_disk(sid, snaps, metadata=meta)

    def preview_rollback(
        self,
        snapshot_id: Optional[str] = None,
        paths: Optional[List[str]] = None,
        *,
        current_revision: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Preview a rollback without mutating the workspace (DP-7a)."""
        snapshot_id = snapshot_id or self.current_snapshot
        try:
            snapshot_id = _validate_snapshot_id(snapshot_id)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        snaps, meta = self._load_snapshot_data(snapshot_id)
        if snaps is None:
            if meta.get(JOURNAL_CORRUPT_KEY):
                return {
                    "ok": False,
                    "error": (
                        f"Snapshot {snapshot_id} journal is corrupt; "
                        "preimages cannot be trusted for restore"
                    ),
                }
            return {"ok": False, "error": f"Snapshot {snapshot_id} not found"}

        selected = snaps
        if paths is not None:
            norm_targets = set()
            for p in paths:
                try:
                    norm_targets.add(self._normalize_rel_path(safe_resolve(p, self.workdir)))
                except Exception:
                    norm_targets.add(str(p))
            selected = [s for s in snaps if s.path in norm_targets]

        post_hashes_raw = meta.get("post_mutation_hashes")
        post_hashes: Dict[str, Any] = post_hashes_raw if isinstance(post_hashes_raw, dict) else {}
        conflicts: List[Dict[str, Any]] = []
        restorable: List[str] = []
        for snap in selected:
            if snap.remove_empty_directory:
                restorable.append(snap.path)
                continue
            try:
                file_path = safe_resolve(snap.path, self.workdir)
            except Exception:
                conflicts.append({"path": snap.path, "reason": "path_escapes_workspace"})
                continue
            current_fp = self._current_file_fingerprint(file_path)
            expected_post = post_hashes.get(snap.path)
            # Conflict when the file changed after the captured mutation (current != post-mutation state).
            # Legacy snapshots without post-mutation fingerprints are restorable but marked as legacy.
            if expected_post is not None and current_fp != expected_post:
                conflicts.append({
                    "path": snap.path,
                    "reason": "target_changed_since_snapshot",
                    "expected_post_mutation_fingerprint": expected_post,
                    "current_fingerprint": current_fp,
                })
                continue
            restorable.append(snap.path)

        expected_rev = meta.get("expected_post_edit_revision")
        revision_conflict = False
        if current_revision is not None and expected_rev is not None:
            try:
                revision_conflict = int(current_revision) != int(expected_rev)
            except Exception:
                revision_conflict = False

        return {
            "ok": True,
            "snapshot_id": snapshot_id,
            "can_restore": len(conflicts) == 0,
            "restorable_paths": restorable,
            "conflicts": conflicts,
            "revision_conflict": revision_conflict,
            "expected_post_edit_revision": expected_rev,
            "current_revision": current_revision,
            "metadata": {k: v for k, v in meta.items() if k != "post_mutation_hashes"},
            "file_count": len(selected),
        }
    def rollback(
        self,
        snapshot_id: Optional[str] = None,
        paths: Optional[List[str]] = None,
        *,
        force: bool = False,
        current_revision: Optional[int] = None,
        reason: str = "",
    ) -> Dict[str, Any]:
        """
        Rollback to a previous snapshot, optionally restricted to specific file paths (SPEC-P4.1).

        Args:
            snapshot_id: ID of snapshot to restore (uses current if not provided)
            paths: Optional list of specific paths to roll back; if None, all files in snapshot are restored.
            force: Skip DP-7a conflict preflight (only for explicit operator override).
            current_revision: Current workspace revision for conflict validation.
            reason: Free-form why; recorded in the run journal (FA26-21).

        Returns:
            Status of rollback operation
        """
        snapshot_id = snapshot_id or self.current_snapshot
        try:
            snapshot_id = _validate_snapshot_id(snapshot_id)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        all_snapshots, meta = self._load_snapshot_data(snapshot_id)
        if all_snapshots is None:
            if meta.get(JOURNAL_CORRUPT_KEY):
                return {
                    "ok": False,
                    "error": (
                        f"Snapshot {snapshot_id} journal is corrupt; "
                        "preimages cannot be trusted for restore"
                    ),
                }
            return {"ok": False, "error": f"Snapshot {snapshot_id} not found"}
        if paths is not None:
            norm_targets = set()
            for p in paths:
                try:
                    norm_targets.add(self._normalize_rel_path(safe_resolve(p, self.workdir)))
                except Exception:
                    norm_targets.add(str(p))

            def _path_matches_targets(snap_path: str, targets: set[str]) -> bool:
                return snap_path in targets

            snapshots = [
                s for s in all_snapshots if _path_matches_targets(s.path, norm_targets)
            ]
        else:
            snapshots = all_snapshots

        # DP-7a: refuse to restore targets that changed since the snapshot was taken.
        # File-content conflicts are the hard safety boundary; revision mismatch is reported.
        if not force:
            preview = self.preview_rollback(snapshot_id, paths=paths, current_revision=current_revision)
            if preview.get("ok") and preview.get("conflicts"):
                return {
                    "ok": False,
                    "error": "Rollback refused: target(s) changed since snapshot was captured.",
                    "error_code": "rollback_conflict",
                    "snapshot_id": snapshot_id,
                    "conflicts": preview.get("conflicts", []),
                    "restorable_paths": preview.get("restorable_paths", []),
                    "expected_post_edit_revision": preview.get("expected_post_edit_revision"),
                    "current_revision": current_revision,
                    "revision_conflict": preview.get("revision_conflict", False),
                }

        # Remove newly created directories only after restoring/removing files,
        # and clean up nested directories before their parents.
        snapshots = [s for s in snapshots if not s.remove_empty_directory] + sorted(
            (s for s in snapshots if s.remove_empty_directory),
            key=lambda s: len(Path(s.path).parts),
            reverse=True,
        )
        snapshots = created_folders_last(snapshots, self.workdir)
        restored_files = []
        failed_files: list = []
        for snap in snapshots:
            try:
                file_path = safe_resolve(snap.path, self.workdir)
            except (PermissionError, ValueError):
                logger.warning(
                    f"rollback: path '{snap.path}' escapes workspace — skipping"
                )
                failed_files.append({"path": snap.path, "error": "path escapes workspace"})
                continue
            try:
                if snap.remove_empty_directory:
                    expected = (self.workdir.resolve() / snap.path).resolve()
                    if file_path.resolve() != expected:
                        raise OSError("directory rollback target changed")
                    if file_path.is_symlink() or not file_path.is_dir():
                        if not file_path.exists() and not file_path.is_symlink():
                            restored_files.append(snap.path)
                            continue
                        raise OSError("directory rollback target changed")
                    try:
                        file_path.rmdir()  # Never recursively remove unjournaled contents.
                    except FileNotFoundError:
                        pass
                    restored_files.append(snap.path)
                    continue
                # Case 1: Path did not exist at snapshot time -> delete newly created file/dir
                if not snap.exists or snap.content is None:
                    if file_path.is_dir():
                        try:
                            remove_created_folder(file_path, self.workdir)
                            restored_files.append(snap.path)
                            logger.info(f"rollback: removed newly created directory {snap.path}")
                        except Exception as e:
                            logger.error(f"Failed to remove created directory {snap.path}: {e}")
                            failed_files.append({"path": snap.path, "error": str(e)})
                    elif file_path.exists() or file_path.is_symlink():
                        try:
                            file_path.unlink()
                            restored_files.append(snap.path)
                            logger.info(f"rollback: removed newly created file {snap.path}")
                        except Exception as e:
                            logger.error(f"Failed to remove created file {snap.path}: {e}")
                            failed_files.append({"path": snap.path, "error": str(e)})
                    else:
                        restored_files.append(snap.path)
                    continue

                # Case 2: Path was a directory that existed -> ensure directory exists
                # Only directory entries lack a checksum; a file may contain the marker.
                if snap.content == "__DIRECTORY__" and not snap.checksum:
                    file_path.mkdir(parents=True, exist_ok=True)
                    restored_files.append(snap.path)
                    continue

                # Case 3: Regular file with content -> restore content atomically
                if file_path.exists() and not getattr(self, "private", False):
                    backup_root = self.snapshot_dir / "backups" / str(snapshot_id)
                    backup_path = backup_root / Path(snap.path).as_posix().lstrip("/")
                    try:
                        backup_path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(file_path, backup_path)
                    except Exception as _backup_exc:
                        logger.warning(
                            f"rollback: could not create backup for {snap.path}: {_backup_exc}"
                        )

                # Restore content via mkstemp -> replace to avoid partial writes
                file_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    import tempfile

                    fd = None
                    tmpf = None
                    try:
                        fd, tmpf = tempfile.mkstemp(
                            dir=str(file_path.parent), suffix=".tmp"
                        )
                        is_binary = getattr(snap, "encoding", "utf-8") == "base64"
                        if is_binary:
                            raw_payload = base64.b64decode(snap.content.encode("ascii"))
                            with os.fdopen(fd, "wb") as f:
                                fd = None
                                f.write(raw_payload)
                                try:
                                    f.flush()
                                    os.fsync(f.fileno())
                                except Exception:
                                    pass
                        else:
                            # newline="" writes the stored text verbatim: the
                            # snapshot captured the file's exact bytes, so the
                            # restore must not re-apply platform newline
                            # translation (on Windows newline=None would turn
                            # a stored "\r\n" into "\r\r\n").
                            with os.fdopen(fd, "w", encoding="utf-8", newline="") as tf:
                                fd = None
                                tf.write(snap.content)
                                try:
                                    tf.flush()
                                    os.fsync(tf.fileno())
                                except Exception:
                                    pass
                        if file_path.is_dir():
                            raise IsADirectoryError(
                                f"Cannot restore regular file over directory: {snap.path}"
                            )
                        os.replace(tmpf, str(file_path))
                        tmpf = None
                        if getattr(snap, "mode", None) is not None:
                            try:
                                os.chmod(file_path, int(snap.mode))  # type: ignore[arg-type]
                            except OSError:
                                pass
                        restored_files.append(snap.path)
                    except Exception:
                        try:
                            if fd is not None:
                                os.close(fd)
                        except Exception:
                            pass
                        if tmpf and os.path.exists(tmpf):
                            try:
                                os.unlink(tmpf)
                            except OSError:
                                pass
                        raise
                except Exception as e:
                    logger.error(f"Failed to restore {snap.path}: {e}")
                    # D-4: collect failure and continue — don't leave remaining files
                    # unrestored just because one file failed.
                    failed_files.append({"path": snap.path, "error": str(e)})
                    continue

            except Exception as e:
                logger.error(f"Failed to restore {snap.path}: {e}")
                failed_files.append({"path": snap.path, "error": str(e)})
                continue

        # If selective rollback was performed, update the snapshot to retain only un-rolled-back files
        if paths is not None and snapshot_id in self.snapshots:
            remaining = [s for s in all_snapshots if s.path not in restored_files]
            if remaining:
                previous = self.snapshots[snapshot_id]
                self.snapshots[snapshot_id] = remaining
                if self._persist_snapshot_disk(snapshot_id, remaining, metadata=meta) is not True:
                    # DE26-2: honor the persistence receipt.  The prune is an
                    # optimization: on failure revert memory to the full journal
                    # so memory and disk agree (a stale journal after restart is
                    # guarded by the DP-7a conflict check), and warn loudly --
                    # every other FU23-H6 path fails closed on a False receipt.
                    self.snapshots[snapshot_id] = previous
                    logger.warning(
                        "rollback: selective-rollback journal prune failed to "
                        "persist for snapshot %s; in-memory journal reverted "
                        "to the full set (DE26-2)",
                        snapshot_id,
                    )
            else:
                # The enclosing guard guarantees the key exists.
                previous = self.snapshots.pop(snapshot_id)
                self._private_metadata.pop(snapshot_id, None)
                snapshot_file = self.snapshot_dir / f"{snapshot_id}.json"
                if not self.private and snapshot_file.exists():
                    try:
                        snapshot_file.unlink()
                    except Exception:
                        # DE26-2: same divergence class as a failed prune --
                        # disk kept the journal while memory dropped it.
                        # Restore the popped entry so memory and disk agree.
                        self.snapshots[snapshot_id] = previous
                        logger.warning(
                            "rollback: could not delete journal %s after a "
                            "full selective rollback; in-memory journal "
                            "restored (DE26-2)",
                            snapshot_id,
                        )

        logger.info(
            f"Rolled back {len(restored_files)} files from snapshot {snapshot_id}"
            + (f" ({len(failed_files)} failed)" if failed_files else "")
        )

        from src.core.orchestration.run_journal import record_rollback  # FA26-21

        record_rollback(self.workdir, files=restored_files, snapshot_id=snapshot_id, ok=not failed_files, reason=reason or "rollback")

        return {
            "ok": len(failed_files) == 0,
            "snapshot_id": snapshot_id,
            "restored_files": restored_files,
            "restored_count": len(restored_files),
            "failed_files": failed_files,
            "metadata": {k: v for k, v in (meta or {}).items() if k != "post_mutation_hashes"},
        }

    def capture_preimages(
        self, file_paths: List[str], snapshot_id: Optional[str] = None,
        *, create_directories: bool = False,
        expected_revision: Optional[int] = None,
        step_id: Optional[str] = None,
    ) -> str:
        """Require complete preimages of named targets before dispatching a write.

        Build and persist a replacement journal before publishing it in memory.
        Earlier entries, including nonexistent targets, retain their first preimage.
        DP-7a: associates the snapshot with the expected post-edit revision so
        restore can be refused when the target workspace has diverged.
        """
        sid = _validate_snapshot_id(snapshot_id or datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
        prior = self.snapshots.get(sid)
        if prior is None and not self.private:
            saved = self.snapshot_dir / f"{sid}.json"
            if saved.exists():
                data = json.loads(saved.read_text(encoding="utf-8"))
                if data.get("snapshot_id") != sid or not isinstance(data.get("files"), list):
                    raise OSError("invalid snapshot journal")
                prior = [_snapshot_from_dict(entry) for entry in data["files"]]
        entries = {entry.path: entry for entry in prior or ()}
        prior_count = len(entries)
        new_folders: List[str] = []
        for file_path in file_paths:
            raw_path = self.workdir / file_path
            path = safe_resolve(file_path, self.workdir)
            if not _is_safe_snapshot_target(raw_path, self.workdir) or path == self.workdir.resolve():
                raise OSError("cannot capture preimage for unsafe target")
            key = self._normalize_rel_path(path)
            if key in entries:
                continue
            now = datetime.now().isoformat()
            try:
                file_stat = path.stat()
            except FileNotFoundError as stat_exc:
                if not create_directories:
                    new_folders += self._missing_folders(path)
                    entries[key] = FileSnapshot(path=key, timestamp=now, exists=False)
                    continue
                # mkdir(parents=True) can create more than the declared leaf.
                for candidate in (path, *path.parents):
                    try:
                        candidate.lstat()
                    except FileNotFoundError as lstat_exc:
                        if not _is_safe_snapshot_target(candidate, self.workdir):
                            raise OSError("cannot capture preimage for unsafe directory") from lstat_exc
                        directory_key = self._normalize_rel_path(candidate)
                        entries.setdefault(directory_key, FileSnapshot(
                            path=directory_key, timestamp=now, exists=False,
                            remove_empty_directory=True,
                        ))
                        continue
                    if candidate == path or not candidate.is_dir() or candidate.is_symlink():
                        raise OSError("directory creation target changed during capture") from stat_exc
                    break
                continue
            if path.is_dir():
                entries[key] = FileSnapshot(path=key, timestamp=now, content="__DIRECTORY__")
                for entry in self._snapshot_directory_children(path, require_complete=True):
                    child = self._normalize_rel_path(safe_resolve(entry.path, self.workdir))
                    entry.path = child
                    entries.setdefault(child, entry)
            elif path.is_file():
                content, encoding, raw = _read_snapshot_payload(path)
                entries[key] = FileSnapshot(
                    path=key, timestamp=now, content=content, encoding=encoding,
                    checksum=hashlib.sha256(raw).hexdigest()[:16], mode=file_stat.st_mode & 0o777,
                )
            else:
                raise OSError("cannot capture preimage for unsupported target")
        captured = list(entries.values())
        _, existing_meta = self._load_snapshot_data(sid)
        existing_meta = existing_meta if isinstance(existing_meta, dict) else {}
        existing_meta.pop(JOURNAL_CORRUPT_KEY, None)
        metadata: Dict[str, Any] = {
            "pre_mutation_revision": existing_meta.get("pre_mutation_revision")
            if existing_meta.get("pre_mutation_revision") is not None
            else (None if expected_revision is None else max(0, int(expected_revision))),
            "expected_post_edit_revision": existing_meta.get("expected_post_edit_revision")
            if existing_meta.get("expected_post_edit_revision") is not None
            else expected_revision,
            "step_id": existing_meta.get("step_id") or step_id,
            "captured_at": existing_meta.get("captured_at") or datetime.now().isoformat(),
            "non_revertible_effects": [
                "Only workspace file/directory preimages are restored.",
                "Shell/remote side effects, package installs, git pushes, and external API calls are not reverted.",
            ],
        }
        metadata[NEW_FOLDERS_KEY] = list(dict.fromkeys([*(existing_meta.get(NEW_FOLDERS_KEY) or []), *new_folders]))
        # Preserve any existing post-mutation hashes/state.
        for k in ("post_mutation_hashes", "recorded_post_mutation_at", "actual_post_edit_revision"):
            if k in existing_meta:
                metadata[k] = existing_meta[k]
        if len(entries) != prior_count or not (self.snapshot_dir / f"{sid}.json").exists():
            if self._persist_snapshot_disk(sid, captured, metadata=metadata) is not True:
                raise OSError("could not persist snapshot journal")
        else:
            # Still persist metadata association; FU23-H6: honor the receipt.
            if self._persist_snapshot_disk(
                sid, captured, metadata={**existing_meta, **metadata}
            ) is not True:
                raise OSError("could not persist snapshot metadata")
        self.snapshots[sid] = captured
        if snapshot_id is None:
            self.current_snapshot = sid
        return sid

    def _missing_folders(self, path: Path) -> List[str]:
        """Folders that are made along with a new file; only a note, the settlement does not use it."""
        missing = []
        for folder in path.parents:
            if folder.exists():
                break
            missing.append(self._normalize_rel_path(folder))
        return missing

    def _persist_snapshot_disk(self, snapshot_id: str, snapshots: List[FileSnapshot], *, metadata: Optional[Dict[str, Any]] = None) -> bool:
        """Helper to write snapshot data to disk atomically (preserving binary encoding)."""
        if getattr(self, "private", False):
            if metadata is not None:
                self._private_metadata[snapshot_id] = dict(metadata)
            return True
        snapshot_file = self.snapshot_dir / f"{snapshot_id}.json"
        # Preserve existing metadata and the top-level capture timestamp when
        # re-persisting within the same step: the journal timestamp identifies
        # the step's first capture and stays byte-stable across appends.
        existing_meta: Dict[str, Any] = {}
        existing_timestamp: Optional[str] = None
        if snapshot_file.exists():
            try:
                existing = json.loads(snapshot_file.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    if metadata is None and isinstance(existing.get("metadata"), dict):
                        existing_meta = dict(existing["metadata"])
                    if isinstance(existing.get("timestamp"), str):
                        existing_timestamp = existing["timestamp"]
            except Exception:
                existing_meta = {}
                existing_timestamp = None
        snapshot_data = {
            "snapshot_id": snapshot_id,
            "timestamp": existing_timestamp or datetime.now().isoformat(),
            "files": [_snapshot_to_dict(s) for s in snapshots],
            "metadata": metadata if metadata is not None else existing_meta,
        }
        try:
            from src.core.io_utils import atomic_write_json
            return atomic_write_json(snapshot_file, snapshot_data, logger=logger, mode=0o600)
        except Exception:
            return False


    def record_snapshot_post_state(
        self,
        snapshot_id: Optional[str] = None,
        *,
        tracked_paths: Optional[List[str]] = None,
        revision: Optional[int] = None,
    ) -> bool:
        """Convenience wrapper for DP-7a post-mutation recording."""
        sid = snapshot_id or self.current_snapshot
        if not sid:
            return False
        return self.record_post_mutation_state(str(sid), paths=tracked_paths, revision=revision)
    def append_to_snapshot(self, snapshot_id: str, file_path: str) -> bool:
        """
        Add a file to an existing snapshot (for multi-file atomic step transactions).

        If the file is already in the snapshot, it is skipped (already captured).

        Args:
            snapshot_id: The snapshot to extend.
            file_path: Relative path to the file to add.

        Returns:
            True if the file was added, False if skipped or snapshot not found.
        """
        try:
            snapshot_id = _validate_snapshot_id(snapshot_id)
        except ValueError:
            logger.warning("append_to_snapshot: invalid snapshot_id %r", snapshot_id)
            return False
        raw_candidate = (
            Path(file_path) if Path(file_path).is_absolute() else self.workdir / file_path
        )
        if raw_candidate.is_symlink():
            return False
        try:
            path = safe_resolve(file_path, self.workdir)
        except (PermissionError, ValueError):
            logger.warning(
                f"append_to_snapshot: path '{file_path}' escapes workspace — skipping"
            )
            return False
        if path.exists() and not _is_safe_snapshot_target(path, self.workdir):
            return False
        # Load snapshot from memory or disk; create empty if first append
        memory_existed = snapshot_id in self.snapshots
        if snapshot_id not in self.snapshots:
            snapshot_file = self.snapshot_dir / f"{snapshot_id}.json"
            if snapshot_file.exists():
                try:
                    data = json.loads(snapshot_file.read_text())
                    self.snapshots[snapshot_id] = [
                        _snapshot_from_dict(f) for f in data.get("files", [])
                    ]
                except Exception as e:
                    logger.warning(
                        f"append_to_snapshot: failed to load {snapshot_id}: {e}"
                    )
                    return False
            else:
                # First file being added to this transaction — create empty entry
                self.snapshots[snapshot_id] = []

        # FU23-H6: remember prior journal state so a persistence failure
        # cannot leave the in-memory journal ahead of disk.
        prior_entries = list(self.snapshots[snapshot_id])
        norm_path = self._normalize_rel_path(path)
        existing_paths: set[str] = set()
        for s in self.snapshots[snapshot_id]:
            try:
                existing_paths.add(self._normalize_rel_path(safe_resolve(s.path, self.workdir)))
            except Exception:
                existing_paths.add(s.path)
        if norm_path in existing_paths:
            return False  # already captured

        if not path.exists():
            self.snapshots[snapshot_id].append(
                FileSnapshot(
                    path=norm_path,
                    content=None,
                    timestamp=datetime.now().isoformat(),
                    checksum="",
                    exists=False,
                )
            )
        elif path.is_dir():
            self.snapshots[snapshot_id].append(
                FileSnapshot(
                    path=norm_path,
                    content="__DIRECTORY__",
                    timestamp=datetime.now().isoformat(),
                    checksum="",
                    exists=True,
                )
            )
            for child_snap in self._snapshot_directory_children(path):
                if child_snap.path not in existing_paths:
                    self.snapshots[snapshot_id].append(child_snap)
                    existing_paths.add(child_snap.path)
        else:
            try:
                st_mode = path.stat().st_mode & 0o777
                content, enc, raw_bytes = _read_snapshot_payload(path)
                self.snapshots[snapshot_id].append(
                    FileSnapshot(
                        path=norm_path,
                        content=content,
                        timestamp=datetime.now().isoformat(),
                        checksum=hashlib.sha256(raw_bytes).hexdigest()[:16],
                        exists=True,
                        encoding=enc,
                        mode=st_mode,
                    )
                )
            except Exception as e:
                logger.warning(f"append_to_snapshot: failed to read {file_path}: {e}")
                return False

        # REM-06: Skip disk persistence in --private mode (memory-only journal).
        if getattr(self, "private", False):
            return True

        # FU23-H6: single atomic tier via _persist_snapshot_disk (fsync+replace,
        # private mode, no in-place truncation fallback). On failure, roll the
        # in-memory mutation back so the journal cannot diverge from disk, and
        # report the failure honestly instead of returning success.
        if self._persist_snapshot_disk(
            snapshot_id, self.snapshots[snapshot_id]
        ) is not True:
            if memory_existed:
                self.snapshots[snapshot_id] = prior_entries
            else:
                self.snapshots.pop(snapshot_id, None)
            logger.warning(
                "append_to_snapshot: failed to persist snapshot %s — "
                "in-memory journal rolled back",
                snapshot_id,
            )
            return False

        logger.debug(f"append_to_snapshot: added {file_path} to {snapshot_id}")
        return True

    def list_snapshots(self) -> List[Dict[str, Any]]:
        """List all available snapshots."""
        snapshots = []

        for snapshot_file in sorted(self.snapshot_dir.glob("*.json"), reverse=True):
            try:
                data = json.loads(snapshot_file.read_text())
                snapshots.append(
                    {
                        "snapshot_id": data["snapshot_id"],
                        "timestamp": data["timestamp"],
                        "file_count": len(data.get("files", [])),
                    }
                )
            except Exception:
                continue

        return snapshots

    def delete_snapshot(self, snapshot_id: str) -> bool:
        """Delete a snapshot."""
        try:
            snapshot_id = _validate_snapshot_id(snapshot_id)
        except ValueError:
            return False
        if self.private:
            self._private_metadata.pop(snapshot_id, None)
            return self.snapshots.pop(snapshot_id, None) is not None
        snapshot_file = self.snapshot_dir / f"{snapshot_id}.json"

        if snapshot_file.exists():
            snapshot_file.unlink()
            if snapshot_id in self.snapshots:
                del self.snapshots[snapshot_id]
            return True

        return False

    def cleanup_old_snapshots(self, keep_last: int = 5) -> int:
        """Clean up old snapshots, keeping only the most recent ones."""
        if self.private:
            return 0
        snapshots = sorted(
            self.snapshot_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

        deleted = 0
        for snapshot_file in snapshots[keep_last:]:
            try:
                snapshot_file.unlink()
                self.snapshots.pop(snapshot_file.stem, None)
                if self.current_snapshot == snapshot_file.stem:
                    self.current_snapshot = None
                deleted += 1
            except Exception:
                pass

        return deleted

    def commit_step(self, step_id: str) -> None:
        """
        Commit a step's changes as permanent.

        Removes the snapshot since changes are now final.
        Called after verification passes.
        """
        snapshot_id = self._step_to_snapshot.pop(step_id, None)
        if snapshot_id is None and (
            step_id in self.snapshots or (self.snapshot_dir / f"{step_id}.json").exists()
        ):
            snapshot_id = step_id
        if snapshot_id:
            self.snapshots.pop(snapshot_id, None)
            self._private_metadata.pop(snapshot_id, None)
            snapshot_file = self.snapshot_dir / f"{snapshot_id}.json"
            if not self.private and snapshot_file.exists():
                snapshot_file.unlink()
            if self.current_snapshot == snapshot_id:
                self.current_snapshot = None

        logger.info(f"commit_step: {step_id} committed, snapshot removed")


def create_rollback_manager(workdir: str) -> RollbackManager:
    """Factory function to create a RollbackManager."""
    return RollbackManager(workdir)

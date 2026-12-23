"""Helpers for RollbackManager: snapshot validation, serialization, and safety checks."""

from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from src.core.security.redaction import is_secret_path
from src.tools._path_utils import safe_resolve
from src.tools._workspace_guard import check_file_safety

_SNAPSHOT_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")

# FU23-H6: marker key distinguishing a corrupt journal from a missing one
# when _load_snapshot_data cannot produce file entries.
JOURNAL_CORRUPT_KEY = "journal_corrupt"


@dataclass
class FileSnapshot:
    """Represents a snapshot of a file at a point in time."""

    path: str
    content: Optional[str] = None
    timestamp: str = ""
    checksum: str = ""
    exists: bool = True
    encoding: str = "utf-8"
    mode: Optional[int] = None
    remove_empty_directory: bool = False


def _validate_snapshot_id(snapshot_id: Optional[str]) -> str:
    """Validate snapshot_id against path traversal and invalid filename chars."""
    sid = str(snapshot_id or "").strip()
    if (
        not sid
        or ".." in sid
        or "/" in sid
        or "\\" in sid
        or not _SNAPSHOT_ID_RE.match(sid)
    ):
        raise ValueError(f"Invalid snapshot_id: {snapshot_id!r}")
    return sid


def _is_safe_snapshot_target(path: Path, workdir: Path) -> bool:
    """Return False for symlinks, workspace escapes, or secret/unsafe files."""
    if path.is_symlink():
        return False
    try:
        resolved = safe_resolve(str(path), workdir)
    except (PermissionError, ValueError):
        return False
    if is_secret_path(path) or is_secret_path(resolved):
        return False
    if check_file_safety(path, workdir=workdir, for_write=False) is not None:
        return False
    return True


def _chmod_private(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _read_snapshot_payload(path: Path) -> tuple[str, str, bytes]:
    """Read *path* preserving binary bytes as base64 or UTF-8 text."""
    raw = path.read_bytes()
    if b"\x00" in raw:
        return base64.b64encode(raw).decode("ascii"), "base64", raw
    try:
        return raw.decode("utf-8"), "utf-8", raw
    except UnicodeDecodeError:
        return base64.b64encode(raw).decode("ascii"), "base64", raw


def _snapshot_to_dict(s: FileSnapshot) -> Dict[str, Any]:
    d: Dict[str, Any] = {
        "path": s.path,
        "content": s.content,
        "timestamp": s.timestamp,
        "checksum": s.checksum,
        "exists": s.exists,
        "encoding": getattr(s, "encoding", "utf-8"),
    }
    if getattr(s, "mode", None) is not None:
        d["mode"] = s.mode
    if s.remove_empty_directory:
        d["remove_empty_directory"] = True
    return d


def _snapshot_from_dict(f: Dict[str, Any]) -> FileSnapshot:
    return FileSnapshot(
        path=f["path"],
        content=f.get("content"),
        timestamp=f.get("timestamp", ""),
        checksum=f.get("checksum", ""),
        exists=f.get("exists", True if f.get("content") is not None else False),
        encoding=f.get("encoding", "utf-8"),
        mode=f.get("mode"),
        remove_empty_directory=f.get("remove_empty_directory") is True,
    )

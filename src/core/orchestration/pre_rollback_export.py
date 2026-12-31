"""FA26-F7: keep the work a rollback undid -- the bench's second score.

When ``CODINGAGENT_PRE_ROLLBACK_EXPORT`` names a directory OUTSIDE the
workspace, every step transaction that is about to be rolled back has
its files copied there first: the attempted state, relative paths kept.
The bench grades a fresh workspace plus these copies as
``attempted_score``, while the headline score keeps grading what is on
disk at the end.

The card's traps, one per paragraph:

* Off by default: no env var, no export.  A target inside the workspace
  is skipped too -- the export must never pollute the graded tree.
* An export error never stops or changes the rollback: everything here
  is swallowed (logged at debug), and ``export_and_rollback`` performs
  the rollback unconditionally with unchanged arguments.
* Secret paths are skipped (``is_secret_path``).
* What is restored does not change: the export reads the current disk
  state and never writes to the workspace.  A file the transaction
  deleted is not exported -- the fresh attempted workspace keeps its
  original state.  That is a recorded limitation, not a silent guess.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.security.redaction import is_secret_path

logger = logging.getLogger(__name__)

#: The env var that turns the export on.  Set by the bench's CA cell env
#: (``scripts/bench_real_issues.py``); never set for ordinary runs.
ENV_VAR = "CODINGAGENT_PRE_ROLLBACK_EXPORT"


def export_target(working_dir: Any) -> Optional[Path]:
    """The export directory for *working_dir*, or None when off.

    None means "export nothing": no env var, an empty value, or a target
    that is not outside the workspace (the graded tree stays clean).
    """
    raw = (os.environ.get(ENV_VAR) or "").strip()
    if not raw or not working_dir:
        return None
    try:
        target = Path(raw).expanduser().resolve()
        ws = Path(str(working_dir)).resolve()
    except (OSError, ValueError):
        return None
    if target == ws or ws in target.parents:
        return None
    return target


def _transaction_paths(orch: Any, snapshot_id: str) -> List[str]:
    """The transaction's file paths (workspace-relative), memory-first.

    The same access pattern as ``list_step_transaction_files_impl``: the
    step transaction was captured in this process, so its snapshot is in
    the rollback manager's memory.
    """
    rb = getattr(orch, "rollback_manager", None)
    if rb is None:
        return []
    snapshots = getattr(rb, "snapshots", None)
    entries = snapshots.get(snapshot_id) if isinstance(snapshots, dict) else None
    if not entries:
        return []
    paths: List[str] = []
    for entry in entries:
        p = getattr(entry, "path", None)
        if isinstance(p, str) and p:
            paths.append(p)
    return paths


def export_transaction_files(orch: Any, snapshot_id: str) -> int:
    """Copy the transaction's attempted state to the export directory.

    Returns the number of files copied (0 when the export is off or
    nothing applies).  Never raises: an export problem is logged and
    ignored, so the rollback that follows is unaffected.
    """
    try:
        target = export_target(getattr(orch, "working_dir", None))
        if target is None:
            return 0
        ws = Path(str(orch.working_dir)).resolve()
        target.mkdir(parents=True, exist_ok=True)
        copied = 0
        for rel in _transaction_paths(orch, snapshot_id):
            if not rel or is_secret_path(rel):
                continue
            src = ws / rel
            if not src.is_file():
                continue  # deleted during the transaction: a limitation
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
        return copied
    except Exception as exc:  # noqa: BLE001 - the card: never stop a rollback
        logger.debug("pre_rollback_export: export skipped: %s", exc)
        return 0


def export_and_rollback(orch: Any, snapshot_id: str) -> Dict[str, Any]:
    """The FA26-F7 hook: keep the attempt, then roll back.

    Called by ``rollback_step_transaction_impl`` in place of a direct
    ``rollback_manager.rollback`` call; the rollback itself is unchanged
    (same arguments, same result).
    """
    export_transaction_files(orch, snapshot_id)
    return orch.rollback_manager.rollback(snapshot_id, reason="step_settlement")

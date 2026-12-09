"""Check deletion evidence before running verification on remaining edits."""

import logging
from pathlib import Path
from typing import Any, Mapping

from src.core.orchestration.graph.state import StateLike
from src.tools._path_utils import safe_resolve

logger = logging.getLogger(__name__)


def verify_deletion(
    state: StateLike, last_result: Any, modified: set[str], results: dict[str, Any]
) -> dict[str, Any] | None:
    """Return a terminal/recovery result, or record evidence and continue."""
    deletion = last_result.get("result") if isinstance(last_result, dict) else None
    if not isinstance(deletion, dict) or deletion.get("status") != "ok" or not deletion.get("deleted"):
        return None
    deleted_path = deletion.get("path")
    if not deleted_path:
        return None

    workdir = Path(state.get("working_dir", "."))
    run = dict(state.get("run") or {})
    try:
        path = safe_resolve(str(deleted_path), workdir)
    except Exception as exc:
        logger.warning("Verification FAILED: invalid deletion path %s (%s)", deleted_path, exc)
        run.update(status="failed", outcome="failed")
        return {
            "verification_result": {
                "deletion_verification": "FAILED",
                "error": f"Deletion path escapes workspace: {deleted_path}",
                "path": str(deleted_path),
            },
            "verification_passed": False,
            "run": run,
        }
    if path.exists():
        logger.warning("Verification FAILED: %s still exists after deletion", deleted_path)
        runtime = state.get("runtime")
        policy = runtime.get("policy") if isinstance(runtime, Mapping) else None
        limit = policy.get("recovery_limit") if isinstance(policy, Mapping) else None
        attempt = int(run.get("recoveries") or 0) + 1
        recover = attempt <= (int(limit) if limit is not None else 2) and state.get("use_replan") is not False
        run.update(
            recoveries=attempt,
            status="recovering" if recover else "failed",
            outcome="recover" if recover else "failed",
        )
        return {
            "verification_result": {
                "deletion_verification": "FAILED",
                "error": f"File still exists: {deleted_path}",
                "path": deleted_path,
            },
            "verification_passed": False,
            "run": run,
        }

    logger.info("Verification PASSED: %s successfully deleted", deleted_path)
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = path
    # V-H2: Deleting executable/source code must still run project tests/linters.
    _NON_CODE_DEL_EXTS = {
        ".md", ".markdown", ".txt", ".rst", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".csv", ".tsv",
    }
    if path.suffix.lower() not in _NON_CODE_DEL_EXTS or any(
        p != deleted_path and (workdir / p).resolve() != resolved for p in modified
    ):
        results["deletion_verification"] = {"status": "ok", "path": deleted_path}
        return None

    run.update(status="completed", outcome="complete")
    return {
        "verification_result": {"deletion_verification": "PASSED", "path": deleted_path},
        "verification_passed": True,
        "verification": {
            "required": True,
            "passed": True,
            "commands": ["deletion_verification"],
            "evidence": [{"check": "deletion_verification", "status": "ok", "details": f"Deleted {deleted_path}"}],
        },
        "run": run,
    }

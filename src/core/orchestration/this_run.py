"""What belongs to this run, and not to an earlier one of the same conversation.

The history, the changed files and the checks live as long as the conversation.  A user reads the end
of one message: an answer of an earlier one there is a wrong answer, and so is "Changed calc.py" under
a question.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from src.core.orchestration._rollback_helpers import JOURNAL_CORRUPT_KEY, _read_snapshot_payload

_ATTR = "_files_before_this_run"
_NO_ANSWER = "There is no answer: the model server failed ({why}). Check that it is running, then send your message again."


def _state_of(path: str) -> Optional[Tuple[int, int]]:
    try:
        found = Path(path).stat()
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size


def remember_files(orch: Any) -> None:
    """At the start of a run: the files that earlier ones changed, as they are now."""
    paths = getattr(orch, "_session_modified_files", None)
    known = {str(path): _state_of(str(path)) for path in paths} if isinstance(paths, (set, list, tuple)) else {}
    setattr(orch, _ATTR, known)
    orch._stopped_without_a_change = False


def left_everything_as_it_was(orch: Any, state: Mapping[str, Any], snapshot_id: str) -> bool:
    """A run that ended well and changed no file, such as a question answered with ``git status``.

    It has nothing to check and nothing to undo.  The open snapshot of its command alone made it "failed".
    Each file of the snapshot is compared; a snapshot that cannot be read counts as a change.
    """
    run = state.get("run")
    if not isinstance(run, Mapping) or run.get("status") != "completed" or state.get("verification_passed") is False:
        return False
    if state.get("modified_files") or state.get("errors") or not hasattr(orch, "commit_step_transaction"):
        return False
    manager = getattr(orch, "rollback_manager", None)
    root = getattr(manager, "workdir", None)
    if manager is None or root is None:
        return False
    try:
        files, about = manager._load_snapshot_data(snapshot_id)
        if about.get(JOURNAL_CORRUPT_KEY):
            return False
        for item in files or []:  # none: no tool that changes a file was called
            path = Path(root) / str(item.path)
            if not item.exists:
                if path.exists():
                    return False
            elif path.is_dir() or _read_snapshot_payload(path)[0] != (item.content or ""):
                return False
    except (OSError, TypeError, ValueError, AttributeError):
        return False
    return True


def say_when_nothing_changed(orch: Any, receipt: Dict[str, Any]) -> Dict[str, Any]:
    """A stopped run is undone in any case; "changes undone" is only true when there were some."""
    return {**receipt, "changed_nothing": getattr(orch, "_stopped_without_a_change", False) is True and not receipt.get("files")}


def without_earlier_work(orch: Any, final_state: Any, receipt: Dict[str, Any]) -> Dict[str, Any]:
    """The receipt without files that this run left alone; without checks when it did nothing at all."""
    receipt = say_when_nothing_changed(orch, receipt)
    known = getattr(orch, _ATTR, None)
    if not isinstance(known, dict) or not known:
        return receipt
    earlier = {path for path, state in known.items() if _state_of(path) == state}
    files = [name for name in receipt.get("files") or [] if name not in earlier]
    changed = {**receipt, "files": files}
    run = final_state.get("run") if isinstance(final_state, Mapping) else None
    calls = run.get("tool_calls") if isinstance(run, Mapping) else None
    if not files and calls == 0:
        changed.update(checks_passed=[], tests_not_run=[], evidence=[])
    return changed


def answer_of_a_failed_call(final_state: Any) -> str:
    """The words for the user when the model gave no answer to this message; "" when it did."""
    state = final_state if isinstance(final_state, Mapping) else {}
    if "llm_call_failed" not in (state.get("errors") or [])[-1:]:
        return ""
    for message in reversed(state.get("history") or []):
        if message.get("role") == "user":
            break
        if message.get("role") == "assistant" and str(message.get("content") or "").strip():
            return ""
    from src.core.security.redaction import redact_secrets

    result = state.get("last_result")
    why = str(result.get("error") or "") if isinstance(result, Mapping) else ""
    return _NO_ANSWER.format(why=redact_secrets(why)[:200].rstrip(". ") or "no reason given")


__all__ = ["answer_of_a_failed_call", "left_everything_as_it_was", "remember_files", "say_when_nothing_changed", "without_earlier_work"]

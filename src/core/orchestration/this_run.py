"""What belongs to this run, and not to an earlier one of the same conversation.

The history, the changed files and the checks live as long as the conversation.  A user reads the end
of one message: an answer of an earlier one there is a wrong answer, and so is "Changed calc.py" under
a question.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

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


def without_earlier_work(orch: Any, final_state: Any, receipt: Dict[str, Any]) -> Dict[str, Any]:
    """The receipt without files that this run left alone; without checks when it did nothing at all."""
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


__all__ = ["answer_of_a_failed_call", "remember_files", "without_earlier_work"]

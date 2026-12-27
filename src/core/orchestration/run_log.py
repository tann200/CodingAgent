"""What happened in a run, one JSON line per event, in ``.codingAgent/run_log.jsonl`` (FA26-53).

The permission audit names only the tools.  To see why a run went wrong one needs the
commands, the answers and what the harness asked for.  Secrets are removed, the content
of written files is left out, and the file stays on this computer.
``"run_log": false`` in the user config turns it off.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence, Set

from src.core.security.redaction import redact_secrets

logger = logging.getLogger(__name__)

_NAME = "run_log.jsonl"
_MAX_BYTES = 5_000_000
_MOST_ARGUMENT = 600
_MOST_RESULT = 500
_MOST_TEXT = 2_000
_CONTENT = frozenset({"content", "old_string", "new_string", "patch", "text"})
_ATTR = "_run_log_seen"
#: Messages at the end of the history that can be new since the last turn.
_RECENT = 16


def log_event(orchestrator: Any, event: str, **fields: Any) -> None:
    """Append one event; never raises."""
    from src.core import config_loader

    root = getattr(orchestrator, "working_dir", None)
    if not isinstance(root, (str, Path)) or config_loader.get("run_log", True) is False:
        return
    try:
        folder = Path(root) / ".codingAgent"
        folder.mkdir(exist_ok=True)
        path = folder / _NAME
        if path.exists() and path.stat().st_size > _MAX_BYTES:
            path.replace(path.with_suffix(".old.jsonl"))
        line = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "run": getattr(orchestrator, "_current_task_id", None),
            "event": event,
            **{key: redact_secrets(value) if isinstance(value, str) else value for key, value in fields.items()},
        }
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
    except Exception as exc:  # a log never stops a run
        logger.debug("run_log: %s", type(exc).__name__)


def _arguments(raw: Any) -> Dict[str, Any]:
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {"unreadable": True}
    if not isinstance(value, Mapping):
        return {}
    return {
        str(key): f"[{len(str(item))} characters]" if key in _CONTENT else redact_secrets(str(item))[:_MOST_ARGUMENT]
        for key, item in value.items()
    }


def log_turn(orchestrator: Any, history: Sequence[Mapping[str, Any]]) -> None:
    """Log the messages that are new: calls, results, answers and requests of the harness."""
    seen = getattr(orchestrator, _ATTR, None)
    if not isinstance(seen, set):
        seen = set()
        try:
            setattr(orchestrator, _ATTR, seen)
        except AttributeError:
            return
    known: Set[str] = seen
    for message in history[-_RECENT:]:
        role, text = str(message.get("role")), str(message.get("content") or "")
        calls = message.get("tool_calls") or []
        ids = [str(call.get("id")) for call in calls] or [str(message.get("tool_call_id") or "")]
        key = hashlib.sha256("\0".join((role, *ids, text)).encode("utf-8", "replace")).hexdigest()
        if key in known or role == "system":
            continue
        known.add(key)
        if role == "tool":
            log_event(orchestrator, "result", id=ids[0], chars=len(text), text=text[:_MOST_RESULT])
            continue
        if text.strip():
            log_event(orchestrator, "answer" if role == "assistant" else "message", text=text[:_MOST_TEXT])
        for call in calls:
            function = call.get("function") or {}
            log_event(orchestrator, "call", id=str(call.get("id")), tool=str(function.get("name")),
                      arguments=_arguments(function.get("arguments")))


__all__ = ["log_event", "log_turn"]

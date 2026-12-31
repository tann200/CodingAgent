"""Notice a run that gets nowhere, instead of counting its turns (FA26-52).

A turn makes progress when a tool call brings something new: a call with a result that
this run has not seen, or an error that it has not seen.  Reading the same file again,
repeating a check without an edit, undoing and redoing one edit, and failing in the same
way with other arguments bring nothing new.

Three identical calls in a row stop the run whatever their results (FA26-28): an append
succeeds every turn with a new result, so the nothing-new counters alone never see it;
the identical-call streak counts the call lists alone.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from src.core.orchestration.graph.completion_contract import _FILE_MUTATING_TOOL_NAMES
from src.core.orchestration.graph.nodes.frontier_repeat_guard import repeat_replan_trigger
from src.core.orchestration.run_log import log_turn

logger = logging.getLogger(__name__)

#: Turns in a row without anything new: first a hint, then a new attempt.
_HINT_AFTER = 6
_STOP_AFTER = 15
#: The same for the very same call again: there is nothing to wait for, and each turn of a local model is long.
_HINT_AFTER_SAME = 3
_STOP_AFTER_SAME = 6
#: FA26-28: three identical calls in a row stop the run whatever their
#: results.  The streak counts the call lists alone -- results included
#: would miss an append, which succeeds every turn with a new result.
_STOP_AFTER_IDENT = 3
#: Turns without a new edit after which the model is asked to take stock.
_TAKE_STOCK_EVERY = 60

#: Asking whether a long command is ready is waiting, not standing still.
_WAITING = "check_background_task"

_ATTR = "_run_progress"
NO_PROGRESS = "No progress"
#: Times and ids differ in every result and say nothing.
_NOISE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:ms|s|sec|secs|seconds)\b|0x[0-9a-f]+|\d{4}-\d\d-\d\dT[\d:.]+\S*"
    r"|\"(?:duration\w*|elapsed\w*|timestamp|call_id|tool_call_id)\"\s*:\s*[^,}\]]+",
    re.IGNORECASE,
)


class _Progress:
    def __init__(self, step: Any) -> None:
        self.step = step
        self.seen: Set[str] = set()
        self.idle = 0
        self.same = 0
        self.ident = 0
        self.last: List[tuple[str, str]] = []
        self.since_edit = 0
        self.stuck = False
        self.stuck_ident = False
        self.turns = 0


def _of_run(orchestrator: Any) -> _Progress:
    step = getattr(orchestrator, "_step_snapshot_id", None)
    progress = getattr(orchestrator, _ATTR, None)
    if not isinstance(progress, _Progress) or progress.step != step:
        progress = _Progress(step)
        setattr(orchestrator, _ATTR, progress)
    return progress


def _failed(result: str) -> bool:
    try:
        value = json.loads(result)
    except ValueError:
        return False
    return isinstance(value, Mapping) and value.get("ok") is False


def _last_turn(history: Sequence[Mapping[str, Any]]) -> List[tuple[str, str, str]]:
    """``(tool, arguments, result)`` of each call in the last turn."""
    results: Dict[str, str] = {}
    for message in reversed(history):
        if message.get("role") == "tool":
            results[str(message.get("tool_call_id"))] = str(message.get("content") or "")
        elif message.get("role") == "assistant":
            calls = []
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                if str(call.get("id")) in results:
                    calls.append((str(function.get("name")), str(function.get("arguments")), results[str(call.get("id"))]))
            return calls
    return []


def note_progress(orchestrator: Any, history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Judge the last turn; returns *history*, with a hint for the model when it is stuck."""
    if orchestrator is not None:
        log_turn(orchestrator, history)
    calls = _last_turn(history) if orchestrator is not None else []
    if not calls or all(tool == _WAITING for tool, _arguments, _result in calls):
        return history
    progress = _of_run(orchestrator)
    new = edited = False
    for tool, arguments, result in calls:
        failed = _failed(result)
        text = "\0".join((tool, "" if failed else arguments, _NOISE.sub("", result)))
        key = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
        if key not in progress.seen:
            progress.seen.add(key)
            new = True
            edited = edited or (tool in _FILE_MUTATING_TOOL_NAMES and not failed)
    progress.idle = 0 if new else progress.idle + 1
    progress.since_edit = 0 if edited else progress.since_edit + 1
    now = [(tool, arguments) for tool, arguments, _result in calls]
    progress.same = progress.same + 1 if not new and now == progress.last else 0
    # FA26-28: the streak counts the call lists alone, results included
    # would miss an append (a new result every turn).
    progress.ident = progress.ident + 1 if now == progress.last else 1
    progress.last = now
    if progress.ident >= _STOP_AFTER_IDENT:
        logger.info("progress: identical calls for %d turns", progress.ident)
        progress.stuck_ident, progress.turns = True, progress.ident
        progress.ident, progress.same, progress.idle = 0, 0, 0
        return history
    if progress.idle >= _STOP_AFTER or progress.same >= _STOP_AFTER_SAME:
        logger.info("progress: nothing new for %d turns", progress.idle)
        progress.stuck, progress.turns, progress.idle, progress.same = True, progress.idle, 0, 0
        return history
    if progress.idle == _HINT_AFTER or progress.same == _HINT_AFTER_SAME:
        hint = (
            f"The last {progress.idle} turns brought nothing new: the same calls gave the same results. "
            "Say in one sentence what blocks you. Then try a different way, or, if the task is done, "
            "give your final answer and name what is still open."
        )
    elif progress.since_edit and progress.since_edit % _TAKE_STOCK_EVERY == 0:
        hint = (
            f"You have not changed a file for {progress.since_edit} turns. Take stock in a few lines: what do you "
            "know, and what exactly is missing? Go on if the task needs more reading. Otherwise make the change "
            "or give your final answer."
        )
    else:
        return history
    return [*history, {"role": "user", "content": f"<system_reminder>\n{hint}\n</system_reminder>"}]


def repeat_or_stuck(orchestrator: Any, last_failed_sig: Optional[List[str]], last_tool_name: Optional[str]) -> Optional[str]:
    """The reason for a new attempt, or ``None``."""
    progress = getattr(orchestrator, _ATTR, None)
    if isinstance(progress, _Progress) and progress.stuck:
        progress.stuck = False
        return f"{NO_PROGRESS}: {progress.turns} turns in a row repeated calls whose results were already known"
    if isinstance(progress, _Progress) and progress.stuck_ident:
        progress.stuck_ident = False
        return (
            f"{NO_PROGRESS}: {progress.turns} turns in a row ran identical calls, "
            "whatever their results"
        )
    return repeat_replan_trigger(last_failed_sig, last_tool_name)


__all__ = ["NO_PROGRESS", "note_progress", "repeat_or_stuck"]

"""degenerate_governor.py — TG-15: small-model degenerate-behavior governors.

Two converters of wasted turns into one-shot course corrections.  The
pattern is verified at source in SmallCode ``src/governor/early_stop.js``
(see docs/analysis/2026-12-25-token-cost-cache-stability-and-harness-comparison.md):

- **Patch spiral**: repeated failed edit attempts on one file.  After
  ``consecutive_limit`` consecutive failures or ``attempts_limit`` total
  attempts on the same path, further patch attempts on that path are
  refused and the model is steered to read the file and rewrite it from
  scratch with ``write_file`` (the escape hatch clears the spiral).
  No-op patches (``old_string == new_string``) count as failures.
- **Greeting regression**: the model restarts the conversation mid-task
  ("Hello! How can I help you ...") after tool work already happened.
  The loop injects a continue-where-you-left-off notice instead of the
  generic incomplete-turn nudge.

State lives on the orchestrator (``_patch_spiral_tracker``), following the
``get_or_create_read_dedup_cache`` registry pattern in ``loop_guards.py``.
Existing repetition detection stays in ``loop_guards.detect_degenerate_repetition``;
this module adds the two governors that were missing.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional

from src.tools.constants import WRITE_TOOL_NAMES

#: Patch-style edit tools subject to spiral tracking.  ``write_file`` is
#: deliberately excluded: it is the rewrite-from-scratch escape hatch and
#: must never be blocked or counted as a spiral failure.
_PATCH_SPIRAL_TOOLS: frozenset[str] = frozenset(
    WRITE_TOOL_NAMES
    & {
        "edit_file",
        "edit_file_atomic",
        "edit_by_line_range",
        "edit_code_block",
        "multiedit",
        "apply_patch",
    }
)

#: 4+ consecutive failures, or 6+ attempts on one file of which more than half
#: failed, escalate to read -> rewrite-from-scratch.  Edits that work never do: a
#: long run edits its main file many times (FA26-54).
_SPIRAL_CONSECUTIVE_LIMIT = 4
_SPIRAL_ATTEMPTS_LIMIT = 6

#: Arg keys carrying the old/new text of a patch attempt (tool families
#: differ; all spellings seen in tool contracts are covered).
_OLD_ARG_KEYS = ("old_string", "oldText", "old", "old_content", "source")
_NEW_ARG_KEYS = ("new_string", "newText", "new", "new_content", "replacement")

#: Narrow, opener-anchored greeting/restart patterns.  Deliberately tight:
#: a false positive costs at most one capped nudge, but the governor must
#: not fire on legitimate work summaries that merely start with a word
#: like "Hello".
_GREETING_RE = re.compile(
    r"^\s*(?:hello|hi|hey)\b[!,.?\s]"
    r"|^\s*how can i help"
    r"|^\s*what can i (?:do|help)"
    r"|^\s*how can i assist"
    r"|^\s*i(?:'d| would) (?:be happy|love) to help"
    r"|^\s*thanks for (?:waiting|sharing)"
    r"|^\s*is there anything else",
    re.IGNORECASE,
)


def is_patch_tool(tool_name: str) -> bool:
    """Return True when *tool_name* is a patch-style edit tool (spiral-tracked)."""
    return str(tool_name or "") in _PATCH_SPIRAL_TOOLS


def build_patch_spiral_notice(path: str, *, attempts: int, consecutive: int) -> str:
    """Return the one-shot steering injection for a spiraling file."""
    return (
        "<system_reminder>\n"
        f"Patch-spiral guard: {consecutive} consecutive failed edit attempts "
        f"({attempts} total) on {path}. Further patch attempts on this file are "
        "forbidden for the rest of this run. Read the file and rewrite it from "
        "scratch with write_file (or restructure the change into a different "
        "file) instead of patching it again.\n"
        "</system_reminder>"
    )


def build_patch_forbidden_result(path: str) -> Dict[str, Any]:
    """Return the refused-result payload for a blocked patch attempt."""
    return {
        "ok": False,
        "error": (
            f"Patch-spiral guard: further edit attempts on {path} are forbidden "
            "after repeated failures. Read the file and rewrite it from scratch "
            "with write_file."
        ),
        "error_code": "patch_spiral_forbidden",
    }


def build_greeting_regression_notice() -> str:
    """Return the continue-where-you-left-off injection for greeting regression."""
    return (
        "<system_reminder>\n"
        "Your previous response restarted the conversation (greeting/off-task "
        "opening) even though tool work is already in progress. Do NOT greet or "
        "re-introduce yourself. Continue the task exactly where you left off: "
        "emit the next concrete tool call or a concise factual progress summary.\n"
        "</system_reminder>"
    )


def detect_greeting_regression(text: str, *, tool_calls_made: bool) -> bool:
    """Return True when *text* looks like a mid-task conversation restart.

    Requires prior tool work (``tool_calls_made``): a greeting on the very
    first turn is handled by the generic completion-contract nudge, not by
    this governor.
    """
    if not tool_calls_made or not text:
        return False
    return bool(_GREETING_RE.search(text))


class PatchSpiralTracker:
    """Per-file patch-failure tracker with spiral escalation.

    ``record`` counts attempts and consecutive failures per path and
    returns a steering notice (also queued for ``drain_notices``) the
    first time a threshold is crossed.  ``is_path_forbidden`` reports
    whether further patch attempts on the path must be refused.
    """

    def __init__(
        self,
        *,
        consecutive_limit: int = _SPIRAL_CONSECUTIVE_LIMIT,
        attempts_limit: int = _SPIRAL_ATTEMPTS_LIMIT,
    ) -> None:
        self._consecutive_limit = max(1, int(consecutive_limit))
        self._attempts_limit = max(1, int(attempts_limit))
        self._attempts: Dict[str, int] = {}
        self._consecutive: Dict[str, int] = {}
        self._failures: Dict[str, int] = {}
        self._notified: set[str] = set()
        self._pending: List[str] = []

    # -- query ---------------------------------------------------------

    def is_path_forbidden(self, path: str) -> bool:
        """Return True when the spiral threshold was crossed for *path*."""
        return str(path or "") in self._notified

    def drain_notices(self) -> List[str]:
        """Return and clear queued steering notices."""
        notices = list(self._pending)
        self._pending.clear()
        return notices

    # -- mutation ---------------------------------------------------------

    @staticmethod
    def _is_noop_patch(tool_name: str, args: Mapping[str, Any]) -> bool:
        old: Any = None
        new: Any = None
        for key in _OLD_ARG_KEYS:
            if key in args:
                old = args.get(key)
                break
        for key in _NEW_ARG_KEYS:
            if key in args:
                new = args.get(key)
                break
        return (
            isinstance(old, str)
            and isinstance(new, str)
            and bool(old)
            and old == new
        )

    @staticmethod
    def _is_failure(tool_name: str, args: Mapping[str, Any], result: Any) -> bool:
        if isinstance(result, dict):
            if result.get("ok") is False or result.get("status") == "error":
                return True
        else:
            # Non-dict results carry no failure signal; do not spiral on them.
            return False
        # A no-op patch (old == new) is a failed attempt even when the tool
        # reports success (SmallCode counts it as a failure).
        return is_patch_tool(tool_name) and PatchSpiralTracker._is_noop_patch(tool_name, args)

    def record(
        self,
        tool_name: str,
        path: str,
        args: Mapping[str, Any],
        result: Any,
    ) -> Optional[str]:
        """Record one patch attempt; return a notice when escalation triggers."""
        if not is_patch_tool(tool_name) or not path:
            return None
        path = str(path)
        attempts = self._attempts.get(path, 0) + 1
        self._attempts[path] = attempts
        if self._is_failure(tool_name, args, result):
            consecutive = self._consecutive.get(path, 0) + 1
            self._consecutive[path] = consecutive
            self._failures[path] = self._failures.get(path, 0) + 1
        else:
            consecutive = 0
            self._consecutive[path] = 0
        crossed = (
            consecutive >= self._consecutive_limit
            or (attempts >= self._attempts_limit and self._failures.get(path, 0) * 2 > attempts)
        )
        if crossed and path not in self._notified:
            self._notified.add(path)
            notice = build_patch_spiral_notice(
                path, attempts=attempts, consecutive=consecutive
            )
            self._pending.append(notice)
            return notice
        return None

    def reset_path(self, path: str) -> None:
        """Clear spiral state for *path* (successful rewrite escape hatch)."""
        path = str(path or "")
        if not path:
            return
        self._attempts.pop(path, None)
        self._consecutive.pop(path, None)
        self._failures.pop(path, None)
        self._notified.discard(path)


def get_or_create_patch_spiral_tracker(orch: Any) -> PatchSpiralTracker:
    """Return the tracker bound to *orch*, creating it on first use."""
    tracker = getattr(orch, "_patch_spiral_tracker", None)
    if not isinstance(tracker, PatchSpiralTracker):
        tracker = PatchSpiralTracker()
        if orch is not None:
            try:
                orch._patch_spiral_tracker = tracker
            except Exception:
                pass
    return tracker


def append_incomplete_turn_nudge(
    history: List[Dict[str, Any]],
    err_code: str,
    last_result: Any,
    *,
    response: Any = None,
    content_text: str = "",
    tool_calls_made: bool = False,
) -> List[Dict[str, Any]]:
    """Append the incomplete-turn nudge to *history* as a user message (TG-15).

    A mid-task conversation restart (greeting regression) gets the
    continue-where-you-left-off injection instead of the generic
    completion-contract nudge.  Returns a new list; *history* is never
    mutated in place.
    """
    if detect_greeting_regression(content_text, tool_calls_made=tool_calls_made):
        content = build_greeting_regression_notice()
    else:
        from src.core.orchestration.loop_guards import build_incomplete_turn_nudge

        error_msg = (
            str(last_result.get("error") or "") if isinstance(last_result, dict) else ""
        )
        content = build_incomplete_turn_nudge(
            err_code, error_msg, response=response, content_text=content_text
        )
    return list(history) + [{"role": "user", "content": content}]


def drain_patch_spiral_notices(
    orchestrator: Any,
    history: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Drain queued patch-spiral steering notices into *history* (TG-15).

    Notices enter as user messages after the tool results so the next turn
    sees the course correction.  Returns *history* unchanged when there is
    no orchestrator or no queued notice.
    """
    if orchestrator is None:
        return history
    try:
        notices = get_or_create_patch_spiral_tracker(orchestrator).drain_notices()
    except Exception:
        notices = []
    if not notices:
        return history
    return list(history) + [{"role": "user", "content": n} for n in notices]

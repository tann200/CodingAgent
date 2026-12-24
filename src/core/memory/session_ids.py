"""FU23-H3: single session-id resolver — one vocabulary, no shared fallbacks.

Historically three fallback vocabularies coexisted for one concept:
``"unknown"`` (durable/memory stores and the ``SessionStore`` facade),
``"default"`` (token budget, checkpoint thread key, agent session state)
and raw ``None`` pass-through.  Any session that did not carry an id
therefore silently shared durable state, token accounting and checkpoint
files with every other id-less session in the same database/process —
the cross-session contamination class filed as FU23-H3.

This module is the single resolver:

* a non-empty ``str`` candidate is returned unchanged;
* anything else (missing, empty, non-string) resolves to a per-process
  synthetic id (``session-<12 hex>``), stable for the process lifetime and
  logged at WARNING once per calling ``context`` so id-less paths stay
  observable instead of silently merging buckets.

Cross-process isolation: two id-less processes never share a bucket.
The resolver is a safety net, not the primary path — runners and the task
lifecycle own real session ids (``headless_runner`` mints an 8-char uuid
task id; ``Orchestrator.run_agent_once`` allocates one for embedded
callers; ``task_lifecycle`` sets it per task).
"""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Optional

logger = logging.getLogger(__name__)

FALLBACK_PREFIX = "session-"
_FALLBACK_HEX_LEN = 12

_lock = threading.Lock()
_fallback_id: Optional[str] = None
_warned_contexts: set = set()


def resolve_session_id(candidate: Optional[str], *, context: str) -> str:
    """Return *candidate* when it is a non-empty string, else the process fallback id.

    *context* names the calling path (e.g. ``"token-budget"``) so the
    one-shot WARNING identifies which id-less path fired.
    """
    if isinstance(candidate, str) and candidate.strip():
        return candidate
    global _fallback_id
    with _lock:
        if _fallback_id is None:
            _fallback_id = f"{FALLBACK_PREFIX}{uuid.uuid4().hex[:_FALLBACK_HEX_LEN]}"
        fallback = _fallback_id
        should_warn = context not in _warned_contexts
        if should_warn:
            _warned_contexts.add(context)
    if should_warn:
        logger.warning(
            "session id missing at %s; using per-process fallback id %s "
            "(FU23-H3: id-less paths no longer share the 'unknown'/'default' buckets)",
            context,
            fallback,
        )
    return fallback


def reset_fallback_for_tests() -> None:
    """Test seam: clear the per-process fallback id and the warning memo."""
    global _fallback_id
    with _lock:
        _fallback_id = None
        _warned_contexts.clear()


__all__ = ["resolve_session_id", "reset_fallback_for_tests", "FALLBACK_PREFIX"]

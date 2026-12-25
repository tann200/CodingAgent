"""Provider-reported token usage recording for graph turns."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def record_turn_token_usage(
    orchestrator: Any,
    response: Any,
    fallback_model: str | None,
) -> None:
    """Accumulate provider-reported token counts for the current session."""
    if not isinstance(response, dict):
        return
    try:
        raw_usage = response.get("usage")
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        prompt_tokens = int(
            response.get("prompt_tokens")
            or usage.get("prompt_tokens")
            or usage.get("input_tokens")
            or 0
        )
        completion_tokens = int(
            response.get("completion_tokens")
            or usage.get("completion_tokens")
            or usage.get("output_tokens")
            or 0
        )
        # Adapters also synthesize zero counters when a provider omits usage.
        # Only an explicit usage block can confirm a measured zero.
        raw = response.get("raw")
        reported = usage or (raw.get("usage") if isinstance(raw, dict) else None)
        measured_zero = isinstance(reported, dict) and (
            (reported.get("prompt_tokens") == 0 and reported.get("completion_tokens") == 0)
            or (reported.get("input_tokens") == 0 and reported.get("output_tokens") == 0)
        )
        if prompt_tokens <= 0 and completion_tokens <= 0 and not measured_zero:
            return

        tracker = getattr(orchestrator, "cost_tracker", None)
        record = getattr(tracker, "record_llm_usage", None)
        if not callable(record):
            return
        record(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=str(response.get("model") or fallback_model or "unknown"),
            task_id=str(getattr(orchestrator, "_current_task_id", "") or ""),
            cache_creation_tokens=int(
                usage.get("cache_creation_input_tokens")
                or response.get("cache_creation_input_tokens")
                or 0
            ),
            cache_read_tokens=int(
                usage.get("cache_read_input_tokens")
                or response.get("cache_read_input_tokens")
                or 0
            ),
            # TG-16: Anthropic-style usage reports input_tokens EXCLUDING
            # cache reads/writes; the adapter marks it so the tracker's hit
            # rate denominator stays dialect-honest.
            input_excludes_cache=bool(usage.get("prompt_tokens_exclude_cache")),
        )
    except Exception as exc:
        logger.debug("frontier_loop_node: token usage recording skipped: %s", exc)

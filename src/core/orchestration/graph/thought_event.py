"""Show what the model thinks between its tool calls (TUI-4).

The interface could show thoughts, but only a streaming adapter sent them, and streaming is
off by default.  This sends the thought of a finished turn, and what the model says next to
a tool call.  Showing it never changes or stops a run.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from src.core.messaging.event_types import AgentThought
from src.core.security.redaction import redact_secrets

logger = logging.getLogger(__name__)
_TAGGED = re.compile(r"<think>(.*?)(?:</think>|$)", re.DOTALL)
_MOST_CHARS = 20_000


def thought_of(response: Any, content: str, has_calls: bool) -> str:
    """The thought of one answer; the answer itself is no thought."""
    from src.core.orchestration.graph.nodes.frontier_dispatch import extract_response_thinking
    from src.core.orchestration.tool_parser import parse_tool_block

    parts = [extract_response_thinking(response)[1] or "", *_TAGGED.findall(content or "")]
    said = _TAGGED.sub("", content or "").strip()
    if has_calls and said and not parse_tool_block(said):
        parts.append(said)
    seen: list[str] = []
    for part in (str(part).strip() for part in parts):
        if part and part not in seen and (has_calls or part != said):
            seen.append(part)
    return "\n\n".join(seen)[:_MOST_CHARS]


def show_thought(orchestrator: Any, response: Any, content: str, has_calls: bool) -> None:
    """Publish the thought, unless a stream has shown it already."""
    try:
        bus = getattr(orchestrator, "event_bus", None)
        if bus is None or (isinstance(response, dict) and response.get("streamed")):
            return
        text = thought_of(response, content, has_calls)
        if text:
            bus.publish_typed(AgentThought(text=redact_secrets(text)))
    except Exception as exc:
        logger.debug("the thought was not shown: %s", exc)


__all__ = ["show_thought", "thought_of"]

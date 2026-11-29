"""Select advisory phase cards. This module has no routing or permission authority."""

import re
from typing import Any, Mapping

_REVIEW_REQUEST = re.compile(
    r"^(?:please\s+)?(?:review\b|audit\b|test\b|(?:write|add|update)\s+(?:regression\s+|unit\s+|integration\s+)?tests?\b)",
    re.I,
)


def ordinary_phase(role: str, request: str) -> str:
    if role in {"review", "reviewer", "tester", "scout"} or _REVIEW_REQUEST.match(request.lstrip()):
        return "review"
    return "implement"


def entry_phase(state: Mapping[str, Any], ordinary: str) -> str:
    run = state.get("run") or {}
    if run.get("status") == "recovering":
        return "repair"
    handoff = state.get("quality_handoff")
    if handoff in ("approval", "resume"):
        return handoff
    return "scope" if ordinary == "implement" and not run.get("turns") else ordinary

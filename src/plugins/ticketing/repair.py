"""Lenient JSON repair for degenerate small-model tool calls (AU-2).

Moved from ``src.tools._todo_tickets`` (which keeps a deprecating shim);
the plugin owns the ticket vocabulary.  Degenerate local-model tool-call
generation splits the payload across lines and injects raw CR/LF even
mid-key (``acceptance\\r_criteria``) and mid-token (``fib\\r.py``); strict
``json.loads`` rejects literal control characters inside strings.  This
module parses such tickets leniently (``strict=False``) and repairs
keys/values.  Self-contained at import time: stdlib only.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x20]+")
_MULTI_SPACE_RE = re.compile(r" {2,}")


def repair_corrupted_ticket(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Undo raw-control-char corruption in a leniently parsed ticket dict.

    Keys lose embedded control chars; string values have CR/LF removed and
    repeated spaces collapsed, rejoining the token-split lines.  Only the
    lenient-parse path calls this, so well-formed JSON (including escaped
    newlines) is never touched.
    """

    def repair(value: Any) -> Any:
        if isinstance(value, str):
            joined = value.replace("\r", "").replace("\n", "")
            return _MULTI_SPACE_RE.sub(" ", joined).strip()
        if isinstance(value, list):
            return [repair(v) for v in value]
        if isinstance(value, dict):
            return {_CONTROL_CHARS_RE.sub("", k): repair(v) for k, v in value.items()}
        return value

    return repair(parsed)


def parse_lenient_ticket_json(text: str) -> Optional[Dict[str, Any]]:
    """Parse ticket JSON that is only invalid because of raw control chars.

    Retry with ``strict=False`` (which tolerates them) and repair
    keys/values.  Returns a repaired dict, or None when the text is not
    recoverable (still invalid leniently, or not a JSON object).
    """
    try:
        parsed = json.loads(text, strict=False)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    return repair_corrupted_ticket(parsed)

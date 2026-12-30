"""What the model server said when it gave no answer (FE30-6).

A server that answered "500, out of memory" was reported as "Model returned empty response": the model was
asked again, and the user looked for the fault in the wrong place.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

#: Errors of our own client, as words.
_WORDS = {
    "request_exception": "the server cannot be reached",
    "no_endpoint_configured": "no server address is set",
    "no_model_configured": "no model is chosen",
}


def failed_call(response: Any, streamed: bool) -> Optional[str]:
    """The words for a call that failed; ``None`` for an answer, and for a fault that a second try may heal."""
    if not isinstance(response, Mapping) or response.get("ok") is not False:
        return None
    raw = response.get("raw")
    raw = raw if isinstance(raw, Mapping) else {}
    meta, error = raw.get("meta"), response.get("error")
    meta = meta if isinstance(meta, Mapping) else {}
    inner = error if isinstance(error, Mapping) else {}
    status = inner.get("status_code") or meta.get("status_code")
    said = str(response.get("user_message") or raw.get("user_message") or inner.get("message") or "").strip()
    if not said and isinstance(error, str) and error != "http_error":
        said = _WORDS.get(error, error)
    if said.startswith("circuit_breaker_open"):
        said = "it failed several times in a row and is left alone for a moment"
    if response.get("context_overflow") or raw.get("context_overflow") or meta.get("context_overflow"):
        return f"context length exceeded: {said}"  # known to the loop, which shortens the history
    if status:
        return f"HTTP {status}{f': {said}' if said else ''}"
    if streamed:
        return said or "the answer broke off"
    return said if error in _WORDS or str(error).startswith("circuit_breaker_open") else None


__all__ = ["failed_call"]

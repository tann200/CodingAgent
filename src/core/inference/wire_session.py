"""WS-1: wire-visible session attribution for provider requests.

OpenCode-analogous session-id discipline, delivered where local servers
actually record it.  Verified against the shipped OpenCode CLI bundle:
OpenCode mints ``ses_<token>`` identifiers, validates them with a
prefix/minimum-length/no-whitespace schema, and delivers them as
``X-Session-Id`` / ``x-session-affinity`` HTTP headers on provider
requests.

Header-only delivery is invisible to servers that retain request
*bodies* rather than headers (Basalt's monitor keeps the raw JSON
payload and no headers), so CodingAgent delivers the same sanitized
token two ways:

* ``X-Session-Id`` header on every request that carries a session
  token (unknown headers are ignored by strict providers; the
  OpenCode-proven channel), and
* a top-level ``session_id`` payload field, gated per provider entry
  (``wireSessionId``) and **fail-closed**: adapters strip the field
  unless the entry explicitly opts in.

Tokens are ``cas_``-prefixed and sanitized to ``[A-Za-z0-9_-]`` so
they are self-describing in shared provider logs and cannot carry
whitespace or control characters into log lines (log-injection
defense).  Sanitization never raises: an unusable candidate yields
``None`` (no wire attribution for that call).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

#: Header name carrying the wire session token (OpenCode analog).
WIRE_SESSION_HEADER = "X-Session-Id"

#: Top-level payload field carrying the wire session token (Basalt-verified).
WIRE_SESSION_FIELD = "session_id"

#: Self-describing token prefix (CodingAgent session), OpenCode ``ses_`` analog.
WIRE_SESSION_PREFIX = "cas_"

#: Hard cap on the full token length (prefix included).
MAX_TOKEN_LEN = 64

# Everything outside this set is stripped from candidate ids.
_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9_-]")

# OpenCode's schema rejects ids containing whitespace; so do we.
_WHITESPACE = re.compile(r"\s")


def wire_session_token(candidate: Optional[str]) -> Optional[str]:
    """Derive the wire token for *candidate*; ``None`` when unusable.

    Schema (OpenCode analog): a non-empty string with no whitespace.
    The value is stripped of every character outside ``[A-Za-z0-9_-]``,
    prefixed with :data:`WIRE_SESSION_PREFIX`, and capped at
    :data:`MAX_TOKEN_LEN` characters.  Non-string candidates (missing
    session ids) yield ``None`` so callers simply omit wire attribution.
    """
    if not isinstance(candidate, str):
        return None
    stripped = candidate.strip()
    if not stripped or _WHITESPACE.search(stripped):
        return None
    cleaned = _UNSAFE_CHARS.sub("", stripped)
    if not cleaned:
        return None
    return f"{WIRE_SESSION_PREFIX}{cleaned}"[:MAX_TOKEN_LEN]


def session_headers_from_kwargs(kwargs: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Build the ``X-Session-Id`` header dict when kwargs carry a token.

    The header channel is unconditional (OpenCode-proven: unknown headers
    are ignored by strict providers); the payload field is gated
    separately via :func:`session_field_allowed`.
    """
    tok = kwargs.get(WIRE_SESSION_FIELD)
    if isinstance(tok, str) and tok:
        return {WIRE_SESSION_HEADER: tok}
    return None


def session_field_allowed(adapter: Any) -> bool:
    """Fail-closed gate: the payload field ships only for opted-in adapters."""
    return bool(getattr(adapter, "wire_session_id", False))


__all__ = [
    "WIRE_SESSION_HEADER",
    "WIRE_SESSION_FIELD",
    "WIRE_SESSION_PREFIX",
    "MAX_TOKEN_LEN",
    "wire_session_token",
    "session_headers_from_kwargs",
    "session_field_allowed",
]

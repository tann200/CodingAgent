"""Pure helpers for server auth and env-driven SSE configuration."""

from __future__ import annotations

import base64
import hmac
import ipaddress
import os
import re
import sys
from urllib.parse import urlparse
from typing import Mapping, Optional, Sequence, Tuple



_LOOPBACK_HOSTNAMES = {"localhost", "ip6-localhost"}
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def validate_session_id(session_id: str, *, allow_all: bool = False) -> str:
    """Validate that *session_id* is safe (no traversal, whitespace, or control chars)."""
    if not isinstance(session_id, str):
        raise ValueError("session_id must be a string")
    if allow_all and session_id == "all":
        return "all"
    if not _SESSION_ID_RE.match(session_id) or session_id in (".", ".."):
        raise ValueError(
            "Invalid session_id: must match ^[A-Za-z0-9._-]{1,128}$ and not be '.' or '..'"
        )
    return session_id


def resolve_effective_bind_host(
    argv: Optional[Sequence[str]] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> str:
    """Resolve the effective server bind host across uvicorn CLI flags and env vars.

    Inspects ``--host`` in *argv* (when launched via ``uvicorn``), ``UVICORN_HOST``,
    ``CODINGAGENT_SERVER_HOST``, and ``CODING_AGENT_SERVER_HOST`` so launching
    ``uvicorn src.server.app:app --host 0.0.0.0`` cannot bypass exposure checks.
    """
    args = list(sys.argv if argv is None else argv)
    env = os.environ if environ is None else environ

    is_uvicorn_cli = bool(args) and (
        "uvicorn" in os.path.basename(str(args[0])).lower()
        or any("uvicorn" in str(a).lower() for a in args[:3])
    )
    if is_uvicorn_cli:
        for idx, tok in enumerate(args):
            tok_s = str(tok)
            if tok_s == "--host" and idx + 1 < len(args):
                cand = str(args[idx + 1]).strip()
                if cand:
                    return cand
            elif tok_s.startswith("--host="):
                cand = tok_s.split("=", 1)[1].strip()
                if cand:
                    return cand

    for key in ("UVICORN_HOST", "CODINGAGENT_SERVER_HOST", "CODING_AGENT_SERVER_HOST"):
        val = (env.get(key) or "").strip()
        if val:
            return val
    return "127.0.0.1"


def is_loopback_bind(host: str) -> bool:
    """Return whether *host* restricts the server to the local machine."""
    normalized = host.strip().lower().strip("[]")
    if normalized in _LOOPBACK_HOSTNAMES:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def validate_server_exposure(host: str, admin_token: Optional[str]) -> None:
    """Reject unauthenticated binds that expose agent tooling off-machine."""
    if not is_loopback_bind(host) and not admin_token:
        raise RuntimeError(
            "Refusing unauthenticated non-loopback bind. Set "
            "CODINGAGENT_ADMIN_TOKEN or bind the server to 127.0.0.1/::1."
        )


def read_sse_adapter_settings(environ: Optional[Mapping[str, str]] = None) -> Tuple[int, int, str]:
    """Read queue size, keepalive, and drop policy from the environment."""
    env = environ or os.environ
    # Support both CODINGAGENT_ (new) and CODING_AGENT_ (legacy) prefixes.
    # When a plain Mapping is passed we must check both keys manually.
    def _get(new_key: str, old_key: str, default: str) -> str:
        return env.get(new_key) or env.get(old_key) or default  # type: ignore[return-value]

    try:
        queue_max_size = int(_get("CODINGAGENT_SSE_QUEUE_MAX", "CODING_AGENT_SSE_QUEUE_MAX", "100"))
    except Exception:
        queue_max_size = 100
    try:
        keepalive_interval = int(_get("CODINGAGENT_SSE_KEEPALIVE", "CODING_AGENT_SSE_KEEPALIVE", "15"))
    except Exception:
        keepalive_interval = 15
    drop_policy = _get("CODINGAGENT_SSE_DROP_POLICY", "CODING_AGENT_SSE_DROP_POLICY", "drop_oldest").lower()
    return queue_max_size, keepalive_interval, drop_policy


def extract_admin_token_from_headers(headers: Mapping[str, str]) -> Optional[str]:
    """Extract admin token from bearer auth or X-CodingAgent-Token header."""
    auth = headers.get("Authorization") or headers.get("authorization") or ""
    token = None
    if auth and auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1]
    if token:
        return token
    return headers.get("X-CodingAgent-Token") or headers.get("x-codingagent-token")


def metrics_basic_auth_valid(
    headers: Mapping[str, str], expected_credentials: str
) -> bool:
    """Return True when the request contains valid Basic auth credentials."""
    header = headers.get("Authorization") or headers.get("authorization")
    if not header or not header.startswith("Basic "):
        return False
    b64 = header.split(" ", 1)[1]
    try:
        decoded = base64.b64decode(b64).decode("utf-8")
    except Exception:
        return False
    return hmac.compare_digest(decoded, expected_credentials)


def _normalize_origin_tuple(origin: str) -> Optional[Tuple[str, str, int]]:
    try:
        parsed = urlparse(origin.strip())
    except Exception:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    default_port = 443 if parsed.scheme == "https" else 80
    return (parsed.scheme.lower(), parsed.hostname.lower(), int(port or default_port))


def validate_websocket_origin(
    headers: Mapping[str, str],
    allowed_origins_env: Optional[str] = None,
) -> bool:
    """Validate WebSocket Origin header against strict allowlist or loopback."""
    origin = headers.get("origin") or headers.get("Origin")
    if not origin:
        # Non-browser CLI/SDK WebSocket clients omit Origin.
        return True
    origin_tuple = _normalize_origin_tuple(origin)
    if origin_tuple is None:
        return False

    raw_allowed = allowed_origins_env if allowed_origins_env is not None else (
        os.environ.get("CODINGAGENT_ALLOWED_ORIGINS")
        or os.environ.get("CODING_AGENT_ALLOWED_ORIGINS")
        or ""
    )
    allowed_entries = [o.strip() for o in raw_allowed.split(",") if o.strip()]
    if allowed_entries:
        allowed_tuples = {
            t for t in (_normalize_origin_tuple(o) for o in allowed_entries) if t is not None
        }
        return origin_tuple in allowed_tuples

    return is_loopback_bind(origin_tuple[1])

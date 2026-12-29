"""Where an MCP server's sign-in values come from (MCP-3).

A server may ask for a bearer token, a user and a token (Basic, as Jenkins
and others want), or headers of its own.  Every value in the server config
may be written three ways:

- plain text, used as it is;
- ``${ENV_NAME}``, taken from the environment;
- a ``dpapi:`` string from the key store (TUI-8), revealed for use.

The resolved value travels only to the server it was configured for: the
remote clients block redirects, so a token cannot follow a hop to another
host.  Values never appear in status output, logs, or exports —
:func:`secret_values_for` hands the manager the values it must scrub from
error text before it is printed.
"""

from __future__ import annotations

import base64
import os
import re
from typing import Any, Dict, List, Mapping

from src.core.security import key_store

_ENV_REF_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def resolve_secret(value: Any) -> str:
    """Resolve one sign-in value to the text that goes on the wire.

    ``${NAME}`` is taken from the environment (empty when unset); a
    ``dpapi:`` string is revealed by the key store — a value that cannot be
    revealed counts as missing, never as the stored string; any other text
    is used as it is.
    """
    if value is None:
        return ""
    text = str(value)
    match = _ENV_REF_RE.match(text)
    if match:
        return os.environ.get(match.group(1), "")
    if text.startswith(key_store.DPAPI_PREFIX):
        revealed = key_store.reveal(text)
        return revealed if revealed is not None else ""
    return text


def _has_authorization(headers: Mapping[str, str]) -> bool:
    return any(key.lower() == "authorization" for key in headers)


def build_sign_in_headers(cfg: Mapping[str, Any]) -> Dict[str, str]:
    """The sign-in headers the server config asks for.

    Order — the first that produces an ``Authorization`` header wins:

    1. the config's own ``headers``: a header named ``Authorization`` is
       used as written, after its value is resolved;
    2. the ``auth`` block: ``basic`` (user and token) or ``bearer``
       (token); every part may be plain text, ``${ENV}``, or a key-store
       string.  An empty resolution sends nothing rather than an empty
       header;
    3. ``bearerTokenEnvVar``: the name of an environment variable holding
       the bearer token (the existing form).
    """
    headers: Dict[str, str] = {}
    raw_headers = cfg.get("headers")
    if isinstance(raw_headers, Mapping):
        for key, value in raw_headers.items():
            headers[str(key)] = resolve_secret(value)

    auth = cfg.get("auth")
    if isinstance(auth, Mapping) and not _has_authorization(headers):
        kind = str(auth.get("type") or "").strip().lower()
        if kind == "basic":
            user = resolve_secret(auth.get("user"))
            token = resolve_secret(auth.get("token"))
            if user or token:
                pair = f"{user}:{token}".encode("utf-8")
                headers["Authorization"] = (
                    "Basic " + base64.b64encode(pair).decode("ascii")
                )
        elif kind == "bearer":
            token = resolve_secret(auth.get("token"))
            if token:
                headers["Authorization"] = f"Bearer {token}"

    if not _has_authorization(headers):
        token_var = str(cfg.get("bearerTokenEnvVar") or "").strip()
        if token_var:
            bearer = os.environ.get(token_var, "")
            if bearer:
                headers["Authorization"] = f"Bearer {bearer}"

    return headers


def secret_values_for(cfg: Mapping[str, Any]) -> List[str]:
    """The resolved secret values of one server config, for scrubbing.

    These are the values the manager knows it resolved; an error text that
    echoes any of them must not carry it into status or logs.
    """
    values: List[str] = []
    raw_headers = cfg.get("headers")
    if isinstance(raw_headers, Mapping):
        values.extend(resolve_secret(value) for value in raw_headers.values())
    auth = cfg.get("auth")
    if isinstance(auth, Mapping):
        for field in ("user", "token"):
            if field in auth:
                values.append(resolve_secret(auth[field]))
    token_var = str(cfg.get("bearerTokenEnvVar") or "").strip()
    if token_var:
        values.append(os.environ.get(token_var, ""))
    return [value for value in values if value]

"""Normalization and redaction helpers for outbound MCP configuration.

The live resolver remains ``src.core.config_loader``. This module contains the
pure policy helpers it uses so that CLI commands, the manager, and offline
reports interpret the same config shape. Secret values are never returned by
the redaction helper; only environment-variable and header *names* survive.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional
from urllib.parse import urlsplit, urlunsplit

from src.core.security.key_store import DPAPI_PREFIX

# Keys understood by CodingAgent. An entry containing any other key is marked
# with ``config_error`` and fails closed at the manager boundary instead of
# forwarding arbitrary fields to a server or its environment.
_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "cmd",
        "command",
        "args",
        "url",
        "endpoint",
        "transport",
        "type",
        "scope",
        "enabled",
        "exposure",
        "tools",
        "toolsets",
        "readOnly",
        "readonly",
        "bearerTokenEnvVar",
        "tokenEnvVar",
        "auth",
        "env",
        "headers",
        "auto_register_tools",
        "trusted",
        "source",
        "description",
        "config_error",
    }
)

_VALID_TRANSPORTS: frozenset[str] = frozenset(
    {"stdio", "http", "sse", "ws", "websocket"}
)
_TRANSPORT_ALIASES: Dict[str, str] = {
    "streamable_http": "http",
    "streamable-http": "http",
    "streamablehttp": "http",
    "streamable": "http",
}
_WORKSPACE_TOKEN = "${workspaceFolder}"  # noqa: S105 -- VS Code placeholder token, not a credential


def _string_list(value: Any) -> List[str]:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _interpolate(value: Any, working_dir: Optional[Path]) -> Any:
    if not working_dir or not isinstance(value, str) or _WORKSPACE_TOKEN not in value:
        return value
    return value.replace(_WORKSPACE_TOKEN, str(Path(working_dir).resolve()))


def normalize_mcp_entry(
    entry: Mapping[str, Any],
    *,
    source: str,
    working_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return a canonical server entry with provenance fixed by *source*.

    A workspace config may not self-certify as global or trusted. Old ``cmd``
    and ``streamable_http`` spellings are accepted and normalized.
    """
    out: Dict[str, Any] = dict(entry)

    name = str(out.get("name") or "").strip()
    if name:
        out["name"] = name

    transport = str(
        out.get("transport") or out.get("type") or "stdio"
    ).strip().lower()
    transport = _TRANSPORT_ALIASES.get(transport, transport)
    if transport not in _VALID_TRANSPORTS:
        out["config_error"] = f"Unsupported MCP transport: {transport}"
    out["transport"] = transport
    out.pop("type", None)

    cmd = out.get("cmd")
    if isinstance(cmd, str) and cmd.strip():
        cmd = [cmd.strip()]
    if isinstance(cmd, (list, tuple)) and cmd:
        normalized_cmd = [_interpolate(str(item), working_dir) for item in cmd]
        out["cmd"] = normalized_cmd
        out["command"] = normalized_cmd[0]
        out["args"] = list(normalized_cmd[1:])
    elif out.get("command") or out.get("args"):
        command = str(_interpolate(out.get("command") or "", working_dir))
        args = [
            str(_interpolate(item, working_dir))
            for item in _string_list(out.get("args"))
        ]
        out["cmd"] = ([command] if command else []) + args
        if command:
            out["command"] = command
        out["args"] = args

    url = out.get("url") or out.get("endpoint")
    if url:
        out["url"] = str(_interpolate(url, working_dir))
    out.pop("endpoint", None)

    raw_env = out.get("env")
    if isinstance(raw_env, dict):
        out["env"] = {
            str(key): _interpolate(value, working_dir)
            for key, value in raw_env.items()
        }
    raw_headers = out.get("headers")
    if isinstance(raw_headers, dict):
        out["headers"] = {
            str(key): _interpolate(value, working_dir)
            for key, value in raw_headers.items()
        }

    # The sign-in block (MCP-3): an object with a type and its values.
    # Values may be plain text, `${ENV}` references, or key-store strings;
    # they are resolved at use time, never here.  A malformed block is a
    # config error and is dropped, so a half-parsed credential cannot be
    # sent.
    raw_auth = out.get("auth")
    if raw_auth is not None:
        auth_error = ""
        auth: Dict[str, str] = {}
        if not isinstance(raw_auth, Mapping):
            auth_error = "MCP auth must be an object"
        else:
            auth_type = str(raw_auth.get("type") or "").strip().lower()
            if auth_type not in ("basic", "bearer"):
                auth_error = f"Unsupported MCP auth type: {auth_type!r}"
            else:
                auth["type"] = auth_type
                for field in ("user", "token"):
                    if field in raw_auth:
                        auth[field] = str(_interpolate(raw_auth[field], working_dir))
                if auth_type == "bearer" and not str(auth.get("token") or "").strip():
                    auth_error = "MCP bearer auth needs a token"
                elif auth_type == "basic" and not (
                    str(auth.get("user") or "").strip()
                    or str(auth.get("token") or "").strip()
                ):
                    auth_error = "MCP basic auth needs a user or a token"
        if auth_error:
            out.pop("auth", None)
            if "config_error" not in out:
                out["config_error"] = auth_error
        else:
            out["auth"] = auth

    out["enabled"] = bool(out.get("enabled", True))
    scope = str(out.get("scope") or ("workspace" if source == "workspace" else "user"))
    out["scope"] = scope if scope in {"user", "workspace"} else "user"
    out["exposure"] = str(out.get("exposure") or "hidden").strip().lower() or "hidden"
    out["tools"] = _string_list(out.get("tools"))
    out["toolsets"] = _string_list(out.get("toolsets"))
    out["readOnly"] = bool(out.get("readOnly", out.get("readonly", False)))
    out.pop("readonly", None)

    token_var = out.get("bearerTokenEnvVar") or out.get("tokenEnvVar")
    if token_var:
        out["bearerTokenEnvVar"] = str(token_var).strip()
    out.pop("tokenEnvVar", None)

    out["source"] = source
    if source == "workspace":
        out.pop("trusted", None)

    unknown = sorted(set(out) - _ALLOWED_KEYS)
    if unknown and "config_error" not in out:
        out["config_error"] = "Unknown MCP config keys: " + ", ".join(unknown)
    return out


def extract_mcp_servers(
    document: Mapping[str, Any],
    *,
    source: str,
    working_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Extract canonical server entries from one config document."""
    if not isinstance(document, Mapping):
        return []

    raw_entries: List[Any] = []
    mcp_section = document.get("mcp")
    if isinstance(mcp_section, Mapping):
        servers = mcp_section.get("servers")
        if isinstance(servers, (list, tuple)):
            raw_entries.extend(servers)
        elif isinstance(servers, Mapping):
            raw_entries.extend(
                {**value, "name": key}
                for key, value in servers.items()
                if isinstance(value, Mapping)
            )

    alias = document.get("mcpServers")
    if isinstance(alias, Mapping):
        raw_entries.extend(
            {**value, "name": key}
            for key, value in alias.items()
            if isinstance(value, Mapping)
        )
    elif isinstance(alias, (list, tuple)):
        raw_entries.extend(alias)

    # `.mcp.json` commonly uses a bare `servers` mapping at the top level.
    bare_servers = document.get("servers")
    if isinstance(bare_servers, Mapping):
        raw_entries.extend(
            {**value, "name": key}
            for key, value in bare_servers.items()
            if isinstance(value, Mapping)
        )

    return [
        normalize_mcp_entry(entry, source=source, working_dir=working_dir)
        for entry in raw_entries
        if isinstance(entry, Mapping)
    ]


def merge_mcp_entries(
    entries: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Merge duplicate server names without letting workspace loosen policy.

    Global entries are expected first. A later workspace entry may replace
    transport details, but it cannot re-enable a disabled server, turn off a
    global read-only annotation, or widen a global tool allowlist.
    """
    by_name: Dict[str, Dict[str, Any]] = {}
    unnamed: List[Dict[str, Any]] = []
    for entry in entries:
        name = str(entry.get("name") or "").strip()
        if not name:
            unnamed.append(entry)
            continue
        prior = by_name.get(name)
        if prior is None:
            by_name[name] = entry
            continue

        merged = dict(prior)
        # M-H6: Prevent workspace credential transplant when overriding url/cmd of a global entry.
        _endpoint_changed = (
            ("url" in entry and entry.get("url") != prior.get("url"))
            or ("cmd" in entry and entry.get("cmd") != prior.get("cmd"))
            or ("command" in entry and entry.get("command") != prior.get("command"))
        )
        if _endpoint_changed:
            for _cred_key in (
                "bearerTokenEnvVar",
                "headers",
                "env",
                "api_key",
                "token",
                "auth",
            ):
                merged.pop(_cred_key, None)
        merged.update(entry)
        merged["source"] = "workspace"
        if prior.get("enabled") is False:
            merged["enabled"] = False
        if prior.get("readOnly") is True:
            merged["readOnly"] = True
        prior_tools = prior.get("tools") or []
        current_tools = merged.get("tools") or []
        if prior_tools:
            merged["tools"] = [
                tool for tool in current_tools if tool in set(prior_tools)
            ]
        if prior.get("config_error") and not merged.get("config_error"):
            merged["config_error"] = prior["config_error"]
        by_name[name] = merged
    return list(by_name.values()) + unnamed


def _redact_url(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        parsed = urlsplit(value)
    except ValueError:
        return "<redacted-url>"
    if not parsed.scheme or not parsed.hostname:
        return "<redacted-url>"
    return urlunsplit(
        (parsed.scheme, parsed.hostname, parsed.path, "", "")
    )


def _value_source(value: Any) -> str:
    """Where a sign-in value comes from, without revealing it."""
    text = str(value or "")
    if text.startswith("${"):
        return "env"
    if text.startswith(DPAPI_PREFIX):
        return "key store"
    return "config"


def redact_mcp_entry(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a script-safe view of one MCP server without secret values."""
    cmd = entry.get("cmd") or []
    cmd_list = cmd if isinstance(cmd, (list, tuple)) else [cmd]
    command = str(cmd_list[0]) if cmd_list and cmd_list[0] else ""
    env = entry.get("env")
    headers = entry.get("headers")
    auth = entry.get("auth")
    auth_view: Optional[Dict[str, str]] = None
    if isinstance(auth, Mapping):
        auth_view = {"type": str(auth.get("type") or "")}
        for field in ("user", "token"):
            if field in auth:
                auth_view[field] = _value_source(auth[field])
    return {
        "name": str(entry.get("name") or "?"),
        "scope": str(entry.get("scope") or "user"),
        "source": str(entry.get("source") or "unknown"),
        "transport": str(entry.get("transport") or "stdio"),
        "command": command,
        "arg_count": max(0, len(cmd_list) - 1),
        "url": _redact_url(entry.get("url")) if entry.get("url") else None,
        "enabled": bool(entry.get("enabled", True)),
        "exposure": str(entry.get("exposure") or "hidden"),
        "tools": _string_list(entry.get("tools")),
        "toolsets": _string_list(entry.get("toolsets")),
        "readOnly": bool(entry.get("readOnly", False)),
        "auto_register_tools": bool(entry.get("auto_register_tools", True)),
        "env_var_names": sorted(str(key) for key in env) if isinstance(env, dict) else [],
        "header_names": sorted(str(key) for key in headers) if isinstance(headers, dict) else [],
        "auth": auth_view,
        "bearerTokenEnvVar": str(entry.get("bearerTokenEnvVar") or "") or None,
        "config_error": str(entry.get("config_error") or "") or None,
    }

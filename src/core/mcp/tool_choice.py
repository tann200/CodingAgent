"""Which tools of an MCP server only read (MCP-4 item 1).

A server may mark its read-only tools (``annotations.readOnlyHint``), but the
mark comes from the server and is not proof.  The choice therefore uses the
mark and the name together:

- a name that says change overrides the mark (``delete_everything`` marked
  read-only is treated as a change);
- a mark is believed when the name does not contradict it;
- a name that only reads selects the tool when the server said nothing;
- an unknown name is treated as a change, so the asking before a change
  stays (every MCP tool keeps its permission question either way).

The choice orders the tools of a server's group, read-only ones first; it
approves nothing.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, List, Optional, Tuple

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_NON_WORD = re.compile(r"[^a-z0-9]+")

# Words that say the tool changes something.  A tool whose name carries any
# of them is not selected as read-only, whatever the server's mark says.
_CHANGING_WORDS = frozenset(
    {
        "add", "apply", "assign", "attach", "block", "build", "cancel",
        "change", "checkout", "close", "clone", "commit", "complete",
        "configure", "connect", "create", "delete", "deploy", "detach",
        "disable", "disconnect", "drop", "edit", "enable", "end", "exec",
        "execute",
        "fill", "finish", "fix", "grant", "handle", "insert", "install",
        "invoke", "kill", "link", "lock", "make", "merge", "migrate",
        "modify", "mount", "move", "open", "perform", "patch", "post",
        "put", "register", "rename", "replace", "reset", "restart",
        "restore", "retry", "revert", "rollback", "run", "seed", "send",
        "set", "stage", "start", "stop", "submit", "subscribe", "sync",
        "tag", "terminate", "trigger", "truncate", "unassign", "unlink",
        "unlock", "unmount", "unsubscribe", "unstage", "uninstall",
        "upsert", "upload", "write",
    }
)

# Words that say the tool only reads.
_READING_WORDS = frozenset(
    {
        "browse", "cat", "check", "count", "describe", "detail", "details",
        "diff", "digest", "find", "fetch", "get", "grep", "head", "health",
        "info", "inspect", "list", "locate", "lookup", "log", "logs",
        "metrics", "overview", "ping", "poll", "preview", "query", "read",
        "report", "reports", "scan", "search", "show", "stats", "status",
        "summary", "tail", "trace", "validate", "verify", "version", "view",
        "watch", "whoami",
    }
)


def tool_words(tool_name: str) -> set:
    """The lower-case words of a tool name (snake, kebab and camelCase split)."""
    text = _CAMEL_BOUNDARY.sub("_", str(tool_name or ""))
    return {word for word in _NON_WORD.sub("_", text.lower()).split("_") if word}


def classify_read_only(tool_name: str, read_only_hint: Optional[bool]) -> bool:
    """True when *tool_name* may be selected as a read-only tool.

    *read_only_hint* is the server's mark (``annotations.readOnlyHint``); it
    is not proof.  See the module docstring for the full rule.
    """
    words = tool_words(tool_name)
    if words & _CHANGING_WORDS:
        return False  # the name says change; the mark is not proof
    if read_only_hint is True:
        return True
    if read_only_hint is False:
        return False  # the server warned; believe it
    return bool(words & _READING_WORDS)


def order_read_only_first(items: Iterable[Tuple[str, bool]]) -> List[str]:
    """Names with read-only ones first; the order inside each half is kept."""
    read_only: List[str] = []
    changing: List[str] = []
    for name, is_read_only in items:
        (read_only if is_read_only else changing).append(name)
    return [*read_only, *changing]


def client_tool_definitions(client: Any) -> list:
    """The tool definitions a client cached from ``tools/list``.

    Every transport client keeps its last ``tools/list`` on ``tools`` or
    ``_tools``; a client without one contributes no marks, and the choice
    falls back to the tool names alone.
    """
    if client is None:
        return []
    for attr in ("tools", "_tools"):
        value = getattr(client, attr, None)
        if isinstance(value, list):
            return value
    return []


def marks_from_client(client: Any) -> dict:
    """The server's read-only marks of one client's tools, by tool name."""
    marks: dict = {}
    for tool_def in client_tool_definitions(client):
        name = str(getattr(tool_def, "name", "") or "")
        if name:
            hint = getattr(tool_def, "read_only_hint", None)
            marks[name] = hint if isinstance(hint, bool) else None
    return marks


def stamp_registry_choice(registry: Any, server_name: str, marks: dict) -> int:
    """Record on the registry which of a server's tools only read.

    Returns the number of stamped entries.  The mark of the server and the
    tool name together decide (the module docstring); nothing is approved —
    every MCP tool keeps its permission question either way.
    """
    if not (hasattr(registry, "list") and callable(registry.list)):
        return 0
    stamped = 0
    for entry_name in registry.list():
        entry = (
            registry.get(entry_name)
            if callable(getattr(registry, "get", None))
            else None
        )
        if not isinstance(entry, dict):
            continue
        if entry.get("origin") != "mcp" or str(
            entry.get("mcp_server") or ""
        ) != server_name:
            continue
        tool = str(entry.get("mcp_tool") or "")
        entry["mcp_read_only"] = classify_read_only(tool, marks.get(tool))
        stamped += 1
    return stamped


__all__ = [
    "classify_read_only",
    "client_tool_definitions",
    "marks_from_client",
    "order_read_only_first",
    "stamp_registry_choice",
    "tool_words",
]

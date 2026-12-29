"""On-demand optional tool-group loader (TASK-44, inspired by haze loadToolGroup).

Keeps default flat toolsets lean while allowing sessions to unlock optional
specialist tool groups (``git-write``, ``security``) on demand at zero idle
schema cost.

PK-13: a pack may declare tool groups (``tools`` in ``pack.json``) that name
an MCP server and up to eight of its tools.  The groups of a pack that
matches the project join the offered names while their server is connected —
the orchestrator's ``mcp_manager.status_snapshot()`` is the single source of
truth; with no orchestrator, no manager or any error only the built-in groups
are offered.  Loading a group replaces the group loaded before it (the
runtime policy exposes one group per turn), and the tools of a pack-managed
server stay hidden until their group is loaded.  Loading a group approves
nothing: the permission questions of the MCP tools stay as they are.

MCP-4 (day D8): an added server becomes a tool group without a pack — the
server's own name is the group, one line for the model, its tools when it
asks.  A server a pack already groups does not get a second group, and a
group name is never duplicated.  The tools of a server group resolve from
the registry, read-only ones first (MCP-4 item 1: the choice at add time,
by the mark of the server and by name; the manager records it).

PK-13 item 4 — offering ``load_tool_group`` to the compact (9B/12B) tier —
is closed: the compact and standard toolsets list the tool, and the runtime
policy has headroom after the D2 split.  The loader needs no extension API:
the toolset YAML is the extension point.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Tuple

from src.tools._tool import PermissionKind, tool

TOOL_GROUPS: Dict[str, Tuple[str, ...]] = {
    "git-write": ("git_commit", "git_stash", "git_restore"),
    "security": ("security_scan",),
}

# PK-13: groups of the packs that match the project, cached per working
# directory so the schema path does not rescan the disk on every call.
_GROUP_TTL_S = 30.0
_group_cache: Dict[str, Tuple[float, Tuple[Tuple[str, str, Tuple[str, ...]], ...]]] = {}


def reset_pack_group_state() -> None:
    """Drop the cached pack groups (test hygiene)."""
    _group_cache.clear()


def _project_dir(orchestrator: Any = None) -> str:
    """The folder of the project; it is often not the folder of the process."""
    folder = getattr(orchestrator or _active_orchestrator(), "working_dir", None)
    if folder:
        return str(folder)
    try:
        from src.tools.tools_config import get_default_workdir

        return str(get_default_workdir())
    except Exception:
        return ""


def _pack_groups(workdir: str) -> Tuple[Tuple[str, str, Tuple[str, ...]], ...]:
    """(name, server, tools) triples of the groups of the matching packs."""
    now = time.monotonic()
    hit = _group_cache.get(workdir)
    if hit is not None and now - hit[0] < _GROUP_TTL_S:
        return hit[1]
    try:
        from src.core.packs.detect import packs_for

        groups: list = []
        for pack, _folder in packs_for(workdir, []):
            groups.extend((group.name.lower(), group.server, group.tools) for group in pack.groups)
    except Exception:
        return ()  # A failed scan is retried on the next call, not cached.
    result = tuple(groups)
    _group_cache[workdir] = (now, result)
    return result


def _connected_servers(orchestrator: Any) -> set:
    """The server names the orchestrator's MCP manager reports connected.

    No orchestrator, no manager or any error: the empty set, so only the
    built-in groups survive that.
    """
    try:
        manager = getattr(orchestrator, "mcp_manager", None)
        if manager is None or not callable(getattr(manager, "status_snapshot", None)):
            return set()
        snapshot = manager.status_snapshot()
        return {str(name) for name in (snapshot or {}).get("server_names", [])}
    except Exception:
        return set()


def offered_groups(orchestrator: Any) -> list:
    """Built-in groups, pack groups of connected servers, and the servers.

    MCP-4 item 2: every connected server a pack does not already group
    becomes a group of its own — the server's name, one line for the model.
    A name is never offered twice.
    """
    names = list(TOOL_GROUPS)
    connected = _connected_servers(orchestrator)
    if not connected:
        return names
    pack_groups = _pack_groups(_project_dir(orchestrator))
    pack_managed = {server for _name, server, _tools in pack_groups}
    for name, server, _tools in pack_groups:
        if name not in TOOL_GROUPS and server in connected:
            names.append(name)
    from src.core.mcp.tool_names import normalize_name_part

    known = set(names)
    for server in sorted(connected):
        if server in pack_managed:
            continue
        group = normalize_name_part(server)
        if group in known:
            continue
        known.add(group)
        names.append(group)
    return names


def _server_group_servers(orchestrator: Any, key: str) -> list:
    """Servers whose name normalizes to *key*, known from the connection or
    from the registry (registered tools remember their server even after a
    drop, so a load can say the server is not connected instead of the group
    is unknown)."""
    from src.core.mcp.tool_names import normalize_name_part

    found: list = []
    seen: set = set()
    for server in sorted(_connected_servers(orchestrator)):
        if normalize_name_part(server) == key and server not in seen:
            seen.add(server)
            found.append(server)
    registry = getattr(orchestrator, "tool_registry", None)
    if registry is not None and callable(getattr(registry, "list", None)):
        for name in registry.list():
            entry = (
                registry.get(name)
                if callable(getattr(registry, "get", None))
                else None
            )
            if not isinstance(entry, dict) or entry.get("origin") != "mcp":
                continue
            server = str(entry.get("mcp_server") or "")
            if server and normalize_name_part(server) == key and server not in seen:
                seen.add(server)
                found.append(server)
    return found


def _server_group_tools(orchestrator: Any, key: str) -> Tuple[str, ...]:
    """The tools of the connected servers whose name normalizes to *key*,
    read-only ones first (MCP-4 item 1).  The registry is the single source:
    a tool the schema path does not know cannot be exposed."""
    from src.core.mcp.tool_choice import classify_read_only, order_read_only_first

    servers = _connected_servers(orchestrator)
    if not servers:
        return ()
    registry = getattr(orchestrator, "tool_registry", None)
    if registry is None or not callable(getattr(registry, "list", None)):
        return ()
    from src.core.mcp.tool_names import normalize_name_part

    wanted = {
        server for server in servers if normalize_name_part(server) == key
    }
    if not wanted:
        return ()
    pairs: list = []
    for name in registry.list():
        entry = (
            registry.get(name)
            if callable(getattr(registry, "get", None))
            else None
        )
        if not isinstance(entry, dict) or entry.get("origin") != "mcp":
            continue
        if str(entry.get("mcp_server") or "") not in wanted:
            continue
        if str(entry.get("schema_visibility") or "") == "alias_only":
            continue
        flag = entry.get("mcp_read_only")
        if not isinstance(flag, bool):
            flag = classify_read_only(str(entry.get("mcp_tool") or ""), None)
        pairs.append((name, flag))
    return tuple(order_read_only_first(pairs))


def is_pack_managed_server(server: str) -> bool:
    """True when a group of a matching pack names *server*."""
    if not server:
        return False
    return any(group_server == server for _n, group_server, _t in _pack_groups(_project_dir()))


def _server_connected(orchestrator: Any, server: str) -> bool:
    """Is *server* connected right now?  The manager snapshot is the single
    source; without a manager the connection cannot be confirmed and a pack
    group fails closed."""
    return server in _connected_servers(orchestrator)


def get_tools_for_group(group: str, orchestrator: Any = None) -> Tuple[str, ...]:
    """Return the tool names belonging to *group*, or an empty tuple.

    Pack groups resolve to the canonical MCP registry names
    (``mcp__<server>__<tool>``) so the runtime policy exposes exactly the
    tools the schema path knows.  An added server's group (MCP-4 item 2)
    resolves from the registry: its tools, read-only ones first.
    """
    key = (group or "").strip().lower()
    tools = TOOL_GROUPS.get(key)
    if tools is not None:
        return tools
    orch = orchestrator if orchestrator is not None else _active_orchestrator()
    for name, server, group_tools in _pack_groups(_project_dir(orch)):
        if name == key:
            from src.core.mcp.tool_names import model_facing_tool_name

            return tuple(model_facing_tool_name(server, tool_name) for tool_name in group_tools)
    return _server_group_tools(orch, key)


def _active_orchestrator() -> Any:
    try:
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

        return _ACTIVE_ORCHESTRATOR_VAR.get(None)
    except Exception:
        return None


@tool(tags=["coding"], permission_kind=PermissionKind.NONE)
def load_tool_group(
    group: str,
) -> Dict[str, Any]:
    """Load an optional specialist tool group for subsequent turns.

    The offered names are the built-in ``git-write`` and ``security`` groups,
    the groups of the packs that match the project and whose MCP server is
    connected, and — MCP-4 item 2 — one group per other connected server: an
    added server is a group without a pack, its tools arrive when it asks.
    The schema enum and description list them when the schema is built.
    Loading a group replaces the group loaded before it, so the number of
    unlocked tools stays the same.  Loading approves nothing: the permission
    questions of the MCP tools stay as they are.

    group: the name of the group to load
    """
    key = (group or "").strip().lower()
    orch = _active_orchestrator()
    pack_group = None
    for name, server, group_tools in _pack_groups(_project_dir(orch)):
        if name == key:
            pack_group = (server, tuple(group_tools))
            break
    tools = TOOL_GROUPS.get(key)
    server_group: list = []
    if tools is None and pack_group is None:
        server_group = _server_group_servers(orch, key)
    if tools is None and pack_group is None and not server_group:
        offered = ", ".join(offered_groups(orch))
        return {
            "status": "error",
            "error": (
                f"Unknown tool group {group!r}. "
                f"Available groups: {offered}."
            ),
        }
    if pack_group is not None:
        server, group_tools = pack_group
        if not _server_connected(orch, server):
            return {
                "status": "error",
                "error": (
                    f"Tool group {key!r} needs the MCP server {server!r}, "
                    "which is not connected."
                ),
            }
        from src.core.mcp.tool_names import model_facing_tool_name

        tool_list = [model_facing_tool_name(server, name) for name in group_tools]
    elif server_group:
        if not any(_server_connected(orch, server) for server in server_group):
            return {
                "status": "error",
                "error": (
                    f"Tool group {key!r} needs the MCP server {server_group[0]!r}, "
                    "which is not connected."
                ),
            }
        tool_list = list(get_tools_for_group(key, orch))
        if not tool_list:
            return {
                "status": "ok",
                "group": key,
                "already_loaded": False,
                "tools": [],
                "message": (
                    f"Loaded tool group '{key}'; the server behind it currently "
                    "offers no tools, so there is nothing to use yet."
                ),
            }
    else:
        tool_list = list(tools or ())

    already_loaded = False
    try:
        if orch is not None:
            loaded = getattr(orch, "_loaded_tool_groups", None)
            already_loaded = (
                isinstance(loaded, (set, list, tuple))
                and key in {str(item) for item in loaded}
            )
            # PK-13 item 3: loading replaces the previous group so the
            # number of unlocked tools stays the same; the runtime policy
            # exposes only one group per turn.
            orch._loaded_tool_groups = {key}
    except Exception:
        already_loaded = False

    return {
        "status": "ok",
        "group": key,
        "already_loaded": already_loaded,
        "tools": tool_list,
        "message": f"Loaded tool group '{key}' ({', '.join(tool_list)}); available on the next turn.",
    }

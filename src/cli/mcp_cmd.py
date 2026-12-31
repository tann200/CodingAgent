"""``codingagent mcp`` — setup, inspection, and health checks for MCP servers.

Mirrors the TUI ``/mcp`` command for headless/scriptable use. Every output path
is redacted: environment-variable *names* may be printed, values never are.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from src.cli._helpers import print_json, resolve_workdir

_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_UNSAFE_RE = re.compile(r"[;&$`\\|<>]")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def run_mcp(args: Any) -> int:
    sub = getattr(args, "mcp_action", "list") or "list"
    workdir = resolve_workdir(getattr(args, "workdir", None))
    as_json = bool(getattr(args, "json", False))

    if sub == "list":
        return _list_servers(workdir, as_json)
    if sub == "status":
        return _status_servers(workdir, as_json, bool(getattr(args, "live", False)))
    if sub == "search":
        return _search_registry(args, as_json)
    if sub == "add":
        return _add_server(workdir, args)
    if sub == "init":
        return _init_servers(workdir, args)
    if sub == "inspect":
        return _inspect_server(workdir, args.name, as_json)
    if sub == "import":
        return _import_servers(workdir, args)
    if sub == "doctor":
        return _doctor(workdir, as_json)
    if sub in ("enable", "disable"):
        return _set_enabled(workdir, args.name, sub == "enable", args)
    if sub == "approve":
        return _approve(workdir, args)
    if sub == "remove":
        return _remove_server(workdir, args.name, args)

    print(f"Error: unknown mcp action '{sub}'", file=sys.stderr)
    return 2


def _configured_servers(workdir: str) -> list:
    from src.core.config_loader import get_mcp_servers

    servers = get_mcp_servers(working_dir=Path(workdir))
    out: list[dict] = []
    import re as _re
    from src.core.security.redaction import redact_secrets

    for s in servers if isinstance(servers, list) else []:
        if not isinstance(s, dict):
            continue
        raw_cmd = s.get("cmd")
        if isinstance(raw_cmd, list) and raw_cmd:
            cmd_str = " ".join(str(x) for x in raw_cmd)
        elif isinstance(raw_cmd, str) and raw_cmd.strip():
            cmd_str = raw_cmd.strip()
        elif s.get("command"):
            args_val = s.get("args") or []
            args_list = args_val if isinstance(args_val, list) else [args_val]
            cmd_str = " ".join([str(s["command"])] + [str(a) for a in args_list])
        elif s.get("url"):
            cmd_str = str(s["url"])
        else:
            cmd_str = " ".join(str(x) for x in (s.get("args") or []))
        cmd_str = redact_secrets(_re.sub(r"://[^/@\s]+@", "://[REDACTED]@", cmd_str))
        out.append(
            {
                "name": s.get("name", "?"),
                "cmd": cmd_str,
                "transport": s.get("transport", "stdio"),
                "auto_register_tools": s.get("auto_register_tools", True),
            }
        )
    return out


def _raw_servers(workdir: str) -> List[Dict[str, Any]]:
    from src.core.config_loader import get_mcp_servers

    servers = get_mcp_servers(working_dir=Path(workdir))
    return [server for server in servers if isinstance(server, dict)]


def _redacted(server: Dict[str, Any]) -> Dict[str, Any]:
    from src.core.mcp.config import redact_mcp_entry

    return redact_mcp_entry(server)


def _find_server(workdir: str, name: str) -> Dict[str, Any] | None:
    for server in _raw_servers(workdir):
        if str(server.get("name")) == name:
            return server
    return None


def _print_redacted(server: Dict[str, Any]) -> None:
    view = _redacted(server)
    print(f"MCP server: {view['name']}")
    print(f"  scope/source : {view['scope']} / {view['source']}")
    print(f"  transport    : {view['transport']}")
    print(f"  enabled      : {view['enabled']}")
    print(f"  exposure     : {view['exposure']}")
    print(f"  readOnly     : {view['readOnly']}")
    print(f"  command      : {view['command'] or '-'} ({view['arg_count']} args)")
    if view["url"]:
        print(f"  url          : {view['url']}")
    if view["env_var_names"]:
        print("  env names    : " + ", ".join(view["env_var_names"]))
    if view["bearerTokenEnvVar"]:
        print(f"  token env    : {view['bearerTokenEnvVar']}")
    if view.get("auth"):
        details = ", ".join(
            f"{field} from {source}"
            for field, source in view["auth"].items()
            if field != "type"
        )
        line = f"  auth           : {view['auth']['type']}"
        print(line + (f" ({details})" if details else ""))
    if view["tools"]:
        print("  tools        : " + ", ".join(view["tools"]))
    if view["toolsets"]:
        print("  toolsets     : " + ", ".join(view["toolsets"]))
    if view["config_error"]:
        print(f"  config error : {view['config_error']}")


def _list_servers(workdir: str, as_json: bool) -> int:
    servers = _configured_servers(workdir)
    if as_json:
        print_json({"servers": servers})
        return 0
    if not servers:
        print("No MCP servers configured.")
        return 0
    print("Configured MCP servers:")
    for s in servers:
        auto = "auto" if s["auto_register_tools"] else "manual"
        print(f"  - {s['name']}  ({s['cmd'] or '(no cmd)'})  [{s['transport']} / {auto}]")
    return 0


def _status_servers(workdir: str, as_json: bool, live: bool) -> int:
    servers = [_redacted(server) for server in _raw_servers(workdir)]
    payload: Dict[str, Any] = {
        "servers": servers,
        "connected": [],
        "note": "CLI does not hold live MCP connections",
    }
    if live:
        payload["manager"] = {
            "available": False,
            "note": "No live orchestrator manager in CLI process; use TUI /mcp status --live",
        }
    if as_json:
        print_json(payload)
        return 0
    if not servers:
        print("No MCP servers configured. Connection status is not tracked headlessly.")
        return 0
    print("MCP server status (configured; CLI holds no live connections):")
    for server in servers:
        suffix = " [disabled]" if not server["enabled"] else ""
        print(f"  - {server['name']} ({server['transport']}, {server['exposure']}){suffix}")
    return 0


def _search_registry(args: Any, as_json: bool) -> int:
    """MCP-5: ``codingagent mcp search NAME`` — the official registry, by name.

    The search happens only because the user asked.  Every result names the
    maker, the source and the command of the server: being listed says
    nothing about safety.  No connection to the registry is an ordinary
    message (exit 0), not an error; a too-short query is a usage error.
    """
    from src.core.mcp.registry_search import search_registry

    query = str(getattr(args, "query", "") or "")
    result = search_registry(query)
    status = str(result.get("status") or "error")
    if as_json:
        print_json(result)
        if status == "short-query":
            return 2
        return 0 if status in ("ok", "unreachable") else 1
    if status == "short-query":
        print(str(result.get("message") or ""), file=sys.stderr)
        return 2
    if status in ("unreachable", "error"):
        print(str(result.get("message") or "The registry could not be read."))
        return 0 if status == "unreachable" else 1
    results = list(result.get("results") or [])
    if not results:
        print(str(result.get("message") or f"No server in the registry matches {query!r}."))
        return 0
    print(f"{len(results)} of {result.get('total', len(results))} registry match(es) for {query!r}:")
    for entry in results:
        deprecated = " [deprecated]" if entry.get("status") == "deprecated" else ""
        print(f"  - {entry.get('name')} {entry.get('version')}{deprecated}")
        if entry.get("description"):
            print(f"    {entry['description']}")
        print(f"    maker:   {entry.get('maker')} ({entry.get('source')})")
        if entry.get("command"):
            print(f"    command: {entry['command']}")
        if entry.get("env"):
            print(f"    needs:   {', '.join(entry['env'])} (environment variable names)")
        print(f"    add:     {entry.get('add')}")
    if result.get("truncated"):
        print("The registry holds more matches; the search stopped at the page limit.")
    print("Being listed says nothing about safety: check the maker and the command before adding.")
    return 0


def _confirm(args: Any) -> bool:
    if bool(getattr(args, "dry_run", False)) or bool(getattr(args, "yes", False)):
        return True
    if sys.stdin.isatty():
        try:
            answer = input("Apply MCP configuration change? [y/N] ").strip().lower()
            return answer in {"y", "yes"}
        except EOFError:
            return False
    print(
        "Error: headless MCP setup requires explicit --yes (and --scope for workspace)",
        file=sys.stderr,
    )
    return False


def _parse_add_extras(tokens: List[str]) -> Tuple[Dict[str, Any], List[str]]:
    extras: Dict[str, Any] = {"env_names": [], "read_only": False}
    command: List[str] = []
    index = 0
    flag_fields = {
        "--url": "url",
        "--transport": "transport",
        "--scope": "scope",
        "--toolsets": "toolsets",
        "--expose": "expose",
        "--bearer-token-env-var": "bearer_token_env_var",
        "--env-name": "env_names",
    }
    bool_fields = {
        "--read-only": "read_only",
        "--test": "test",
        "--dry-run": "dry_run",
        "--yes": "yes",
        "--json": "json",
    }

    while index < len(tokens):
        token = tokens[index]
        if token == "--":  # noqa: S105 -- CLI end-of-options sentinel, not a credential
            command.extend(tokens[index + 1 :])
            break
        matched = False
        for flag, field in flag_fields.items():
            if token == flag:
                if index + 1 >= len(tokens):
                    raise ValueError(f"missing value for {flag}")
                value = tokens[index + 1]
                if field == "env_names":
                    extras[field].append(value)
                else:
                    extras[field] = value
                index += 2
                matched = True
                break
            if token.startswith(flag + "="):
                value = token.split("=", 1)[1]
                if field == "env_names":
                    extras[field].append(value)
                else:
                    extras[field] = value
                index += 1
                matched = True
                break
        if matched:
            continue
        if token in bool_fields:
            extras[bool_fields[token]] = True
            index += 1
            continue
        command.append(token)
        index += 1
    return extras, command


def _validate_add(
    name: str,
    command: List[str],
    url: str | None,
    env_names: List[str],
    token_var: str | None,
) -> str | None:
    if not name or not _NAME_RE.match(name):
        return f"invalid server name '{name}': use only letters, digits, - and _"
    if bool(command) == bool(url):
        return "provide either a command or --url, not both"
    if command and _UNSAFE_RE.search(" ".join(command)):
        return "command contains unsafe shell characters"
    for env_name in [*env_names, *([token_var] if token_var else [])]:
        if not _ENV_NAME_RE.match(str(env_name)):
            return f"invalid environment variable name: {env_name}"
    return None


async def _probe_entry(name: str, entry: Dict[str, Any]) -> None:
    from src.core.mcp.mcp_client import create_mcp_client

    env_names = list((entry.get("env") or {}).keys())
    env = {key: os.environ.get(key, "") for key in env_names}
    headers: Dict[str, str] = {}
    token_var = entry.get("bearerTokenEnvVar")
    if token_var:
        token = os.environ.get(str(token_var), "")
        if token:
            headers["Authorization"] = f"Bearer {token}"
    client = create_mcp_client(
        name,
        cmd=list(entry.get("cmd") or []) or None,
        url=entry.get("url"),
        headers=headers,
        env=env,
    )
    try:
        await asyncio.wait_for(client.connect(), timeout=10)
        await client.list_tools()
    finally:
        await client.disconnect()


def _build_add_entry(
    args: Any, extras: Dict[str, Any], command: List[str]
) -> Tuple[Dict[str, Any], str, str, bool]:
    url = extras.get("url") or getattr(args, "url", None)
    transport = (
        extras.get("transport")
        or getattr(args, "transport", None)
        or ("http" if url else "stdio")
    )
    scope = extras.get("scope") or getattr(args, "scope", None) or "user"
    exposure = extras.get("expose") or getattr(args, "expose", None) or "hidden"
    read_only = bool(extras.get("read_only") or getattr(args, "read_only", False))
    token_var = extras.get("bearer_token_env_var") or getattr(args, "bearer_token_env_var", None)

    raw_toolsets = extras.get("toolsets") or getattr(args, "toolsets", None)
    toolsets = (
        [item.strip() for item in str(raw_toolsets).split(",") if item.strip()]
        if raw_toolsets
        else []
    )
    env_names = list(getattr(args, "env_name", None) or []) + list(extras.get("env_names") or [])

    entry: Dict[str, Any] = {
        "transport": transport,
        "scope": scope,
        "enabled": True,
        "exposure": exposure,
        "readOnly": read_only,
        "auto_register_tools": True,
    }
    if url:
        entry["url"] = url
    else:
        entry["cmd"] = command
    if toolsets:
        entry["toolsets"] = toolsets
    if token_var:
        entry["bearerTokenEnvVar"] = token_var
    if env_names:
        entry["env"] = {str(key): f"${{{key}}}" for key in env_names}
    return entry, scope, transport, bool(extras.get("test", False))


def _add_server(workdir: str, args: Any) -> int:
    from src.cli.mcp_presets import enforce_no_literal_secrets, format_redacted_plan
    from src.core.config_loader import upsert_mcp_server

    try:
        extras, command = _parse_add_extras(list(getattr(args, "cmd", None) or []))
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # argparse.REMAINDER captures policy flags placed after <name>, so mirror
    # the parsed extras back onto args for shared helpers such as _confirm().
    for flag in ("dry_run", "yes", "json", "test"):
        if extras.get(flag):
            setattr(args, flag, True)

    entry, scope, _transport, should_test = _build_add_entry(args, extras, command)
    explicit_scope = extras.get("scope") or getattr(args, "scope", None)
    if (
        not explicit_scope
        and command
        and not entry.get("url")
        and not extras.get("test")
        and not extras.get("dry_run")
    ):
        # Backward compatibility: the original `mcp add <name> <cmd...>` wrote
        # workspace config. New policy-aware flows default to user scope.
        entry["scope"] = "workspace"
        scope = "workspace"
    error = _validate_add(
        args.name, command, entry.get("url"), list((entry.get("env") or {}).keys()),
        entry.get("bearerTokenEnvVar"),
    )
    if error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    secret_error = enforce_no_literal_secrets(entry)
    if secret_error:
        print(f"Error: {secret_error}", file=sys.stderr)
        return 1

    if not _confirm(args):
        return 2

    if getattr(args, "dry_run", False) or extras.get("dry_run"):
        print(format_redacted_plan([("add", entry)], as_json=bool(getattr(args, "json", False))))
        return 0

    if should_test:
        try:
            asyncio.run(_probe_entry(args.name, entry))
        except Exception as exc:
            print(f"Error: MCP connectivity test failed: {exc}", file=sys.stderr)
            return 1
        print(f"MCP connectivity test passed: {args.name}")

    config_path = upsert_mcp_server(
        args.name, entry, scope=scope, workdir=workdir
    )
    if getattr(args, "json", False) or extras.get("json"):
        print_json(
            {
                "added": args.name,
                "config_path": str(config_path),
                "server": _redacted({**entry, "name": args.name}),
            }
        )
    else:
        print(f"MCP server added: {args.name}")
        print(f"  Config saved to {config_path}")
        print("Restart the agent session to connect to the new server.")
    return 0


def _init_servers(workdir: str, args: Any) -> int:
    from src.cli.mcp_presets import (
        enforce_no_literal_secrets,
        format_redacted_plan,
        resolve_preset,
    )
    from src.core.config_loader import upsert_mcp_server

    resolved = resolve_preset(args.preset)
    if not resolved:
        print(f"Error: unknown or empty MCP preset '{args.preset}'", file=sys.stderr)
        return 1

    entries: List[Tuple[str, Dict[str, Any]]] = []
    for name, raw_entry in resolved:
        entry = dict(raw_entry)
        entry["scope"] = args.scope
        error = enforce_no_literal_secrets(entry)
        if error:
            print(f"Error: preset {name}: {error}", file=sys.stderr)
            return 1
        entries.append((name, entry))

    if getattr(args, "dry_run", False):
        print(format_redacted_plan(entries, as_json=bool(getattr(args, "json", False))))
        return 0
    if not _confirm(args):
        return 2

    written: List[str] = []
    for _name, entry in entries:
        server_name = str(entry.get("name") or _name)
        upsert_mcp_server(
            server_name,
            entry,
            scope=args.scope,
            workdir=workdir,
        )
        written.append(server_name)

    if getattr(args, "json", False):
        print_json({"initialized": written, "scope": args.scope, "preset": args.preset})
    else:
        print(f"Initialized MCP preset '{args.preset}' in {args.scope} scope:")
        for name in written:
            print(f"  - {name}")
        print("Restart the agent session to connect to new servers.")
    return 0


def _inspect_server(workdir: str, name: str, as_json: bool) -> int:
    server = _find_server(workdir, name)
    if server is None:
        print(f"Error: MCP server '{name}' is not configured", file=sys.stderr)
        return 1
    if as_json:
        print_json(_redacted(server))
    else:
        _print_redacted(server)
    return 0


def _doctor(workdir: str, as_json: bool) -> int:
    from src.core.orchestration.graph.tool_budget import get_tool_budget

    reports: List[Dict[str, Any]] = []
    for server in _raw_servers(workdir):
        view = _redacted(server)
        exposure = str(view["exposure"])
        visible = exposure in {"direct", "deferred", "codemode"}
        view["declared_tool_count"] = len(view["tools"])
        view["visible_declared_tool_count"] = len(view["tools"]) if visible else 0
        view["healthy"] = not bool(view["config_error"])
        view["enabled"] = bool(view["enabled"])
        reports.append(view)

    budgets = {
        tier: {
            "max_tools": budget.max_visible_tools,
            "max_schema_tokens": budget.max_schema_tokens,
        }
        for tier in ("nano", "compact", "standard", "frontier")
        for budget in (get_tool_budget(tier),)
    }
    payload = {
        "servers": reports,
        "server_count": len(reports),
        "unhealthy_count": sum(1 for item in reports if not item["healthy"]),
        "tool_budgets": budgets,
        "note": "Redacted offline diagnosis; no MCP server was started.",
    }
    if as_json:
        print_json(payload)
        return 0 if payload["unhealthy_count"] == 0 else 1
    if not reports:
        print("No MCP servers configured.")
        return 0
    for item in reports:
        state = "OK" if item["healthy"] else "ERROR"
        print(
            f"  - {item['name']}: {state} | {item['scope']} | {item['transport']} | "
            f"enabled={item['enabled']} | exposure={item['exposure']} | "
            f"visible declared tools={item['visible_declared_tool_count']}"
        )
        if item["config_error"]:
            print(f"      error: {item['config_error']}")
    return 0 if payload["unhealthy_count"] == 0 else 1


def _set_enabled(workdir: str, name: str, enabled: bool, args: Any) -> int:
    from src.core.config_loader import set_mcp_server_enabled

    if not _confirm(args):
        return 2
    found = set_mcp_server_enabled(
        name, enabled, workdir=workdir, scope=getattr(args, "scope", None)
    )
    if not found:
        print(f"Error: MCP server '{name}' is not configured", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print_json({"name": name, "enabled": enabled})
    else:
        print(f"MCP server '{name}' {'enabled' if enabled else 'disabled'}")
    return 0


def _approve(workdir: str, args: Any) -> int:
    """Show what is new in the project, and allow it after a yes."""
    from src.core.security.project_approval import approve, waiting_in_words

    as_json = bool(getattr(args, "json", False))
    try:
        lines = waiting_in_words(workdir)
        if not as_json:
            print("\n".join(["New or changed in this project:", *(f"  {line}" for line in lines)]) if lines else "Nothing waits for an approval.")
        if lines and not _confirm(args):
            return 2
        done = approve(workdir) if lines else []
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print_json({"approved": done})
    elif done:
        print("Allowed. It is used from the next start on.")
    return 0


def _remove_server(workdir: str, name: str, args: Any) -> int:
    from src.core.config_loader import remove_mcp_server

    if not _confirm(args):
        return 2
    found = remove_mcp_server(
        name, workdir=workdir, scope=getattr(args, "scope", None)
    )
    if not found:
        print(f"Error: MCP server '{name}' is not configured", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print_json({"removed": name})
    else:
        print(f"MCP server removed: {name}")
    return 0


def _parse_selection(text: Any) -> List[str]:
    names: List[str] = []
    for part in str(text or "").split(","):
        name = part.strip()
        if name and name not in names:
            names.append(name)
    return names


def _import_servers(workdir: str, args: Any) -> int:
    """MCP-2: show the importable servers; take over only the chosen ones."""
    from src.core.mcp.config import redact_mcp_entry
    from src.core.mcp.import_config import import_candidates, take_over

    as_json = bool(getattr(args, "json", False))
    text = getattr(args, "text", None)
    from_paths = list(getattr(args, "from_paths", None) or [])
    for raw_path in from_paths:
        if not Path(str(raw_path)).is_file():
            print(f"Error: the file {raw_path} does not exist", file=sys.stderr)
            return 1
    try:
        candidates = import_candidates(
            workdir, text=text, from_paths=from_paths or None
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    views = [
        redact_mcp_entry({**candidate["entry"], "name": candidate["name"]})
        for candidate in candidates
    ]
    if not as_json:
        if not candidates:
            print(
                "No importable servers were found in the text or the known "
                "config files."
            )
        else:
            print("Importable MCP servers (the other tools' files were only read):")
            for candidate, view in zip(candidates, views, strict=True):
                target = view["command"] or view["url"] or "-"
                mark = (
                    " (already configured)" if candidate["already_configured"] else ""
                )
                error = f" | {view['config_error']}" if view["config_error"] else ""
                print(
                    f"  - {view['name']}  [{candidate['origin']}]  "
                    f"{target}{mark}{error}"
                )

    selected = _parse_selection(getattr(args, "select", None))
    if not selected and sys.stdin.isatty():
        try:
            answer = input(
                "Take over which servers? (comma-separated names, "
                "empty for none) "
            ).strip()
        except EOFError:
            answer = ""
        selected = _parse_selection(answer)

    if not selected:
        if as_json:
            print_json(
                {
                    "candidates": views,
                    "taken_over": [],
                    "note": "nothing was taken over without a choice",
                }
            )
        else:
            print(
                "Nothing was taken over: name the servers to take over "
                "with --select."
            )
        return 0

    cand_by_name = {str(candidate["name"]): candidate for candidate in candidates}
    view_by_name = {str(view["name"]): view for view in views}
    unknown = [name for name in selected if name not in cand_by_name]
    if unknown:
        print(
            f"Error: not an importable server: {', '.join(unknown)}",
            file=sys.stderr,
        )
        return 1

    if getattr(args, "dry_run", False):
        if as_json:
            print_json(
                {
                    "plan": [view_by_name[name] for name in selected],
                    "scope": getattr(args, "scope", None),
                }
            )
        else:
            print("Import plan (dry run; nothing was written):")
            for name in selected:
                view = view_by_name[name]
                target = view["command"] or view["url"] or "-"
                print(
                    f"  - {view['name']}  "
                    f"[{cand_by_name[name]['origin']}]  {target}"
                )
        return 0

    if not _confirm(args):
        return 2

    result = take_over(
        candidates,
        selected,
        scope=getattr(args, "scope", None),
        workdir=workdir,
    )
    if as_json:
        print_json({"taken_over": result["taken_over"], "paths": result["paths"]})
    else:
        for name in result["taken_over"]:
            print(
                f"MCP server imported: {name}  "
                f"(saved to {result['paths'][name]})"
            )
        if result["taken_over"]:
            print("Restart the agent session to connect to the new servers.")
    return 0

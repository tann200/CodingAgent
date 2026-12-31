"""MCP-5: search the official MCP registry by name.

``registry.modelcontextprotocol.io`` keeps the servers their makers publish.
This module searches it — only when the user searches, never on its own —
and turns each record into a candidate that fills the MCP-1 form: the maker,
the source and the command of the server.  Being listed says nothing about
safety, so every listing shows who made it, where it comes from and the
exact command it would run under.

The registry API (public, read-only, unauthenticated):

* ``GET /v0.1/servers?search=NAME&version=latest`` — case-insensitive
  substring search on server names; the search needs at least three
  Unicode characters after trimming, and the API answers HTTP 422 for a
  shorter one (the check is made here first, so a short query never
  costs a connection).
* ``version=latest`` keeps one record per server — the newest version;
  the same filters must stay on every page of ``metadata.nextCursor``.
* ``_meta["io.modelcontextprotocol.registry/official"].status`` is the
  registry's own status of the record (``active``, ``deprecated``); a
  deprecated version can stay the latest one, so the status is shown.

No connection to the registry is an ordinary message, not an exception:
``search_registry`` answers with ``status`` ``"unreachable"`` and says so.

The fetch goes through the shared validated-redirect facility
(``src.tools.web_tools._fetch_with_validated_redirects``), so every hop —
initial and final — is checked against the SSRF rules, and the final
address must stay HTTPS.
"""

from __future__ import annotations

from typing import Any, Dict, List
from urllib.parse import urlencode

#: The official registry.  Fixed: the module never follows a user-chosen
#: host, only the redirects of this one.
REGISTRY_URL = "https://registry.modelcontextprotocol.io"
SEARCH_PATH = "/v0.1/servers"

#: The registry's own rule: a search name needs at least three Unicode
#: characters after trimming surrounding whitespace.
MIN_QUERY_CHARS = 3

#: Pagination: at most this many pages of this many records each are read,
#: so a broad search cannot run forever; the rest is named as truncated.
MAX_PAGES = 3
PAGE_LIMIT = 50
#: At most this many candidates are returned; the count of all is kept.
MAX_SHOWN = 20

_OFFICIAL_META = "io.modelcontextprotocol.registry/official"

#: The launcher of a package by its registry type, when the record carries
#: no ``runtimeHint`` of its own.
_DEFAULT_LAUNCHER = {"npm": "npx -y", "pypi": "uvx"}

#: Transports of a remote record to the transport names of a server entry.
_REMOTE_TRANSPORTS = {"streamable-http": "http", "sse": "sse", "websocket": "ws"}


class _RegistryUnreachable(Exception):
    """The registry could not be reached or answered unexpectedly."""


def _fetch_json(url: str, timeout: int = 15) -> Any:
    """GET *url* through the shared validated-redirect facility; parse JSON.

    Raises :class:`_RegistryUnreachable` for every failure the user should
    hear as an ordinary message: a blocked hop, a final address that is no
    longer HTTPS, a connection error, a non-200 answer, malformed JSON.
    """
    try:
        from src.tools.web_tools import _fetch_with_validated_redirects

        response, final_url = _fetch_with_validated_redirects(url, timeout=timeout)
    except _RegistryUnreachable:
        raise
    except Exception as exc:  # noqa: BLE001 — any fetch failure is an ordinary message
        raise _RegistryUnreachable(str(exc) or type(exc).__name__) from exc
    try:
        status_code = getattr(response, "status_code", 200)
        if status_code != 200:
            raise _RegistryUnreachable(f"The registry answered HTTP {status_code}.")
        if not str(final_url).lower().startswith("https://"):
            raise _RegistryUnreachable(
                f"The registry redirected to a non-HTTPS address: {final_url}"
            )
        return response.json()
    except ValueError as exc:  # malformed JSON
        raise _RegistryUnreachable(f"The registry answered with unreadable data: {exc}") from exc
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()


def search_registry(query: str, timeout: int = 15) -> Dict[str, Any]:
    """Search the official registry by name; the result fills the MCP-1 form.

    Returns a dict with ``status`` — ``"ok"``, ``"short-query"``,
    ``"unreachable"`` or ``"error"`` — and ``results``: one candidate per
    matching server, each carrying its name, description, version, the
    registry's own status, the maker (its repository), the source, the
    transport, the command it would run under, its required environment
    names, and the ``codingagent mcp add`` line that takes it over.
    """
    trimmed = (query or "").strip()
    if len(trimmed) < MIN_QUERY_CHARS:
        return {
            "status": "short-query",
            "query": trimmed,
            "message": (
                f"A search name needs at least {MIN_QUERY_CHARS} characters; "
                f"{trimmed!r} is too short."
            ),
            "results": [],
            "total": 0,
            "truncated": False,
        }
    records: List[Dict[str, Any]] = []
    truncated = False
    try:
        cursor = ""
        for _ in range(MAX_PAGES):
            params = {"search": trimmed, "version": "latest", "limit": str(PAGE_LIMIT)}
            if cursor:
                params["cursor"] = cursor
            data = _fetch_json(f"{REGISTRY_URL}{SEARCH_PATH}?{urlencode(params)}", timeout=timeout)
            if not isinstance(data, dict):
                raise _RegistryUnreachable("The registry answered with unexpected data.")
            page = data.get("servers")
            if page is None:
                raise _RegistryUnreachable("The registry answered with unexpected data.")
            if not isinstance(page, list):
                raise _RegistryUnreachable("The registry answered with unexpected data.")
            records.extend(item for item in page if isinstance(item, dict))
            metadata = data.get("metadata") or {}
            cursor = str(metadata.get("nextCursor") or "") if isinstance(metadata, dict) else ""
            if not cursor:
                break
        else:
            truncated = bool(cursor)
    except _RegistryUnreachable as exc:
        return {
            "status": "unreachable",
            "query": trimmed,
            "message": f"Could not reach the registry: {exc}",
            "results": [],
            "total": 0,
            "truncated": False,
        }
    except Exception as exc:  # noqa: BLE001 — the fetch seam fails as an ordinary message
        return {
            "status": "unreachable",
            "query": trimmed,
            "message": f"Could not reach the registry: {type(exc).__name__}: {exc}",
            "results": [],
            "total": 0,
            "truncated": False,
        }
    try:
        candidates = [_candidate(record) for record in records]
    except Exception as exc:  # noqa: BLE001 — a record that cannot be read is an error
        return {
            "status": "error",
            "query": trimmed,
            "message": f"The search failed: {type(exc).__name__}: {exc}",
            "results": [],
            "total": 0,
            "truncated": False,
        }
    shown = candidates[:MAX_SHOWN]
    result: Dict[str, Any] = {
        "status": "ok",
        "query": trimmed,
        "results": shown,
        "total": len(candidates),
        "truncated": truncated,
    }
    if not candidates:
        result["message"] = f"No server in the registry matches {trimmed!r}."
    elif truncated:
        result["message"] = (
            f"The registry holds more than the first {len(candidates)} match(es); "
            "the search stopped at the page limit."
        )
    return result


def _candidate(record: Dict[str, Any]) -> Dict[str, Any]:
    """One registry record becomes one candidate for the MCP-1 form."""
    raw_server = record.get("server")
    server = raw_server if isinstance(raw_server, dict) else {}
    name = str(server.get("name") or "—")
    version = str(server.get("version") or "—")
    description = str(server.get("description") or "")
    meta = record.get("_meta")
    official = meta.get(_OFFICIAL_META) if isinstance(meta, dict) else None
    status = str(official.get("status") or "unknown") if isinstance(official, dict) else "unknown"

    raw_repository = server.get("repository")
    repository = raw_repository if isinstance(raw_repository, dict) else {}
    maker = str(repository.get("url") or "") or _namespace_of(name)
    source = str(repository.get("source") or "") or "the official MCP registry"

    transport, command, env = _launch_form(server)
    add = f"codingagent mcp add {name}"
    if transport == "stdio" and command:
        add += f" {command}"
    elif transport in ("http", "sse", "ws") and command:
        add += f" --url {command}"
    return {
        "name": name,
        "description": description,
        "version": version,
        "status": status,
        "maker": maker,
        "source": source,
        "transport": transport,
        "command": command,
        "env": env,
        "add": add,
    }


def _namespace_of(name: str) -> str:
    """The maker behind a registry name: the namespace before the slash."""
    head, _, _ = name.partition("/")
    return head if head else "—"


def _launch_form(server: Dict[str, Any]) -> tuple[str, str, List[str]]:
    """The transport, the command and the required environment of a record.

    A package becomes a command: ``npx -y <identifier>`` for npm,
    ``uvx <identifier>`` for PyPI, the record's own ``runtimeHint`` when it
    carries one.  A remote record becomes its address.  A record with
    neither is listed without a command — the registry says nothing about
    how it runs.
    """
    env: List[str] = []
    packages = server.get("packages")
    if isinstance(packages, list) and packages:
        package = packages[0]
        if isinstance(package, dict):
            env = _required_env(package)
            identifier = str(package.get("identifier") or "")
            registry_type = str(package.get("registryType") or "")
            hint = str(package.get("runtimeHint") or "")
            launcher = hint or _DEFAULT_LAUNCHER.get(registry_type, "")
            arguments = _runtime_arguments(package)
            if identifier and launcher:
                parts = launcher.split() + arguments + [identifier]
                return "stdio", " ".join(parts), env
            if identifier:
                return "stdio", identifier, env
    remotes = server.get("remotes")
    if isinstance(remotes, list) and remotes:
        remote = remotes[0]
        if isinstance(remote, dict):
            url = str(remote.get("url") or "")
            remote_type = str(remote.get("type") or "")
            transport = _REMOTE_TRANSPORTS.get(remote_type, "http" if url else "unknown")
            if url:
                return transport, url, env
    return "unknown", "", env


def _required_env(package: Dict[str, Any]) -> List[str]:
    """The names of the environment variables the record marks required."""
    names: List[str] = []
    variables = package.get("environmentVariables")
    if isinstance(variables, list):
        for item in variables:
            if isinstance(item, dict) and item.get("isRequired"):
                name = str(item.get("name") or "")
                if name:
                    names.append(name)
    return names


def _runtime_arguments(package: Dict[str, Any]) -> List[str]:
    """The positional runtime arguments of a package, in order."""
    arguments: List[str] = []
    raw = package.get("runtimeArguments")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and str(item.get("type") or "") == "positional":
                value = str(item.get("value") or "")
                if value:
                    arguments.append(value)
    return arguments


__all__ = ["search_registry"]

"""MCP-2: paste or import a configuration.

The JSON that the makers of servers publish (``mcpServers``), or the
servers of Claude Code, Claude Desktop, OpenCode, VS Code and Cursor, can
be read here.  Comments and trailing commas are common in those files, so
the text is parsed as JSONC.  The other tools' files are read, never
changed.  A list of the servers found is returned; the user picks, and
nothing is taken over without the choice (``take_over`` writes only the
selected names).  Secret values in the text — a token-like environment
value, an authorization header, an auth token — go to the key store
(``key_store.protect``) and are replaced by their stored form; a value
that is already an environment reference (``${NAME}``) or a key-store
string is left alone.

Every candidate is a normalized CodingAgent server entry (see
``src.core.mcp.config``), so an imported server carries the same policy
keys, the same config-error fail-closed behaviour and the same permission
questions as a server added by hand.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from src.core.mcp.config import extract_mcp_servers
from src.core.security.key_store import DPAPI_PREFIX, protect as _protect

#: Environment variable names that carry a secret value.
_SECRET_ENV_KEY_RE = re.compile(
    r"(token|secret|password|credential|api[_-]?key|access[_-]?key|private[_-]?key)",
    re.IGNORECASE,
)
#: Header names that carry a secret value.
_SECRET_HEADER_KEY_RE = re.compile(
    r"(authorization|auth|token|secret|api[_-]?key|credential|x-api)",
    re.IGNORECASE,
)
#: Header values that start with a scheme and carry a token.
_SCHEME_VALUE_RE = re.compile(r"^(Bearer|Basic)\s+\S+", re.IGNORECASE)

#: Products whose config files this module knows how to read.
KNOWN_PRODUCTS = ("claude-code", "claude-desktop", "opencode", "vscode", "cursor")


# ── JSONC ────────────────────────────────────────────────────────────────────


def _strip_jsonc(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments and trailing commas, string-aware."""
    out: List[str] = []
    index = 0
    length = len(text)
    in_string = False
    while index < length:
        char = text[index]
        if in_string:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if text.startswith("//", index):
            end = text.find("\n", index)
            index = length if end < 0 else end
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = length if end < 0 else end + 2
            continue
        if char == ",":
            # A comma whose next non-blank character closes a list or an
            # object is trailing and is dropped; one inside a string was
            # already appended above, and a comma that would leave ``{,``
            # or ``[,`` is invalid JSON anyway and stays for the parser to
            # report.
            probe = index + 1
            while probe < length and text[probe] in " \t\r\n":
                probe += 1
            back = len(out) - 1
            while back >= 0 and out[back] in " \t\r\n":
                back -= 1
            previous = out[back] if back >= 0 else ""
            if (
                probe < length
                and text[probe] in "}]"
                and previous not in ("{", "[", ",", "")
            ):
                index += 1
                continue
            out.append(char)
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def parse_jsonc(text: str) -> Any:
    """Parse JSON that may carry comments and trailing commas.

    A text that is not valid JSON raises ``ValueError`` naming the line.
    """
    cleaned = _strip_jsonc(str(text or ""))
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"The text is not valid JSON (line {exc.lineno}, column "
            f"{exc.colno}): {exc.msg}"
        ) from exc


# ── discovery ────────────────────────────────────────────────────────────────


def _desktop_dir(home: Path) -> Path:
    if sys.platform == "win32":  # type: ignore[attr-defined]
        return home / "AppData" / "Roaming" / "Claude"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Claude"
    return home / ".config" / "Claude"


def discover_config_files(
    working_dir: Any, home: Any = None
) -> List[Tuple[str, Path]]:
    """The known config files that exist, as (product, path) pairs.

    Only existing files are returned; the caller reads them and never
    changes them.
    """
    wd = Path(str(working_dir)) if working_dir else Path.cwd()
    home_dir = Path(home) if home else Path.home()
    found: List[Tuple[str, Path]] = []
    seen: set = set()

    def add(product: str, path: Path) -> None:
        if path not in seen and path.is_file():
            seen.add(path)
            found.append((product, path))

    add("claude-code", wd / ".mcp.json")
    add("claude-code", home_dir / ".claude.json")
    add("claude-desktop", _desktop_dir(home_dir) / "claude_desktop_config.json")
    add("opencode", wd / "opencode.json")
    add("opencode", wd / ".opencode.json")
    add("opencode", home_dir / ".config" / "opencode" / "opencode.json")
    if sys.platform == "win32":  # type: ignore[attr-defined]
        add(
            "opencode",
            home_dir / "AppData" / "Roaming" / "opencode" / "opencode.json",
        )
    elif sys.platform == "darwin":
        add(
            "opencode",
            home_dir / "Library" / "Application Support" / "opencode" / "opencode.json",
        )
    add("vscode", wd / ".vscode" / "mcp.json")
    add("cursor", home_dir / ".cursor" / "mcp.json")
    return found


def _product_for_path(path: Path) -> str:
    name = path.name.lower()
    parent = path.parent.name.lower()
    if name == ".claude.json":
        return "claude-code"
    if name == ".mcp.json":
        return "claude-code"
    if name == "claude_desktop_config.json":
        return "claude-desktop"
    if name in ("opencode.json", ".opencode.json"):
        return "opencode"
    if parent == ".vscode":
        return "vscode"
    if parent == ".cursor":
        return "cursor"
    return "file"


# ── secret handling ──────────────────────────────────────────────────────────


def _needs_protection(key: str, value: Any) -> bool:
    """True when *value* looks like a secret that the key store should hold."""
    if not isinstance(value, str) or not value.strip():
        return False
    if value.startswith("${") or value.startswith(DPAPI_PREFIX):
        return False  # a reference or an already-protected value
    if _SCHEME_VALUE_RE.match(value):
        return True
    return bool(_SECRET_ENV_KEY_RE.search(key))


def protect_secrets(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a copy of *entry* whose secret values went to the key store.

    Environment values under a secret-like name, authorization-style header
    values and ``Bearer``/``Basic`` header values are replaced by
    ``key_store.protect`` of the value (on Windows a ``dpapi:`` string; on
    other systems the file is already readable only for its owner, and the
    value stays as it is).  A user name, an environment reference and an
    already-protected value are left alone.
    """
    out: Dict[str, Any] = dict(entry)
    raw_env = out.get("env")
    if isinstance(raw_env, Mapping):
        env: Dict[str, Any] = dict(raw_env)
        for key, value in env.items():
            if _needs_protection(str(key), value):
                env[key] = _protect(str(value))
        out["env"] = env
    raw_headers = out.get("headers")
    if isinstance(raw_headers, Mapping):
        headers: Dict[str, Any] = dict(raw_headers)
        for key, value in headers.items():
            if not isinstance(value, str) or not value.strip():
                continue
            if value.startswith("${") or value.startswith(DPAPI_PREFIX):
                continue
            if _SECRET_HEADER_KEY_RE.search(str(key)) or _SCHEME_VALUE_RE.match(value):
                headers[key] = _protect(value)
        out["headers"] = headers
    raw_auth = out.get("auth")
    if isinstance(raw_auth, Mapping):
        auth: Dict[str, Any] = dict(raw_auth)
        token = auth.get("token")
        if isinstance(token, str) and token.strip() and not token.startswith(
            ("${", DPAPI_PREFIX)
        ):
            auth["token"] = _protect(token)
        out["auth"] = auth
    return out


# ── shape adaptation ─────────────────────────────────────────────────────────


def _adapt_opencode_entry(name: str, value: Mapping[str, Any]) -> Dict[str, Any]:
    """One OpenCode ``mcp`` entry in the shape the normalizer understands."""
    entry: Dict[str, Any] = dict(value)
    entry.setdefault("name", str(name))
    command = entry.pop("command", None)
    if isinstance(command, (list, tuple)):
        entry["cmd"] = [str(item) for item in command]
        entry.pop("args", None)
    environment = entry.pop("environment", None)
    if isinstance(environment, Mapping):
        entry["env"] = dict(environment)
    kind = str(entry.pop("type", "") or "").strip().lower()
    if kind == "local":
        entry.setdefault("transport", "stdio")
    elif kind == "remote":
        entry.setdefault("transport", "http")
    return entry


def _adapt_mcp_mapping(document: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """An OpenCode-style ``mcp`` name mapping, without a ``servers`` key.

    Returns a ``{"mcpServers": {...}}`` document, or ``None`` when the
    section is not such a mapping.
    """
    section = document.get("mcp")
    if not isinstance(section, Mapping) or "servers" in section:
        return None
    adapted: Dict[str, Any] = {}
    for name, value in section.items():
        if isinstance(value, Mapping):
            adapted[str(name)] = _adapt_opencode_entry(str(name), value)
    if not adapted:
        return None
    return {"mcpServers": adapted}


def _path_matches(key: Any, wd: Path) -> bool:
    raw = str(key or "").strip()
    if not raw:
        return False
    try:
        return Path(raw) == wd or Path(raw).resolve() == wd.resolve()
    except (OSError, ValueError):
        return False


def _claude_json_parts(
    document: Mapping[str, Any], wd: Path
) -> List[Dict[str, Any]]:
    """The servers of a ``~/.claude.json``: global ones, then the project's."""
    entries: List[Dict[str, Any]] = []
    projects = document.get("projects")
    if isinstance(document.get("mcpServers"), Mapping):
        entries.extend(
            extract_mcp_servers(
                {"mcpServers": document["mcpServers"]},
                source="user",
                working_dir=wd,
            )
        )
    if isinstance(projects, Mapping):
        for key, value in projects.items():
            if isinstance(value, Mapping) and _path_matches(key, wd):
                project_servers = value.get("mcpServers")
                if isinstance(project_servers, Mapping):
                    entries.extend(
                        extract_mcp_servers(
                            {"mcpServers": project_servers},
                            source="workspace",
                            working_dir=wd,
                        )
                    )
    return entries


# ── candidates ───────────────────────────────────────────────────────────────


def _existing_names(working_dir: Any) -> set:
    try:
        from src.core.config_loader import get_mcp_servers

        servers = get_mcp_servers(working_dir=Path(str(working_dir)))
        return {
            str(server.get("name"))
            for server in servers
            if isinstance(server, dict) and server.get("name")
        }
    except Exception:  # noqa: BLE001 — a broken config must not hide the list
        return set()


def _candidates_from_document(
    document: Any,
    *,
    origin: str,
    origin_path: Optional[Path],
    wd: Path,
) -> List[Dict[str, Any]]:
    if not isinstance(document, Mapping):
        return []
    entries: List[Dict[str, Any]] = []
    is_claude_json = bool(origin_path and origin_path.name == ".claude.json")
    if is_claude_json:
        entries = _claude_json_parts(document, wd)
    else:
        adapted = _adapt_mcp_mapping(document)
        entries = extract_mcp_servers(
            adapted if adapted is not None else document,
            source="workspace",
            working_dir=wd,
        )
    candidates: List[Dict[str, Any]] = []
    for entry in entries:
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        candidates.append(
            {
                "name": name,
                "entry": entry,
                "origin": origin,
                "origin_path": str(origin_path) if origin_path else None,
                "already_configured": False,
            }
        )
    return candidates


def _candidates_from_file(
    wd: Path, path: Path, origin: Optional[str] = None
) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    product = origin or _product_for_path(path)
    return _candidates_from_document(
        parse_jsonc(text), origin=product, origin_path=path, wd=wd
    )


def import_candidates(
    working_dir: Any,
    *,
    text: Optional[str] = None,
    from_paths: Optional[Iterable[str]] = None,
    home: Any = None,
) -> List[Dict[str, Any]]:
    """The servers that can be imported, as candidates for the user's choice.

    With *text*, the pasted JSON is read; with *from_paths*, those files are
    read; with neither, the known config files are discovered.  Every
    candidate carries its normalized entry (secret values already protected),
    its origin, and whether a server of that name is already configured.
    """
    wd = Path(str(working_dir)) if working_dir else Path.cwd()
    candidates: List[Dict[str, Any]] = []
    if text:
        candidates.extend(
            _candidates_from_document(
                parse_jsonc(text), origin="pasted", origin_path=None, wd=wd
            )
        )
    for raw_path in from_paths or ():
        candidates.extend(_candidates_from_file(wd, Path(str(raw_path))))
    if not text and not from_paths:
        for product, path in discover_config_files(wd, home=home):
            candidates.extend(_candidates_from_file(wd, path, origin=product))

    existing = _existing_names(wd)
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for candidate in candidates:
        name = candidate["name"]
        if name in seen:
            continue
        seen.add(name)
        candidate["entry"] = protect_secrets(candidate["entry"])
        candidate["already_configured"] = name in existing
        out.append(candidate)
    return out


# ── taking over ──────────────────────────────────────────────────────────────


def take_over(
    candidates: Iterable[Mapping[str, Any]],
    selected: Iterable[str],
    *,
    scope: Optional[str] = None,
    workdir: Any = None,
) -> Dict[str, Any]:
    """Write only the selected candidates; return what happened.

    An empty selection writes nothing — no server is taken over without the
    user's choice.  A selected name that is not a candidate is reported as
    unknown and written nowhere.
    """
    from src.core.config_loader import upsert_mcp_server

    by_name: Dict[str, Mapping[str, Any]] = {}
    for candidate in candidates:
        name = str(candidate.get("name") or "")
        if name:
            by_name.setdefault(name, candidate)

    taken: List[str] = []
    unknown: List[str] = []
    paths: Dict[str, str] = {}
    seen: set = set()
    for raw in selected or ():
        name = str(raw or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        chosen = by_name.get(name)
        if chosen is None:
            unknown.append(name)
            continue
        entry = dict(chosen.get("entry") or {})
        chosen_scope = scope or str(entry.get("scope") or "workspace")
        if chosen_scope not in ("user", "workspace"):
            chosen_scope = "workspace"
        entry["scope"] = chosen_scope
        path = upsert_mcp_server(name, entry, scope=chosen_scope, workdir=workdir)
        taken.append(name)
        paths[name] = str(path)
    return {"taken_over": taken, "unknown": unknown, "paths": paths}


__all__ = [
    "KNOWN_PRODUCTS",
    "discover_config_files",
    "import_candidates",
    "parse_jsonc",
    "protect_secrets",
    "take_over",
]

"""What a trusted project may start: only what the user has seen (FE30-1).

``.mcp.json``, the settings in ``.codingAgent`` and its plugins lie in the project, where a run can write.
Trust in a project was trust in whatever stood there at the next start, so one written file was a command
outside the sandbox.  Now the first trusted start notes what is there, outside the project; what is new or
different later stays off until the user approves it.  What the user adds with a command or in the window is
approved by that.  Settings that start nothing and widen nothing are never asked about.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

HOW = "To allow it: codingagent mcp approve, or /mcp approve"

_PLUGINS = (".codingagent/plugins", ".codingAgent/plugins")
_LOCK = threading.RLock()
_BESIDE_THE_POINT = frozenset({"source", "enabled", "config_error"})
_told: set[tuple[str, str]] = set()


def _store() -> Path:
    from src.core.paths import get_data_dir

    return get_data_dir() / "approved_project_settings.json"


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _root(workdir: Any) -> Path:
    return Path(workdir if workdir is not None else ".").resolve()


def _server_digest(server: Mapping[str, Any]) -> str:
    return _digest({key: value for key, value in server.items() if key not in _BESIDE_THE_POINT})


def _settings_digest(path: Path) -> str:
    """The settings of a file that start something or widen a right; "" when it has none."""
    from src.core.config_loader import UNTRUSTED_WORKSPACE_KEYS

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if isinstance(data, list):  # a list of model servers
        return _digest(data)
    if not isinstance(data, dict):
        return ""
    found = {key: value for key, value in data.items() if key in UNTRUSTED_WORKSPACE_KEYS and key not in ("mcp", "mcpServers")}
    return _digest(found) if found else ""


def _plugin_digest(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _name(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _found(root: Path) -> Dict[str, str]:
    """Everything in the project that needs an approval, as it is now."""
    from src.core.config_loader import get_mcp_servers, resolve_project_config_paths

    now: Dict[str, str] = {}
    for path in resolve_project_config_paths(root, include_bundled=False, include_user=False, include_legacy=True):
        if path.is_file() and (digest := _settings_digest(path)):
            now[f"settings {_name(root, path)}"] = digest
    for folder in _PLUGINS:
        for path in sorted((root / folder).glob("*.py")):
            now[f"plugin {_name(root, path)}"] = _plugin_digest(path)
    for server in get_mcp_servers(root):
        if server.get("source") == "workspace":
            now[f"server {server.get('name')}"] = _server_digest(server)
    return now


def _read() -> Dict[str, Dict[str, str]]:
    path = _store()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        # Not readable is not "never seen": that would approve everything.
        raise ValueError(f"{path} cannot be read")
    return {str(key): value for key, value in data.items() if isinstance(value, dict)}


def _write(data: Dict[str, Dict[str, str]]) -> None:
    from src.core.io_utils import atomic_write_json

    path = _store()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {root: items for root, items in data.items() if Path(root).is_dir()}  # deleted projects are forgotten
    atomic_write_json(path, data, mode=0o600)


def _seen(root: Path) -> Dict[str, str]:
    """What the user has seen; at the first trusted start that is what is there."""
    known = _read()
    if str(root) not in known:
        known[str(root)] = _found(root)
        _write(known)
    return known[str(root)]


def _allowed(root: Path, item: str, digest: str) -> bool:
    if not digest:
        return True
    with _LOCK:
        try:
            allowed = _seen(root).get(item) == digest
        except (OSError, ValueError) as exc:
            logger.warning("project settings are not applied: %s", exc)
            return False
    if not allowed and (str(root), item + digest) not in _told:
        _told.add((str(root), item + digest))
        logger.warning("%s of this project is new or was changed, and is off. %s", item, HOW)
    return allowed


def settings_allowed(path: Path, workdir: Any) -> bool:
    root = _root(workdir)
    return _allowed(root, f"settings {_name(root, Path(path))}", _settings_digest(Path(path)))


def plugin_allowed(path: Path, workdir: Any) -> bool:
    """A plugin of the two folders that are found alone; another folder was named by the user at this start."""
    root = _root(workdir)
    if not any(Path(path).resolve().is_relative_to(root / folder) for folder in _PLUGINS):
        return True
    return _allowed(root, f"plugin {_name(root, Path(path))}", _plugin_digest(Path(path)))


def server_allowed(server: Mapping[str, Any], workdir: Any) -> bool:
    return _allowed(_root(workdir), f"server {server.get('name')}", _server_digest(server))


def note_first_start(workdir: Any) -> None:
    """At a trusted start: a project that was never seen is noted as it is, also when it has nothing yet."""
    with _LOCK:
        try:
            _seen(_root(workdir))
        except (OSError, ValueError) as exc:
            logger.warning("project settings cannot be noted: %s", exc)


def waiting(workdir: Any) -> List[str]:
    """What is off because the user has not seen it, such as ``server x``."""
    root = _root(workdir)
    with _LOCK:
        known = _read().get(str(root))
    if known is None:
        return []
    return [item for item, digest in _found(root).items() if known.get(item) != digest]


def waiting_in_words(workdir: Any) -> List[str]:
    """The same with what a yes would start or change."""
    from src.core.config_loader import UNTRUSTED_WORKSPACE_KEYS, get_mcp_servers
    from src.core.security.redaction import redact_secrets

    root = _root(workdir)
    servers = {f"server {server.get('name')}": server for server in get_mcp_servers(root)}
    lines = []
    for item in waiting(root):
        kind, _, name = item.partition(" ")
        if kind == "server":
            command = servers[item].get("cmd") or servers[item].get("command") or servers[item].get("url") or ""
            detail = "starts " + (" ".join(map(str, command)) if isinstance(command, (list, tuple)) else str(command))
        elif kind == "settings":
            data = json.loads((root / name).read_text(encoding="utf-8"))
            detail = "sets " + ", ".join(sorted(set(data) & UNTRUSTED_WORKSPACE_KEYS)) if isinstance(data, dict) else "sets model servers"
        else:
            detail = "runs as a part of CodingAgent"
        lines.append(f"{item}: {redact_secrets(detail)}")
    return lines


def approve(workdir: Any, only: Optional[str] = None) -> List[str]:
    """The user has seen it: allow all that waits, or the one item *only*."""
    root = _root(workdir)
    with _LOCK:
        known = _read()
        mine = known.setdefault(str(root), {})
        now = _found(root)
        new = [item for item, digest in now.items() if mine.get(item) != digest and only in (None, item)]
        mine.update({item: now[item] for item in new})
        _write(known)
    return new


__all__ = ["HOW", "approve", "note_first_start", "plugin_allowed", "server_allowed", "settings_allowed", "waiting", "waiting_in_words"]

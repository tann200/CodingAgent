"""Find a model server on this computer when the chosen one does not answer (TUI-25).

Only this computer is asked, at the ports in ``src/config/local_servers.json``, and no key is sent.
A server is used without a question only when it is the only one, or the only one with the wanted model.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

logger = logging.getLogger(__name__)

_CONFIG = Path(__file__).resolve().parents[2] / "config" / "local_servers.json"
_TIMEOUT_S = 1.5


@dataclass(frozen=True)
class FoundServer:
    base_url: str
    provider: str  # the key of a known server program, or empty
    models: tuple[str, ...]
    size: int = 0


def _config() -> dict[str, Any]:
    try:
        data = json.loads(_CONFIG.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        logger.warning("find_server: %s cannot be read: %s", _CONFIG.name, type(exc).__name__)
        return {}


def _fetch(url: str) -> Any:
    import requests

    with requests.Session() as session:
        session.trust_env = False  # a proxy has nothing to do with this computer
        answer = session.get(url, timeout=_TIMEOUT_S, allow_redirects=False)
        return answer.json() if answer.status_code == 200 else None


def _ask(port: int, owners: dict[str, str], fetch: Callable[[str], Any]) -> FoundServer | None:
    from src.core.inference.model_discovery import sanitize_model_ids
    from src.core.inference.server_context import size_from_row

    base = f"http://127.0.0.1:{port}/v1"
    try:
        body = fetch(f"{base}/models")
        rows = [row for row in (body.get("data") if isinstance(body, dict) else None) or [] if isinstance(row, dict)]
        models = sanitize_model_ids([str(row.get("id") or "") for row in rows])
    except Exception as exc:  # nothing there, or something else than a model server
        logger.debug("find_server: port %d: %s", port, type(exc).__name__)
        return None
    if not models:
        return None
    owner = str(rows[0].get("owned_by") or "").strip().lower()
    return FoundServer(base, owners.get(owner, ""), tuple(models), size_from_row(rows[0]))


def find_servers(fetch: Callable[[str], Any] = _fetch) -> list[FoundServer]:
    config = _config()
    ports = [port for port in config.get("ports") or [] if isinstance(port, int) and 0 < port < 65536]
    owners = {str(k).lower(): str(v) for k, v in (config.get("owners") or {}).items()}
    if not ports:
        return []
    with ThreadPoolExecutor(max_workers=len(ports)) as pool:
        return [found for found in pool.map(lambda port: _ask(port, owners, fetch), ports) if found]


def the_one(servers: Iterable[FoundServer], model: str) -> FoundServer | None:
    """The server to use without a question, or ``None`` when the user has to choose."""
    servers = list(servers)
    wanted = model.strip().lower()
    with_it = [server for server in servers if wanted and wanted in (name.lower() for name in server.models)]
    for some in (with_it, servers):
        if len(some) == 1:
            return some[0]
    return None


def model_on(server: FoundServer, wanted: str) -> str:
    """The wanted model; else the only one; else nothing, and the user chooses."""
    same = [name for name in server.models if name.lower() == wanted.strip().lower()]
    return same[0] if same else server.models[0] if len(server.models) == 1 else ""


__all__ = ["FoundServer", "find_servers", "model_on", "the_one"]

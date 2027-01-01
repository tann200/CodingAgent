"""The ticketing plugin's tool surface (AU-1 skeleton).

``ticket_status`` reads the workspace todo ledger read-only: totals,
open/done counts, and per-ticket ids.  The schema/repair migration
(AU-2), the ``todo_tools`` import seam (AU-3), and the driver migration
(AU-4) build on this surface.

The ledger path is resolved without creating directories — a read-only
tool stays read-only (``agent_context_path`` mkdirs; the skeleton
duplicates the default ``.codingAgent`` convention instead).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.tools import PermissionKind, tool

_DESCRIPTION_SNIPPET = 80


def _ledger_path(workdir: str) -> Optional[Path]:
    """The first existing todo-ledger path for *workdir*, else None."""
    wd = Path(workdir)
    for candidate in (wd / ".codingAgent" / "todo.json",
                      wd / ".codingagent" / "todo.json"):
        if candidate.is_file():
            return candidate
    return None


@tool(
    tags=["planning"],
    permission_kind=PermissionKind.READ_FILE,
    description=(
        "ticket_status(workdir) -> Read the workspace todo ledger "
        "read-only: total, open and done counts, and per-ticket ids with "
        "a description snippet.  No writes, no directory creation."
    ),
)
def ticket_status(workdir: str) -> Dict[str, Any]:
    path = _ledger_path(workdir)
    if path is None:
        return {"status": "ok", "total": 0, "open": 0, "done": 0,
                "tickets": []}
    try:
        ledger: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    if not isinstance(ledger, list):
        return {"status": "error", "error": "ledger is not a list"}
    tickets: List[Dict[str, Any]] = []
    done = 0
    for entry in ledger:
        if isinstance(entry, dict):
            description = str(entry.get("description", ""))
            is_done = bool(entry.get("done", False))
            ticket_id = entry.get("id")
        else:
            description = str(entry)
            is_done = False
            ticket_id = None
        if is_done:
            done += 1
        tickets.append({
            "id": ticket_id,
            "description": description[:_DESCRIPTION_SNIPPET],
            "done": is_done,
        })
    total = len(tickets)
    return {
        "status": "ok",
        "total": total,
        "open": total - done,
        "done": done,
        "tickets": tickets,
    }

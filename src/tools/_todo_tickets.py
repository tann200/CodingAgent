"""Ticket schema helpers for ``manage_todo`` (long-horizon autonomy, Phase A).

A TODO step may be a plain description string (legacy) or a ticket dict with
acceptance criteria and verification metadata::

    {
        "description": "Implement token refresh",          # required
        "acceptance_criteria": ["refresh happens at T-60s"],
        "verify": ["python -m pytest tests/unit -q"],       # commands
        "deliverables": ["src/auth/refresh.py"],
        "assumptions": ["clock is monotonic"],
        "research_mode": "repo",                            # repo | web | offline
    }

The local artifacts (``todo.json`` + ``TODO.md``) stay canonical. The
``TicketBackend`` protocol is a thin, offline-only interchange seam for
exporting tickets to external trackers (e.g. Jira); no network calls happen
here and nothing in the agent loop depends on a backend being present.

AU-2 moved the ticket schema/normalization and the lenient-parse/repair to
the plugin (``src.plugins.ticketing.schema`` / ``.repair``); this module
keeps the goal sidecar, the strict ledger read, the markdown renderer, the
Jira payload/backend seam, and a deprecating shim for the moved names.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    List,
    Optional,
    Protocol,
    Tuple,
    runtime_checkable,
)

from src.plugins.ticketing import repair as _plugin_repair
from src.plugins.ticketing import schema as _plugin_schema

if TYPE_CHECKING:
    # Static type surface for the AU-2 shim: mypy resolves the moved names
    # to their real plugin signatures instead of falling through to the
    # PEP 562 ``__getattr__`` below (which types them as bare ``Any`` and
    # degrades at the call sites).  This block does not execute at runtime;
    # every import of a moved name goes through ``__getattr__``, which
    # resolves it against the plugin and warns.
    from src.plugins.ticketing.repair import (  # noqa: F401
        parse_lenient_ticket_json as _parse_lenient_ticket_json,
        repair_corrupted_ticket as _repair_corrupted_ticket,
    )
    from src.plugins.ticketing.schema import (  # noqa: F401
        VALID_RESEARCH_MODES,
        assign_ticket_ids,
        normalize_ticket_step,
        validate_ticket_schema,
    )

GOAL_FILENAME = "todo_goal.txt"


def read_goal_sidecar(ctx_dir: Any) -> Optional[str]:
    """Read the persisted goal from the sidecar file (None if absent/empty)."""
    try:
        p = Path(ctx_dir) / GOAL_FILENAME
        if p.exists():
            text = p.read_text(encoding="utf-8").strip()
            return text or None
    except OSError:
        pass
    return None


def write_goal_sidecar(ctx_dir: Any, goal: str) -> None:
    """Atomically persist the goal so later re-saves keep rendering it."""
    import os
    import tempfile

    base = Path(ctx_dir)
    fd, tmp = tempfile.mkstemp(dir=str(base), prefix=".goal.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(goal)
        os.replace(tmp, base / GOAL_FILENAME)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

# FU23-M8: strict-read statuses for the durable todo artifact. Unattended
# drivers rely on the exit-code contract, so "cannot tell" must never be
# collapsed into "nothing to do".
TODO_ARTIFACT_OK = "ok"
TODO_ARTIFACT_MISSING = "missing"
TODO_ARTIFACT_UNREADABLE = "unreadable"
TODO_ARTIFACT_CORRUPT = "corrupt"


def load_todo_json_strict(workdir: str) -> tuple:
    """Strict read of the durable todo artifact; never collapses failures.

    Returns ``(steps, status, detail)``. ``steps`` is the parsed list only
    when ``status == TODO_ARTIFACT_OK``; otherwise ``steps`` is ``None`` and
    ``status`` is one of :data:`TODO_ARTIFACT_MISSING`,
    :data:`TODO_ARTIFACT_UNREADABLE`, :data:`TODO_ARTIFACT_CORRUPT`, with a
    human-readable ``detail``.

    Unlike ``todo_tools._load_todo_json`` (which best-effort falls back to
    ``[]`` for interactive use), every failure is reported: a vanished or
    corrupt artifact must not masquerade as an empty/completed todo list in
    automation contracts such as ``codingagent ticket-loop``.

    Reads under the same advisory lock as writes; on lock timeout a
    best-effort unlocked read is attempted (matching ``_load_todo_json``),
    but read/parse failures are surfaced, never swallowed.
    """
    # Lazy imports: todo_tools imports this module at module level, and the
    # lock helper keeps file_lock off this module's import graph.
    from src.tools.file_lock import FileLock
    from src.tools.todo_tools import _lock_path, _todo_json_path

    path = _todo_json_path(workdir)
    lock_path = _lock_path(workdir)

    def _read() -> tuple:
        if not path.exists():
            return None, TODO_ARTIFACT_MISSING, f"todo artifact not found: {path}"
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            return None, TODO_ARTIFACT_UNREADABLE, f"todo artifact unreadable: {exc}"
        try:
            data = json.loads(text)
        except ValueError as exc:
            return (
                None,
                TODO_ARTIFACT_CORRUPT,
                f"todo artifact is not valid JSON/UTF-8: {exc}",
            )
        if not isinstance(data, list):
            return (
                None,
                TODO_ARTIFACT_CORRUPT,
                f"todo artifact is not a JSON list: {path}",
            )
        return data, TODO_ARTIFACT_OK, ""

    try:
        with FileLock(lock_path, timeout=2.0):
            return _read()
    except (TimeoutError, OSError):
        # Lock contention (or lock-file trouble): best-effort unlocked read
        # (same fallback shape as _load_todo_json); any failure below is
        # reported, not swallowed.
        return _read()


STATUS_ICONS: Dict[str, str] = {
    "pending": "[ ]",
    "in_progress": "[~]",
    "blocked": "[!]",
    "done": "[x]",
    "verified": "[✓]",
}

# AU-2: the ticket schema/normalization and the lenient parse/repair moved
# to the plugin (``src.plugins.ticketing.schema`` / ``.repair``).  This
# module keeps a deprecating shim so existing importers keep working; new
# code imports the plugin surface directly, and AU-3 rewires ``todo_tools``
# onto the optional plugin seam.  The plugin imports sit at the top of the
# module on purpose: the static import edge is what keeps the plugin
# modules reachable in tests/unit/test_dead_code.py's static graph.
_SHIMMED: Dict[str, Tuple[Any, str]] = {
    "VALID_RESEARCH_MODES": (_plugin_schema, "VALID_RESEARCH_MODES"),
    "assign_ticket_ids": (_plugin_schema, "assign_ticket_ids"),
    "normalize_ticket_step": (_plugin_schema, "normalize_ticket_step"),
    "validate_ticket_schema": (_plugin_schema, "validate_ticket_schema"),
    "_parse_lenient_ticket_json": (_plugin_repair, "parse_lenient_ticket_json"),
    "_repair_corrupted_ticket": (_plugin_repair, "repair_corrupted_ticket"),
}


def __getattr__(name: str) -> Any:
    """AU-2 deprecation shim: resolve moved names against the plugin."""
    entry = _SHIMMED.get(name)
    if entry is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attr = entry
    warnings.warn(
        f"{__name__}.{name} moved to {module.__name__}.{attr} (AU-2); "
        "import from the plugin surface instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    return getattr(module, attr)


# AU-3: the optional import seam.  The ticketing plugin ships in-tree, so
# the import alone never fails — "without the plugin" is the config-level
# ``plugin_tools`` concept (the same key ``build_registry`` loads plugins
# through, so one config decides both).  Enabled: the plugin's full
# schema.  Not enabled (or an unreadable config — fail closed): the
# plain-string-only mode; plain descriptions work, ticket dicts error with
# guidance.  The seam lives here rather than in ``todo_tools`` because that
# module sits at its 815-LOC ratchet cap (test_module_sizes.py);
# ``todo_tools`` swaps its two schema imports for these names line-for-line.
_TICKETING_PLUGIN_ENTRY = "src.plugins.ticketing"


def ticket_schema_module() -> Any:
    """Return the plugin ticket-schema module, or ``None`` for plain mode.

    ``None`` selects plain-string-only mode.  The plugin import sits at
    function level on purpose: a broken or absent plugin degrades to plain
    mode instead of raising inside ``manage_todo``.  At call time the
    public ``src.tools`` surface is fully initialised, so the plugin's own
    ``from src.tools import ...`` cannot deadlock the import.
    """
    try:
        from src.core.config_loader import get as _cfg_get

        configured = _cfg_get("plugin_tools") or []
    except Exception:
        return None
    names = {
        entry if isinstance(entry, str) else getattr(entry, "__name__", "")
        for entry in configured
    }
    enabled = any(
        name == _TICKETING_PLUGIN_ENTRY
        or name.startswith(_TICKETING_PLUGIN_ENTRY + ".")
        for name in names
    )
    if not enabled:
        return None
    try:
        from src.plugins.ticketing import schema as _plugin_schema_mod

        return _plugin_schema_mod
    except ImportError:
        return None


def normalize_todo_step(
    raw: Any, index: int
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Normalize one step in the active mode (the AU-3 seam).

    With the plugin enabled: the plugin's full schema
    (``normalize_ticket_step``, including its lenient double-encoded
    parse).  Without it: plain strings normalize as ``{"description",
    "done"}`` — a JSON-looking string stays verbatim, because the
    plugin's repair vocabulary is what parses it — and ticket dicts error
    with guidance toward the ``plugin_tools`` config.
    """
    schema = ticket_schema_module()
    if schema is not None:
        return schema.normalize_ticket_step(raw, index)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None, f"steps[{index}] is empty"
        return {"description": text, "done": False}, None
    if isinstance(raw, dict):
        return None, (
            f"steps[{index}] is a ticket dict; ticket dicts require the "
            "ticketing plugin; add \"src.plugins.ticketing\" to the "
            "\"plugin_tools\" config key"
        )
    return None, f"steps[{index}] must be a string, got {type(raw).__name__}"


def assign_todo_ids(steps: List[Dict[str, Any]]) -> None:
    """Assign stable ``T-###`` ids in place, in both modes (AU-3 seam).

    Delegates to the plugin when enabled; otherwise mirrors the plugin's
    1-based assignment so the ledger shape is identical across modes.
    """
    schema = ticket_schema_module()
    if schema is not None:
        schema.assign_ticket_ids(steps)
        return
    for i, step in enumerate(steps):
        if not step.get("ticket_id"):
            step["ticket_id"] = f"T-{i + 1:03d}"


def read_todo(workdir: str) -> List[Dict[str, Any]]:
    """Public best-effort read of the durable todo artifact (AU-4).

    Returns the parsed step list, or ``[]`` when the artifact is missing,
    unreadable, or corrupt (the interactive best-effort contract — the
    public face of ``todo_tools._load_todo_json``).  The unattended
    contract is the strict read: :func:`load_todo_json_strict`, which
    never collapses a failure into an empty list.  This public name
    replaces the private ``_load_todo_json`` import in the ticketing
    driver; it lives here (not in ``todo_tools``) because that module
    sits at its 815-LOC ratchet cap.
    """
    from src.tools.todo_tools import _load_todo_json

    return _load_todo_json(workdir)


def ticketing_plugin_enabled() -> bool:
    """True when the ticketing plugin is enabled via ``plugin_tools``.

    AU-4 gate predicate for the ``ticket-loop`` subcommand: the same
    config-level check the AU-3 seam uses, named for the caller.
    """
    return ticket_schema_module() is not None


def _render_step_subfields(step: Dict[str, Any]) -> List[str]:
    """Render indented sub-bullets for ticket metadata (empty for plain steps)."""
    sub: List[str] = []
    criteria = step.get("acceptance_criteria") or []
    verify = step.get("verify") or []
    deliverables = step.get("deliverables") or []
    assumptions = step.get("assumptions") or []
    mode = step.get("research_mode")

    if criteria:
        sub.append("  - Acceptance criteria:")
        sub.extend(f"    - [ ] {c}" for c in criteria)
    if verify:
        sub.append("  - Verify: " + "; ".join(f"`{v}`" for v in verify))
    if deliverables:
        sub.append("  - Deliverables: " + ", ".join(deliverables))
    if assumptions:
        sub.append("  - Assumptions: " + "; ".join(assumptions))
    if mode:
        sub.append(f"  - Research mode: {mode}")
    ev = step.get("evidence")
    if ev:
        sub.append(f"  - Evidence: {ev}")
    return sub


def render_todo_markdown(steps: List[Dict[str, Any]], goal: Optional[str] = None) -> List[str]:
    """Render TODO lines for ``todo.json`` steps.

    The top-level step line format is byte-compatible with the legacy renderer:
    ``- {icon} **Step {n}:** {desc} *({suffix})*``. Ticket metadata renders as
    indented sub-bullets so plain steps produce identical output as before.
    """
    lines = ["# Agent TODO\n"]
    if goal and str(goal).strip():
        lines.append(f"Goal: {str(goal).strip()}\n")
    for i, step in enumerate(steps):
        status = step.get("status", "done" if step.get("done", False) else "pending")
        checkbox = STATUS_ICONS.get(status, "[ ]")
        desc = step.get("description", f"Step {i + 1}")
        deps = step.get("depends_on", [])
        blocked_reason = step.get("blocked_reason")

        suffix_parts: List[str] = []
        if deps:
            dep_names = [f"Step {d + 1}" for d in deps]
            suffix_parts.append(f"depends on: {', '.join(dep_names)}")
        if blocked_reason:
            suffix_parts.append(f"blocked: {blocked_reason}")
        suffix = f" *({', '.join(suffix_parts)})*" if suffix_parts else ""

        lines.append(f"- {checkbox} **Step {i + 1}:** {desc}{suffix}")
        lines.extend(_render_step_subfields(step))
    return lines


def to_jira_payload(
    step: Dict[str, Any],
    index: int,
    project_key: str = "AGENT",
) -> Dict[str, Any]:
    """Map one ticket to a Jira-Cloud create-issue payload (offline, pure data).

    No network I/O happens here; callers push the payload through a
    ``TicketBackend`` when an operator has configured tracker sync.
    """
    tid = step.get("ticket_id") or f"T-{index + 1:03d}"
    desc = step.get("description", f"Step {index + 1}")

    body: List[str] = [f"Ticket {tid}", "", desc, ""]
    criteria = step.get("acceptance_criteria") or []
    if criteria:
        body.append("Acceptance criteria:")
        body.extend(f"[ ] {c}" for c in criteria)
        body.append("")
    verify = step.get("verify") or []
    if verify:
        body.append("Verification commands:")
        body.extend(f"- {v}" for v in verify)
        body.append("")
    deliverables = step.get("deliverables") or []
    if deliverables:
        body.append("Deliverables:")
        body.extend(f"- {d}" for d in deliverables)
        body.append("")
    assumptions = step.get("assumptions") or []
    if assumptions:
        body.append("Assumptions:")
        body.extend(f"- {a}" for a in assumptions)
        body.append("")
    mode = step.get("research_mode")
    if mode:
        body.append(f"Research mode: {mode}")

    labels = [f"research:{mode}"] if mode else []
    labels.append(f"ticket:{tid}")

    summary = f"[{tid}] {desc}"
    return {
        "fields": {
            "project": {"key": project_key},
            "summary": summary[:255],
            "description": "\n".join(body).strip(),
            "issuetype": {"name": "Task"},
            "labels": labels,
        }
    }


@runtime_checkable
class TicketBackend(Protocol):
    """Offline interchange seam for external ticket trackers.

    Implementations (e.g. a Jira adapter) translate payloads to the tracker's
    API and are invoked only by operator-driven sync, never inside the agent
    loop. The local todo.json/TODO.md artifacts remain canonical.
    """

    def export_ticket(self, payload: Dict[str, Any]) -> str:
        """Export one payload; return the remote key/URL or a local echo id."""
        ...

    def fetch_tickets(self) -> List[Dict[str, Any]]:
        """Return tickets from the tracker as normalized step dicts (offline)."""
        ...


class OfflineTicketBackend:
    """Default no-op backend: records exports in memory for inspection/tests.

    Never performs network calls. Satisfies :class:`TicketBackend`.
    """

    def __init__(self) -> None:
        self.exported: List[Dict[str, Any]] = []

    def export_ticket(self, payload: Dict[str, Any]) -> str:
        self.exported.append(payload)
        fields = payload.get("fields", {}) if isinstance(payload, dict) else {}
        return f"offline:{fields.get('summary', 'ticket')}"

    def fetch_tickets(self) -> List[Dict[str, Any]]:
        return []

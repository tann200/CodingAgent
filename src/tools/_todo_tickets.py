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
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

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

VALID_RESEARCH_MODES = ("repo", "web", "offline")

_TICKET_LIST_FIELDS = ("acceptance_criteria", "verify", "deliverables", "assumptions")

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x20]+")
_MULTI_SPACE_RE = re.compile(r" {2,}")


def _repair_corrupted_ticket(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Undo raw-control-char corruption in a leniently parsed ticket dict.

    Degenerate local-model tool-call generation splits the payload across
    lines and injects raw CR/LF even mid-key (``acceptance\\r_criteria``)
    and mid-token (``fib\\r.py``). Keys lose embedded control chars; string
    values have CR/LF removed and repeated spaces collapsed, rejoining the
    token-split lines. Only called when strict parsing failed, so
    well-formed JSON (including escaped newlines) is never touched.
    """

    def repair(value: Any) -> Any:
        if isinstance(value, str):
            joined = value.replace("\r", "").replace("\n", "")
            return _MULTI_SPACE_RE.sub(" ", joined).strip()
        if isinstance(value, list):
            return [repair(v) for v in value]
        if isinstance(value, dict):
            return {_CONTROL_CHARS_RE.sub("", k): repair(v) for k, v in value.items()}
        return value

    return repair(parsed)


def _parse_lenient_ticket_json(text: str) -> Optional[Dict[str, Any]]:
    """Parse ticket JSON that is only invalid because of raw control chars.

    Strict ``json.loads`` rejects literal CR/LF inside strings; small models
    emit exactly that. Retry with ``strict=False`` (which tolerates them)
    and repair keys/values. Returns a repaired dict, or None when the text
    is not recoverable (still invalid leniently, or not a JSON object).
    """
    try:
        parsed = json.loads(text, strict=False)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    return _repair_corrupted_ticket(parsed)


def normalize_ticket_step(raw: Any, index: int) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Normalize one raw step (str or ticket dict) into canonical ticket form.

    Returns ``(step_dict, None)`` on success or ``(None, error_message)``.
    Unknown dict keys are ignored; existing ``ticket_id`` values are preserved
    so IDs stay stable across re-saves.
    """
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None, f"steps[{index}] is empty"
        # Small local models sometimes double-encode a ticket as a JSON
        # string instead of an object. Parse it rather than storing the
        # serialized form as a plain description (which would silently drop
        # acceptance_criteria/verify and starve the ticket loop's allowlist).
        if text.startswith("{"):
            try:
                parsed: Optional[Dict[str, Any]] = json.loads(text)
            except ValueError:
                parsed = _parse_lenient_ticket_json(text)
            if isinstance(parsed, dict):
                return normalize_ticket_step(parsed, index)
        return {"description": text, "done": False}, None

    if not isinstance(raw, dict):
        return None, f"steps[{index}] must be a string or a ticket dict, got {type(raw).__name__}"

    desc = raw.get("description")
    if not isinstance(desc, str) or not desc.strip():
        return None, f"steps[{index}].description is required and must be a non-empty string"

    step: Dict[str, Any] = {"description": desc.strip(), "done": False}

    tid = raw.get("ticket_id")
    if isinstance(tid, str) and tid.strip():
        step["ticket_id"] = tid.strip()

    for field in _TICKET_LIST_FIELDS:
        value = raw.get(field)
        if value is None:
            continue
        if not isinstance(value, (list, tuple)):
            return None, f"steps[{index}].{field} must be a list of strings"
        cleaned = [str(v).strip() for v in value if str(v).strip()]
        if cleaned:
            step[field] = cleaned

    mode = raw.get("research_mode")
    if mode is not None:
        if not isinstance(mode, str) or mode.strip().lower() not in VALID_RESEARCH_MODES:
            return None, (
                f"steps[{index}].research_mode must be one of "
                f"{', '.join(VALID_RESEARCH_MODES)}"
            )
        step["research_mode"] = mode.strip().lower()

    return step, None


def assign_ticket_ids(steps: List[Dict[str, Any]]) -> None:
    """Assign stable ``T-###`` ids in place to steps that lack one (1-based)."""
    for i, step in enumerate(steps):
        if not step.get("ticket_id"):
            step["ticket_id"] = f"T-{i + 1:03d}"


def validate_ticket_schema(steps: List[Dict[str, Any]]) -> List[str]:
    """Structural validation for unattended ticket plans (fail-closed).

    Returns a list of human-readable violation messages (empty when valid).
    Every step must be a full ticket dict: non-empty ``description``,
    non-empty ``acceptance_criteria`` and non-empty ``verify`` lists of
    non-empty strings. ``verify`` commands are canonicalized through the
    shared exact-match shell path; anything that cannot become an exact
    allowlist entry is a violation. Plain-string steps (flattened tickets)
    are always violations.
    """
    from src.tools.command_approval import canonicalize_shell_command

    errors: List[str] = []
    for i, step in enumerate(steps):
        label = f"steps[{i}]"
        if not isinstance(step, dict):
            errors.append(f"{label} is a {type(step).__name__}, expected a ticket dict")
            continue
        tid = step.get("ticket_id") or label
        desc = step.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"{label} ({tid}): description is missing or empty")
        criteria = step.get("acceptance_criteria")
        if not isinstance(criteria, list) or not criteria:
            errors.append(f"{label} ({tid}): acceptance_criteria must be a non-empty list")
        verify = step.get("verify")
        if not isinstance(verify, list) or not verify:
            errors.append(f"{label} ({tid}): verify must be a non-empty list of commands")
            continue
        for cmd in verify:
            if not isinstance(cmd, str) or not cmd.strip():
                errors.append(f"{label} ({tid}): verify entry {cmd!r} is not a non-empty string")
                continue
            try:
                canonicalize_shell_command(cmd)
            except ValueError:
                errors.append(
                    f"{label} ({tid}): verify entry is not an exact shell command "
                    f"(no wildcards/pipes/chains): {cmd.strip()!r}"
                )
    return errors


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


def render_markdown_text(steps: List[Dict[str, Any]], goal: Optional[str] = None) -> str:
    """Join rendered lines into the full TODO.md file content."""
    return "\n".join(render_todo_markdown(steps, goal)) + "\n"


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

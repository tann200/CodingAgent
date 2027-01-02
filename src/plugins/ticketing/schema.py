"""The ticket schema: normalization, ids, and unattended validation (AU-2).

Moved from ``src.tools._todo_tickets`` (which keeps a deprecating shim);
the plugin owns the ticket vocabulary.  A TODO step may be a plain
description string (legacy) or a ticket dict::

    {
        "description": "Implement token refresh",          # required
        "acceptance_criteria": ["refresh happens at T-60s"],
        "verify": ["python -m pytest tests/unit -q"],       # commands
        "deliverables": ["src/auth/refresh.py"],
        "assumptions": ["clock is monotonic"],
        "research_mode": "repo",                            # repo | web | offline
    }

Self-contained at import time: stdlib plus the plugin's own repair
module.  The one core dependency (``canonicalize_shell_command`` for the
unattended verify allowlist) stays a function-level lazy import, exactly
as before the move — importing the schema drags no core state in.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from src.plugins.ticketing.repair import parse_lenient_ticket_json

#: The canonical list-valued ticket fields (normalize preserves this order).
TICKET_LIST_FIELDS: Tuple[str, ...] = (
    "acceptance_criteria",
    "verify",
    "deliverables",
    "assumptions",
)

#: Valid ``research_mode`` values.
VALID_RESEARCH_MODES: Tuple[str, ...] = ("repo", "web", "offline")


def normalize_ticket_step(raw: Any, index: int) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Normalize one raw step (str or ticket dict) into canonical ticket form.

    Returns ``(step_dict, None)`` on success or ``(None, error_message)``.
    Unknown dict keys are ignored; existing ``ticket_id`` values are
    preserved so IDs stay stable across re-saves.
    """
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None, f"steps[{index}] is empty"
        # Small local models sometimes double-encode a ticket as a JSON
        # string instead of an object.  Parse it rather than storing the
        # serialized form as a plain description (which would silently drop
        # acceptance_criteria/verify and starve the ticket loop's allowlist).
        if text.startswith("{"):
            try:
                parsed: Optional[Dict[str, Any]] = json.loads(text)
            except ValueError:
                parsed = parse_lenient_ticket_json(text)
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

    for field in TICKET_LIST_FIELDS:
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

    # AU-6: the evidence artifact path — a scalar; the closure gate
    # (src.plugins.ticketing.evidence) requires it to exist on disk.
    evidence = raw.get("evidence")
    if evidence is not None:
        if not isinstance(evidence, str) or not evidence.strip():
            return None, f"steps[{index}].evidence must be a non-empty path string"
        step["evidence"] = evidence.strip()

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
    non-empty strings.  ``verify`` commands are canonicalized through the
    shared exact-match shell path; anything that cannot become an exact
    allowlist entry is a violation.  Plain-string steps (flattened tickets)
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

"""Select advisory phase cards. This module has no routing or permission authority."""

import re
from pathlib import Path
from typing import Any, Mapping

from src.core.orchestration.graph.completion_contract import _FILE_MUTATING_TOOL_NAMES, without_background
from src.core.orchestration.graph.untried_conditions import is_scratch

_SECURITY_REQUEST = re.compile(
    r"\b(?:security\s+(?:audit|review|scan|test|testing|hardening|check)|"
    r"vulnerabilit(?:y|ies)|pentest|penetration\s+test|threat\s+model|"
    r"owasp|cwe-\d+|sql\s+injection|command\s+injection|path\s+traversal|"
    r"ssrf|xss|csrf|secret\s+leak|red[\s-]team|sast)\b",
    re.I,
)
_REVIEW_REQUEST = re.compile(
    r"^(?:please\s+)?(?:review\b|audit\b|test\b|(?:write|add|update)\s+(?:regression\s+|unit\s+|integration\s+)?tests?\b)",
    re.I,
)


def ordinary_phase(role: str, request: str) -> str:
    request = without_background(request)
    if _SECURITY_REQUEST.search(request or ""):
        return "security"
    if role in {"review", "reviewer", "tester", "scout"} or _REVIEW_REQUEST.match(request.lstrip()):
        return "review"
    return "implement"


def _is_scratch_edit(path: str, working_dir: str | Path | None) -> bool:
    """Whether the edited file is a scratch file of the run, not a fix to review.

    Only the workspace-relative location counts.  Absolute paths cross system
    directories whose names look like scratch keywords (``...\\Temp\\...``,
    ``/tmp/...``); those segments are not the agent's scratch file.  Without a
    workspace, only the file's own name can decide.
    """
    if working_dir:
        try:
            relative = Path(path).resolve().relative_to(Path(str(working_dir)).resolve())
        except (ValueError, OSError):
            relative = None
        if relative is not None:
            return is_scratch(relative.as_posix())
    return is_scratch(Path(path).name)


def phase_after_tools(
    phase: str, tool: str | None, result: Any, *, failed_check: bool, working_dir: str | Path | None = None
) -> str:
    """The next card: repair after a failed check, review after an edit that worked.

    A shell command is no edit: ``pwd`` used to ask for a review of the diff (FA26-39).
    Neither is a new file, which is mostly a script to reproduce a bug, nor an edit of a
    scratch file of the run, which is not a fix to review (FA26-6).
    """
    if failed_check:
        return "repair"
    outcome = result if isinstance(result, Mapping) else {}
    inner = outcome.get("result")
    created = outcome.get("is_new_file") or (isinstance(inner, Mapping) and inner.get("is_new_file"))
    worked = outcome.get("ok") is not False and not created
    if phase != "approval" and tool in _FILE_MUTATING_TOOL_NAMES and worked:
        path = outcome.get("path")
        if not isinstance(path, str) and isinstance(inner, Mapping):
            path = inner.get("path")
        if isinstance(path, str) and _is_scratch_edit(path, working_dir):
            return phase
        return "review"
    return phase


def entry_phase(state: Mapping[str, Any], ordinary: str) -> str:
    run = state.get("run") or {}
    if run.get("status") == "recovering":
        return "repair"
    handoff = state.get("quality_handoff")
    if handoff in ("approval", "resume"):
        return handoff
    return "scope" if ordinary == "implement" and not run.get("turns") else ordinary

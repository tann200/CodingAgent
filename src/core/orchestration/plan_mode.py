"""
Plan Mode for blocking write tools until plan approval.

TUI-9: plan mode may write plan documents, and only those -- a write
whose path is a markdown file under a ``plans`` directory is not held
back; everything else waits for approval.  Both gates (the loop gate
and the pipeline gate) take the rule from this module.  The check is
made after links are followed (the card's trap): a link out of a
``plans`` directory cannot hide a file that is not a plan document.
"""

import logging
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

#: Tools whose ``path`` argument decides what they write (TUI-9).
_PATH_WRITE_TOOLS = frozenset({
    "write_file", "create_file", "edit_file_atomic",
    "edit_by_line_range", "multiedit",
})

#: Plan documents are markdown files under a ``plans`` directory.
_PLAN_DOCUMENT_SUFFIXES = (".md", ".markdown")


def is_plan_document(path: str) -> bool:
    """Whether *path* is a markdown file under a ``plans`` directory.

    The TUI-9 card's trap: the check is made after links are followed — a
    link out of a ``plans`` directory cannot hide a file that does not live
    under a ``plans`` directory once the links are followed.  A path that
    cannot be resolved fails closed.
    """
    if not path:
        return False
    text = str(path).replace("\\", "/")
    parts = PurePosixPath(text).parts
    if not parts or not parts[-1].lower().endswith(_PLAN_DOCUMENT_SUFFIXES):
        return False
    if "plans" not in parts[:-1]:
        return False
    try:
        resolved = Path(text).resolve()
    except OSError:
        return False
    return "plans" in resolved.parts[:-1]


def writes_only_plan_document(tool_name: str, args: Optional[Dict[str, Any]]) -> bool:
    """TUI-9: whether this write touches only a plan document."""
    if tool_name not in _PATH_WRITE_TOOLS or not isinstance(args, dict):
        return False
    return is_plan_document(str(args.get("path") or ""))


class PlanMode:
    """Manages plan-first development mode."""

    BLOCKED_TOOLS = {
        "edit_file",
        "edit_file_atomic",
        "edit_by_line_range",
        "multiedit",
        "write_file",
        "create_file",
        "delete_file",
        "rename_file",
        "move_file",
        "apply_patch",
        "ast_rename",
        "lsp_rename",
        "format_file",
        "create_directory",
        "mkdir",
        "bash",
        "run_bash",
        "git_commit",
        "git_add",
        "git_restore",
        "git_stash",
    }

    def __init__(self, orchestrator=None):
        self.orchestrator = orchestrator
        self.enabled = False
        self.pending_plan: Optional[Dict[str, Any]] = None

    def enable(self):
        """Enable plan mode - blocks write tools."""
        self.enabled = True
        self.pending_plan = None
        logger.info("PlanMode: enabled")

    def disable(self):
        """Disable plan mode after approval."""
        self.enabled = False
        self.pending_plan = None
        logger.info("PlanMode: disabled")

    def set_pending_plan(self, plan: Dict[str, Any]):
        """Set the pending plan for approval."""
        self.pending_plan = plan

    def is_blocked(self, tool_name: str, args: Optional[Dict[str, Any]] = None) -> bool:
        """Check if tool is blocked in plan mode.  A write that only
        touches a plan document is not blocked (TUI-9)."""
        if not self.enabled or tool_name not in self.BLOCKED_TOOLS:
            return False
        return not writes_only_plan_document(tool_name, args)

    def get_status(self) -> Dict[str, Any]:
        """Get current plan mode status."""
        return {
            "enabled": self.enabled,
            "has_pending_plan": self.pending_plan is not None,
            "blocked_tools": list(self.BLOCKED_TOOLS) if self.enabled else [],
        }

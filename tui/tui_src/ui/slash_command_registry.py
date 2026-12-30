"""Small helpers for TUI slash-command dispatch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Optional


@dataclass(frozen=True)
class SlashHandler:
    handler: Callable[..., Awaitable[None] | None]
    pass_args: bool = False


_SIMPLE_COMMANDS: dict[str, tuple[str, bool]] = {
    "doctor": ("_slash_doctor", False),
    "security": ("_slash_security", True),
    "skills": ("_slash_skills", True),
    "skill": ("_slash_skills", True),
    "theme": ("_slash_theme", True),
    "queue": ("_slash_queue", True),
    "fast": ("_slash_fast", False),
    "reasoning": ("_slash_reasoning", True),
    "effort": ("_slash_reasoning", True),
    "thinking": ("_slash_reasoning", True),
    "thoughts": ("_slash_thoughts", True),
    "tasks": ("_slash_tasks", False),
    "project": ("_slash_project", True),
    "exit": ("action_quit_app", False),
    "provider": ("_slash_provider", True),
    "model": ("_slash_model", True),
    "models": ("_slash_model", True),
    "diff": ("_slash_diff", False),
    "notes": ("_slash_notes", False),
    "unfinished": ("_slash_unfinished", True),
    "fork": ("_slash_fork", False),
    "copy": ("_slash_copy", True),
    "share": ("_slash_share", False),
    "export": ("_slash_share", False),
    "rename": ("_slash_rename", True),
    "worktree": ("_slash_worktree", True),
    "mcp": ("_slash_mcp", True),
}


def build_simple_slash_handlers(mixin: object) -> dict[str, SlashHandler]:
    """Build the full catalog for callers that explicitly need it."""
    return {
        cmd: SlashHandler(getattr(mixin, name), pass_args)
        for cmd, (name, pass_args) in _SIMPLE_COMMANDS.items()
    }


def resolve_simple_slash_handler(mixin: object, cmd: str) -> Optional[SlashHandler]:
    """Bind only the requested handler; unknown commands touch no host state."""
    spec = _SIMPLE_COMMANDS.get(cmd.lower())
    if spec is None:
        return None
    name, pass_args = spec
    return SlashHandler(getattr(mixin, name), pass_args)

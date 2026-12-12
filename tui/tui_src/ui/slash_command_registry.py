"""Small helpers for TUI slash-command dispatch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Optional


@dataclass(frozen=True)
class SlashHandler:
    handler: Callable[..., Awaitable[None] | None]
    pass_args: bool = False


def build_simple_slash_handlers(mixin: object) -> dict[str, SlashHandler]:
    """Return handlers for simple slash commands (no custom UI logic)."""
    return {
        "doctor": SlashHandler(mixin._slash_doctor),  # type: ignore[attr-defined]
        "security": SlashHandler(mixin._slash_security, pass_args=True),  # type: ignore[attr-defined]
        "skills": SlashHandler(mixin._slash_skills, pass_args=True),  # type: ignore[attr-defined]
        "skill": SlashHandler(mixin._slash_skills, pass_args=True),  # type: ignore[attr-defined]
        "theme": SlashHandler(mixin._slash_theme, pass_args=True),  # type: ignore[attr-defined]
        "queue": SlashHandler(mixin._slash_queue, pass_args=True),  # type: ignore[attr-defined]
        "fast": SlashHandler(mixin._slash_fast),  # type: ignore[attr-defined]
        "reasoning": SlashHandler(mixin._slash_reasoning, pass_args=True),  # type: ignore[attr-defined]
        "effort": SlashHandler(mixin._slash_reasoning, pass_args=True),  # type: ignore[attr-defined]
        "thinking": SlashHandler(mixin._slash_reasoning, pass_args=True),  # type: ignore[attr-defined]
        "provider": SlashHandler(mixin._slash_provider, pass_args=True),  # type: ignore[attr-defined]
        "model": SlashHandler(mixin._slash_model, pass_args=True),  # type: ignore[attr-defined]
    }


def resolve_simple_slash_handler(mixin: object, cmd: str) -> Optional[SlashHandler]:
    return build_simple_slash_handlers(mixin).get(cmd.lower())

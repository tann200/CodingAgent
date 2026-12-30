"""What the user allows in this window: one kind of command for the session, or everything (TUI-26)."""

from __future__ import annotations

from typing import Any, Mapping


def covers(tool: str, args: Mapping[str, Any]) -> list[str]:
    """What a yes for the session would cover, in words; empty for a tool that has an "always" of its own."""
    from src.tools.session_approvals import kinds_of

    name = tool.strip().lower()
    if name in ("bash", "run_bash"):
        return [f"every `{kind}`" for kind in kinds_of("bash", str(args.get("command") or ""))]
    return ["every deletion of a file"] if name == "delete_file" else []


def allow_for_session(tool: str, args: Mapping[str, Any]) -> None:
    from src.tools import session_approvals

    name = tool.strip().lower()
    session_approvals.allow_for_session("bash" if name == "run_bash" else name, str(args.get("command") or ""))


def turbo() -> bool:
    from src.tools import session_approvals

    return session_approvals.turbo()


def set_turbo(on: bool) -> None:
    from src.tools import session_approvals

    session_approvals.set_turbo(on)

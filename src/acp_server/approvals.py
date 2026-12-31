"""N2: the approval question — what to offer, what an answer means, what a session yes covers.

Three options: *once*, *session* and *no*.  Only ``bash`` and ``delete_file``
carry the session option, and its name says what it covers (from
``session_approvals.kinds_of``).  Anything that is not a selected allow option
is a no; a yes for the session records the coverage before the grant.
"""
from __future__ import annotations

from typing import Any, Mapping, Tuple

ONCE = "allow_once"
SESSION = "allow_always"
NO = "reject_once"

# Only these two tools carry the session option (NIGHT-3 N2 item 3).
_SESSION_TOOLS = frozenset({"bash", "delete_file"})


def _session_name(tool: str, command: str) -> str:
    """What a yes for the session covers, in the user's words."""
    from src.tools import session_approvals

    kinds = session_approvals.kinds_of(tool, command)
    covered = ", ".join(f"`{kind}`" for kind in kinds)
    return f"Yes, every {covered} in this session"


def options_for(tool: str, args: Mapping[str, Any]) -> list:
    """The options a tool call that needs approval is asked with."""
    from acp import schema

    command = str(args.get("command", "")) if tool == "bash" else ""
    options = [
        schema.PermissionOption(option_id=ONCE, name="Yes, just this once", kind="allow_once"),
    ]
    if tool in _SESSION_TOOLS:
        options.append(
            schema.PermissionOption(
                option_id=SESSION, name=_session_name(tool, command), kind="allow_always"
            )
        )
    options.append(schema.PermissionOption(option_id=NO, name="No", kind="reject_once"))
    return options


def decide(response: Any) -> Tuple[bool, str]:
    """``(granted, option_id)`` from the client's answer.

    A yes is ``outcome == "selected"`` with an allow option; anything else —
    a cancellation, a missing answer, an unknown option — is a no.
    """
    outcome = getattr(response, "outcome", None)
    if getattr(outcome, "outcome", None) != "selected":
        return False, ""
    option_id = str(getattr(outcome, "option_id", "") or "")
    if option_id in (ONCE, SESSION):
        return True, option_id
    return False, option_id


def record_session(tool: str, args: Mapping[str, Any]) -> None:
    """A yes for the session covers its kinds from now on (before the grant)."""
    from src.tools import session_approvals

    command = str(args.get("command", "")) if tool == "bash" else ""
    session_approvals.allow_for_session(tool, command)


__all__ = ["NO", "ONCE", "SESSION", "decide", "options_for", "record_session"]

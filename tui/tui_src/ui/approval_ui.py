"""Pure helpers for TUI approval-button/approval-bar decisions."""

from __future__ import annotations

def approval_button_id_for_item(kind: str, decision: str, safe_tid: str) -> str:
    if kind == "bash":
        if decision == "always":
            return ""
        return f"btn_bash_allow_{safe_tid}" if decision == "allow" else f"btn_bash_deny_{safe_tid}"
    if decision == "always":
        return f"btn_tool_perm_always_{safe_tid}"
    if decision == "allow":
        return f"btn_tool_perm_allow_{safe_tid}"
    return f"btn_tool_perm_deny_{safe_tid}"


def is_handled_approval_button_id(btn_id: str) -> bool:
    return parse_approval_button(btn_id) is not None


def parse_approval_button(btn_id: str) -> tuple[str, str] | None:
    """Return (action, safe_tid) for approval-related button IDs."""
    prefixes = [
        ("bash_allow", "btn_bash_allow_"),
        ("bash_deny", "btn_bash_deny_"),
        ("tool_allow", "btn_tool_perm_allow_"),
        ("tool_deny", "btn_tool_perm_deny_"),
        ("tool_always", "btn_tool_perm_always_"),
        ("deny_feedback_send", "btn_deny_fb_send_"),
        ("deny_feedback_skip", "btn_deny_fb_skip_"),
        ("doom_allow", "btn_doom_allow_"),
        ("doom_deny", "btn_doom_deny_"),
    ]
    for action, prefix in prefixes:
        if btn_id.startswith(prefix):
            return action, btn_id[len(prefix):]
    if btn_id in ("btn_approve_plan", "btn_reject_plan"):
        return btn_id.removeprefix("btn_"), ""
    return None

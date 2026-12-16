"""Repeat/failure signature guards for frontier tool dispatch."""

from __future__ import annotations

from typing import Any, Dict


def check_repeat_block(
    last_failed_sig: "list[str] | None",
    sig: str,
    tool_name: str,
) -> "Dict[str, Any] | None":
    """Return a repeat-block error dict when *sig* matches a recent failing call (catches A/B oscillation)."""
    if not last_failed_sig:
        return None
    for idx, entry in enumerate(last_failed_sig):
        parts = entry.split("", 2)
        if parts[0] == sig:
            prev_err = parts[1] if len(parts) > 1 else ""
            repeat_cnt = (int(parts[2]) + 1) if len(parts) > 2 and parts[2].isdigit() else 1
            last_failed_sig[idx] = f"{sig}{prev_err}{repeat_cnt}"
            detail = f" Previous error: {prev_err}" if prev_err else ""
            return {
                "ok": False,
                "error": (
                    f"Blocked identical repeat (#{repeat_cnt}) of failing tool call '{tool_name}' "
                    f"with unchanged arguments.{detail} Inspect the error and use a different tool "
                    "or modified arguments."
                ),
            }
    return None


def update_failed_signature(
    last_failed_sig: "list[str] | None",
    was_repeat_blocked: bool,
    failed: bool,
    sig: str,
    tool_result: Dict[str, Any],
) -> None:
    """Record recent failing tool signatures (up to 4 slots) or clear on success."""
    if last_failed_sig is None or was_repeat_blocked:
        return
    if failed:
        err = str(tool_result.get("error") or "")[:300].replace("", " ")
        last_failed_sig[:] = [e for e in last_failed_sig if e.split("", 1)[0] != sig][-3:]
        last_failed_sig.append(f"{sig}{err}0")
    else:
        last_failed_sig.clear()

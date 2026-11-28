"""Forged approval resolutions must not pre-approve or pre-deny later gates."""

from __future__ import annotations

import src.core.orchestration.approval_gate as ag


def test_forged_bash_resolution_cannot_pre_resolve_later_gate() -> None:
    ag.reset_approval_gate()
    key = "pre-bash"

    ag.resolve_bash_gate(key, approved=False)

    gate = ag.register_bash_gate(key)
    assert not gate.is_set()
    assert ag.is_bash_pending(key) is True
    assert not ag.is_bash_denied(key)


def test_forged_tool_resolution_cannot_pre_resolve_later_gate() -> None:
    ag.reset_approval_gate()
    key = "pre-tool"

    ag.resolve_tool_gate(key, approved=True)

    gate = ag.register_tool_gate(key)
    assert not gate.is_set()
    assert ag.is_tool_pending(key) is True
    assert not ag.is_tool_denied(key)


def test_resolve_returns_false_for_unknown_gate() -> None:
    ag.reset_approval_gate()

    assert ag.resolve_bash_gate("unknown-bash", approved=True) is False
    assert ag.resolve_tool_gate("unknown-tool", approved=False) is False

"""Action-digest binding for interactive approval gates.

An approval message must echo the digest of the exact action shown to the
operator. A mismatched digest must not release the pending gate, even when the
tool ID and session match.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any

import pytest

import src.core.orchestration.approval_gate as ag
from src.tools import _bash_safety
from src.tools.command_approval import compute_bash_action_digest


@pytest.fixture(autouse=True)
def _clean_gates() -> None:
    ag.reset_approval_gate()
    yield
    ag.reset_approval_gate()


def test_bash_gate_publishes_digest_and_rejects_mismatched_approval() -> None:
    published: list[dict[str, Any]] = []

    class _Bus:
        def publish(self, event_name: str, payload: dict[str, Any]) -> None:
            assert event_name == "bash.approval_required"
            published.append(payload)
            ag.resolve_bash_gate(
                payload["tool_id"],
                True,
                action_digest="forged-digest",
            )
            ag.resolve_bash_gate(
                payload["tool_id"],
                True,
                action_digest=payload["action_digest"],
            )

    command = "rm -rf /tmp/x"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_bash_safety, "_is_tier3", lambda _cmd: True)
        mp.setattr(_bash_safety, "_is_autonomous", lambda: False)
        mp.setattr(_bash_safety, "_autonomous_command_allowed", lambda *_a, **_k: False)
        mp.setattr(_bash_safety, "_get_event_bus", lambda: _Bus())
        # _bx_attr prefers src.tools._bash_exec when that module is loaded, so
        # patch it too when an earlier test in the same process imported it.
        bash_exec = sys.modules.get("src.tools._bash_exec")
        if bash_exec is not None:
            mp.setattr(bash_exec, "_get_event_bus", lambda: _Bus(), raising=False)
            mp.setattr(
                bash_exec,
                "_autonomous_command_allowed",
                lambda *_a, **_k: False,
                raising=False,
            )

        result = _bash_safety._check_tier3_approval(command)

    assert result is None
    assert len(published) == 1
    assert published[0]["action_digest"] == compute_bash_action_digest(
        command, workdir=None
    )
    assert not ag.is_bash_pending(published[0]["tool_id"])

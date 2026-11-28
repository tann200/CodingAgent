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
from src.core.orchestration.graph.policy import compute_action_digest
from src.core.orchestration.tool_execution_service import ToolExecutionService
from src.tools import _bash_safety


@pytest.fixture(autouse=True)
def _clean_gates() -> None:
    ag.reset_approval_gate()
    yield
    ag.reset_approval_gate()


def test_tool_service_publishes_digest_and_rejects_mismatched_approval() -> None:
    from src.tools.tools_config import PermissionLevel

    published: list[Any] = []

    class _Bus:
        def publish(self, _event_name: str, _payload: Any) -> None:
            # ToolExecutionService checks for both methods before publishing.
            return None

        def publish_typed(self, event: Any) -> None:
            published.append(event)

            async def _try_release() -> None:
                ag.resolve_tool_gate(
                    event.tool_id,
                    True,
                    session_id=getattr(event, "session_id", ""),
                    action_digest="forged-digest",
                )
                ag.resolve_tool_gate(
                    event.tool_id,
                    True,
                    session_id=getattr(event, "session_id", ""),
                    action_digest=event.action_digest,
                )

            asyncio.create_task(_try_release())

    args = {"command": "rm -rf /tmp/x"}
    expected = compute_action_digest("bash", args)
    with (
        pytest.MonkeyPatch.context() as mp,
    ):
        mp.setattr(
            "src.tools.tools_config.get_tool_permission",
            lambda _name: PermissionLevel.DANGER,
        )
        mp.setattr("src.tools.tools_config.is_autonomous", lambda: False)
        service = ToolExecutionService(registry=None, event_bus=_Bus())
        verdict = asyncio.run(service.pre_execute("bash", args))

    assert verdict.blocked is False
    assert len(published) == 1
    assert published[0].action_digest == expected
    assert not ag.is_tool_pending(published[0].tool_id)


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
        mp.setattr(
            "src.tools.tools_config.autonomous_approval_allowed",
            lambda _name: False,
        )
        mp.setattr(_bash_safety, "_get_event_bus", lambda: _Bus())
        # _bx_attr prefers src.tools._bash_exec when that module is loaded, so
        # patch it too when an earlier test in the same process imported it.
        bash_exec = sys.modules.get("src.tools._bash_exec")
        if bash_exec is not None:
            mp.setattr(bash_exec, "_get_event_bus", lambda: _Bus(), raising=False)

        result = _bash_safety._check_tier3_approval(command)

    assert result is None
    assert len(published) == 1
    assert published[0]["action_digest"] == compute_action_digest(
        "bash", {"command": command}
    )
    assert not ag.is_bash_pending(published[0]["tool_id"])

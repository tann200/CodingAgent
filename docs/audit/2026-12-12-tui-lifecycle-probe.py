"""Reproduce lifecycle findings without models, tools, or real config watchers.

Run from the checkout root:
    python docs/audit/2026-12-12-tui-lifecycle-probe.py

The reloader is a stub: this demonstrates missing deregistration, not a live
provider request. Gate cleanup uses real module registries and bridge cleanup.
"""

# ruff: noqa: E402

import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.core.orchestration.approval_gate import (
    is_bash_denied,
    is_bash_pending,
    register_bash_gate,
    reset_approval_gate,
)
from src.core.orchestration.orchestrator import Orchestrator
from src.core.orchestration.orchestrator_config_reload import register_config_reload_handlers
from tui.tui_src.ui._bridge_subscriptions import BridgeSubscriptionsMixin


async def gate_probe():
    reset_approval_gate()
    try:
        register_bash_gate("audit-a", session_id="session-a", action_digest="digest-a")
        register_bash_gate("audit-b", session_id="session-b", action_digest="digest-b")
        print("Independent B pending before A cleanup:", is_bash_pending("audit-b"))
        BridgeSubscriptionsMixin.cleanup(SimpleNamespace(_typed_subscriptions=[]))
        print("Independent B pending after A cleanup:", is_bash_pending("audit-b"))
        print("Independent B denied by A cleanup:", is_bash_denied(
            "audit-b", session_id="session-b", action_digest="digest-b",
        ))
    finally:
        reset_approval_gate()


class Reloader:
    def __init__(self):
        self.callbacks = []

    def add_callback(self, callback):
        self.callbacks.append(callback)

    def remove_callback(self, callback):
        self.callbacks.remove(callback)


if __name__ == "__main__":
    asyncio.run(gate_probe())
    reloader = Reloader()
    orch = Orchestrator.__new__(Orchestrator)
    with patch("src.core.config_hot_reload.get_config_reloader", return_value=reloader):
        register_config_reload_handlers(orch)
        print("Callbacks registered:", len(reloader.callbacks))
        orch.close()
        print("Callbacks retained after close:", len(reloader.callbacks))

"""Integrated 6-stage AgentRunner safety tests (rollback exhaustion & cross-sink redaction)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core.orchestration.orchestrator import Orchestrator
from tests.integration.mocks.deterministic_adapter import DeterministicAdapter

pytestmark = pytest.mark.integration

_CALL_MODEL_TARGETS = [
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
]


def test_runner_rolls_back_disk_after_verification_recovery_exhausted(tmp_path: Path, monkeypatch):
    """When edits fail the post-edit security/verification gate and recovery exhausts, disk rolls back."""
    target = tmp_path / "service.py"
    original = "def greet(name: str) -> str:\n    return f'hello {name}'\n"
    target.write_text(original, encoding="utf-8")

    read_call = "```yaml\nname: read_file\narguments:\n  path: service.py\n```"
    bad_edit = (
        "```yaml\nname: write_file\narguments:\n  path: service.py\n"
        "  content: |\n    import os\n    def greet(name):\n        os.system('echo ' + name)\n```"
    )
    scenarios = {
        "rollback_exhaust": [
            read_call,
            bad_edit,
            "Done editing service.py.",
            "Still done without fixing.",
            "Done again.",
        ]
    }
    adapter = DeterministicAdapter(scenarios=scenarios)
    adapter.set_scenario("rollback_exhaust")

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for t in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(t, mock_call_model, raising=False)

    orch = Orchestrator(
        adapter=adapter,
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
    )
    try:
        res = orch.run_agent_once(None, [{"role": "user", "content": "Update greet in service.py"}], {})
    finally:
        orch.close()

    # Original clean file MUST be restored after security gate failure exhausts recovery
    assert target.read_text(encoding="utf-8") == original
    qr = res.get("quality_report") or {}
    assert qr.get("settlement") == "rolled_back" or qr.get("verification") == "failed"


def test_runner_redacts_secrets_across_trace_and_session_store(tmp_path: Path, monkeypatch):
    """Synthetic secrets returned by tools must never leak into trace JSON or SQLite session store."""
    synth_secret = "sk-" + "ant-api03-" + ("X" * 36)
    (tmp_path / "data.txt").write_text(f"token={synth_secret}\n", encoding="utf-8")

    read_call = "```yaml\nname: read_file\narguments:\n  path: data.txt\n```"
    adapter = DeterministicAdapter(scenarios={"redact": [read_call, "Read complete."]})
    adapter.set_scenario("redact")

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for t in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(t, mock_call_model, raising=False)

    orch = Orchestrator(
        adapter=adapter,
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
    )
    try:
        res = orch.run_agent_once(None, [{"role": "user", "content": "Read data.txt"}], {})
        assert synth_secret not in json.dumps(res, default=str)

        trace_path = tmp_path / ".codingAgent" / "execution_trace.json"
        if trace_path.exists():
            assert synth_secret not in trace_path.read_text(encoding="utf-8")

        store = getattr(orch, "session_store", None)
        if store is not None:
            for s in store.list_sessions():
                sid = s.get("session_id") if isinstance(s, dict) else getattr(s, "session_id", "")
                if sid:
                    for msg in store.get_messages(sid):
                        assert synth_secret not in str(msg)
    finally:
        orch.close()

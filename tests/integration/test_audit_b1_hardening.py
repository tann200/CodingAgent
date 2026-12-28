"""Offline tests for privacy admission and honest post-edit scan coverage."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.inference import llm_manager
from src.core.inference.call_postprocess import fallback_allowed_by_privacy
from src.core.orchestration.graph.builder import compile_canonical_graph
from src.core.orchestration.graph.quality_report import build_quality_report
from src.core.orchestration.orchestrator import Orchestrator
from tests.integration.mocks.deterministic_adapter import DeterministicAdapter


@pytest.mark.asyncio
@pytest.mark.parametrize("privacy", ["error", "unknown", "private"])
async def test_privacy_admission_preserves_primary_error_without_trying_fallbacks(monkeypatch, privacy):
    primary = {"ok": False, "error": "offline_fixture"}
    transport = AsyncMock(return_value=primary)
    alternatives = AsyncMock()
    chain = MagicMock()
    if privacy == "error":
        # A transient fault must not allow the cross-provider leg to retry the
        # privacy decision and override the initial denial.
        privacy_check = MagicMock(side_effect=[RuntimeError("privacy store unavailable"), False])
    else:
        privacy_check = MagicMock(return_value=True if privacy == "private" else None)
    monkeypatch.setattr("src.core.io_utils.is_private_mode", privacy_check)
    monkeypatch.setattr(llm_manager, "_call_model_internal", transport)
    monkeypatch.setattr(llm_manager, "get_available_models", alternatives)
    monkeypatch.setattr(llm_manager, "_get_fallback_chain", chain)
    monkeypatch.setattr(llm_manager, "get_circuit_breaker", lambda _: llm_manager.CircuitBreaker())
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "1")

    result = await llm_manager.call_model(
        [{"role": "user", "content": "Offline fixture"}], provider="local-fixture",
    )
    assert result is primary
    transport.assert_awaited_once()
    alternatives.assert_not_awaited()
    chain.assert_not_called()
    privacy_check.assert_called_once()


@pytest.mark.asyncio
async def test_private_orchestrator_keeps_fallback_disabled_in_graph_worker(tmp_path, monkeypatch):
    from src.core.orchestration.graph.nodes import frontier_loop_node

    seen_privacy = []

    async def scripted_transport(*args, **kwargs):
        seen_privacy.append(fallback_allowed_by_privacy())
        return {"ok": False, "error": "offline_fixture"}

    alternatives = AsyncMock()
    chain = MagicMock()
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "1")
    monkeypatch.setattr(frontier_loop_node, "call_model", llm_manager.call_model)
    monkeypatch.setattr(llm_manager, "_call_model_internal", scripted_transport)
    monkeypatch.setattr(llm_manager, "get_available_models", alternatives)
    monkeypatch.setattr(llm_manager, "_get_fallback_chain", chain)
    monkeypatch.setattr(llm_manager, "get_circuit_breaker", lambda _: llm_manager.CircuitBreaker())
    adapter = DeterministicAdapter(scenarios={})
    orch = Orchestrator(adapter=adapter, working_dir=tmp_path, private=True)
    try:
        result = orch.run_agent_once(None, [{"role": "user", "content": "Summarize this workspace."}], {})
        assert result["ok"] is False
        assert seen_privacy and not any(seen_privacy)
        alternatives.assert_not_awaited()
        chain.assert_not_called()
        assert fallback_allowed_by_privacy() is True
    finally:
        orch.close()


@pytest.mark.parametrize("autonomous", [False, True])
def test_verifier_exposes_scan_gaps_and_blocks_autonomous_settlement(tmp_path, monkeypatch, autonomous):
    from src.core.security import static_scanner
    from src.tools import tools_config

    monkeypatch.setenv("CODINGAGENT_ON_FAILURE", "undo")  # the strict mode; "keep" is the default (FA26-63)
    monkeypatch.setattr(static_scanner, "_MAX_FILE_BYTES", 128)
    monkeypatch.setattr(tools_config, "_AUTONOMOUS_MODE", autonomous)
    small = tmp_path / "small.txt"
    too_large = tmp_path / "needs-review.txt"
    image = tmp_path / "image.png"
    small.write_text("A small note.\n", encoding="utf-8")
    too_large.write_text("x" * 129, encoding="utf-8")
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 200)
    state = {
        "working_dir": str(tmp_path),
        "modified_files": [str(small), str(too_large), str(image), "small.txt"],
        "runtime": {"policy": {"verification_mode": "targeted", "recovery_limit": 0}},
        "run": {"recoveries": 0},
    }

    # Execute the production schema-wrapped verification stage.
    runner = compile_canonical_graph()
    out = asyncio.run(runner.nodes["verify"].bound.afunc(state, {}))
    scan = out["verification_result"]["security"]
    assert out["verification_passed"] is not autonomous
    assert scan["status"] == ("error" if autonomous else "incomplete")
    report = build_quality_report(out, out["verification"]["settlement"])
    assert report["checks"]["security"] == ("error" if autonomous else "skipped")
    assert report["security_coverage"] == {
        "checked_files": 1, "excluded": {"asset": 1}, "unverified": {"oversized": 1},
    }
    assert "needs-review.txt" not in repr(report)

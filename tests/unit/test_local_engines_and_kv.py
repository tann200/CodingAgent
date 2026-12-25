from __future__ import annotations

from types import SimpleNamespace

import pytest


def test_metal_vram_reserves_os_headroom_and_kv_governor_moe_quant(monkeypatch):
    from src.core.inference import hardware_capability_profile as hcp
    from src.core.inference.model_capability_profile import get_model_profile
    from src.core.inference.kv_cache_governor import (
        KVCacheGovernor,
        create_governor_for_model,
        get_or_create_governor_for_orchestrator,
        reset_governor_for_orchestrator,
    )

    monkeypatch.setattr(
        hcp.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout=str(24 * (1024**3))),
    )
    metal_gb = hcp._detect_vram_metal()
    assert metal_gb == pytest.approx(18.0, rel=0.01)  # 75% of 24GB

    gemma_moe = get_model_profile("gemma-4-26b-a4b")
    assert gemma_moe.compute_kv_cache_gb(1000, kv_cache_quant="q8_0") == pytest.approx(
        gemma_moe.compute_kv_cache_gb(1000) * 0.5
    )

    # KVCacheGovernor quant + MoE scaling
    gov_dense = KVCacheGovernor(max_vram_gb=16.0, model_weights_gb=10.0, kv_per_token_mb=1.6, is_moe=False)
    gov_moe = KVCacheGovernor(max_vram_gb=16.0, model_weights_gb=10.0, kv_per_token_mb=1.6, is_moe=True)
    assert gov_moe.kv_per_token_mb < 1.0
    assert gov_moe.max_tokens > gov_dense.max_tokens

    gov_fp16 = KVCacheGovernor(max_vram_gb=16.0, model_weights_gb=10.0, kv_per_token_mb=1.0, kv_cache_quant=False)
    gov_q8 = KVCacheGovernor(max_vram_gb=16.0, model_weights_gb=10.0, kv_per_token_mb=1.0, kv_cache_quant=True)
    assert gov_q8.max_tokens >= gov_fp16.max_tokens * 2 - 2

    # Overcommitted weights on local GPU must return None from create_governor_for_model (no false turn-1 overflow)
    fake_runtime = SimpleNamespace(
        is_cloud=False,
        model=SimpleNamespace(compute_weights_gb=lambda: 20.0, kv_per_token_mb=1.0),
        hardware=SimpleNamespace(vram_gb=16.0),
        kv_cache_quant=False,
    )
    monkeypatch.setattr("src.core.inference.get_runtime_profile", lambda *_a, **_kw: fake_runtime)
    assert create_governor_for_model("large-model") is None

    # Orchestrator governor persists & resets post-compaction
    orch = SimpleNamespace()
    monkeypatch.setattr(
        "src.core.inference.kv_cache_governor.create_governor_for_model",
        lambda _m: KVCacheGovernor(max_vram_gb=16.0, model_weights_gb=6.0, kv_per_token_mb=1.0),
    )
    gov = get_or_create_governor_for_orchestrator(orch, "qwen3:9b")
    assert gov is not None
    gov.on_context_update(5000)
    assert gov._current_tokens == 5000
    reset_governor_for_orchestrator(orch)
    assert gov._current_tokens == 0
    assert gov._compaction_count == 1

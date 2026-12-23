"""CTX-BY-MODEL: model-dependent default context budget tests.

Covers:
- ``_model_type_default_context_length()`` per-tier pre-probe fallback windows
- ``_load_active_context_length()`` falling back to the model-type default
- ``get_context_budget()`` tier floor (100K minimum usable) with headroom cap
"""

from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# get_context_budget: tier fraction + 100K minimum usable floor
# ---------------------------------------------------------------------------


class TestTierMinBudgetFloor:
    def test_standard_300k_window_unchanged(self, monkeypatch):
        """Live 300K window: 0.75 fraction dominates; floor is irrelevant."""
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 300_000)
        budget = pc.get_context_budget(model_tier="standard")
        assert budget == 225_000  # 0.75 * 300_000, under the 262144 cap

    def test_standard_128k_window_lifted_to_100k_floor(self, monkeypatch):
        """0.75 * 131072 = 98304 < 100K → floor raises to 100K."""
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 131_072)
        budget = pc.get_context_budget(model_tier="standard")
        assert budget == 100_000

    def test_floor_capped_by_window_headroom(self, monkeypatch):
        """A 100K window cannot honour a 100K floor; cap at 85% of window."""
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 100_000)
        budget = pc.get_context_budget(model_tier="standard")
        assert budget == 85_000  # min(100K, 0.85*100K) > 0.75*100K = 75K

    def test_floor_not_applied_when_window_too_small(self, monkeypatch):
        """Standard tier on a small real window stays honest (no 100K lie)."""
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 65_536)
        budget = pc.get_context_budget(model_tier="standard")
        assert budget == 49_152  # 0.75 * 65536, floor skipped (ctx < 100K)

    def test_compact_tier_no_floor(self, monkeypatch):
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 16_384)
        budget = pc.get_context_budget(model_tier="compact")
        assert budget == 9_830  # 0.60 * 16384; compact has no 100K floor

    def test_nano_tier_no_floor(self, monkeypatch):
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 16_384)
        budget = pc.get_context_budget(model_tier="nano")
        assert budget == 9_011  # 0.55 * 16384

    def test_frontier_tier_floor(self, monkeypatch):
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 150_000)
        budget = pc.get_context_budget(model_tier="frontier")
        # 0.80 * 150K = 120K > 100K floor → floor irrelevant here
        assert budget == 120_000

    def test_no_tier_behaviour_unchanged(self, monkeypatch):
        """Without model_tier the generic fraction/min_tokens apply."""
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_load_active_context_length", lambda: 131_072)
        budget = pc.get_context_budget(fraction=0.65, min_tokens=6000, max_tokens=32_000)
        assert budget == 32_000


# ---------------------------------------------------------------------------
# Model-type dependent pre-probe default window
# ---------------------------------------------------------------------------


def _stub_model_id(monkeypatch, model_id: str) -> None:
    from src.core.inference import provider_context as pc
    import src.core.inference.thinking_utils as tu

    monkeypatch.setattr(pc, "_model_default_ctx_cache", {})
    monkeypatch.setattr(tu, "get_active_model_id", lambda: model_id)


class TestModelTypeDefaultContextLength:
    def test_qwen4_35b_medium_class_gets_128k(self, monkeypatch):
        from src.core.inference.provider_context import (
            _model_type_default_context_length,
        )

        _stub_model_id(monkeypatch, "qwen4-35b-a3b")
        assert _model_type_default_context_length() == 131_072

    def test_nano_edge_model_gets_16k(self, monkeypatch):
        from src.core.inference.provider_context import (
            _model_type_default_context_length,
        )

        _stub_model_id(monkeypatch, "gemma-4-e4b")
        assert _model_type_default_context_length() == 16_384

    def test_small_dense_model_gets_32k(self, monkeypatch):
        from src.core.inference.provider_context import (
            _model_type_default_context_length,
        )

        _stub_model_id(monkeypatch, "qwen3:14b")
        assert _model_type_default_context_length() == 32_768

    def test_frontier_cloud_model_gets_256k(self, monkeypatch):
        from src.core.inference.provider_context import (
            _model_type_default_context_length,
        )

        _stub_model_id(monkeypatch, "gpt-5")
        assert _model_type_default_context_length() == 262_144

    def test_unknown_model_gets_generic_default(self, monkeypatch):
        from src.core.inference.provider_context import (
            _DEFAULT_CONTEXT_LENGTH,
            _model_type_default_context_length,
        )

        _stub_model_id(monkeypatch, "")
        assert _model_type_default_context_length() == _DEFAULT_CONTEXT_LENGTH

    def test_result_is_cached_per_model(self, monkeypatch):
        from src.core.inference import provider_context as pc

        _stub_model_id(monkeypatch, "qwen4-35b-a3b")
        first = pc._model_type_default_context_length()
        # Second call must not re-classify: cache hit returns same value.
        assert pc._model_default_ctx_cache.get("qwen4-35b-a3b") == first


class TestLoadActiveContextLengthFallback:
    def test_falls_back_to_model_type_default(self, monkeypatch):
        """No live value and no providers.json entry → model-type default."""
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_PROVIDERS_SEARCH_PATHS", [])
        monkeypatch.setattr(pc, "_live_context_length", 0)
        _stub_model_id(monkeypatch, "qwen4-35b-a3b")
        assert pc._load_active_context_length() == 131_072

    def test_live_value_still_takes_precedence(self, monkeypatch):
        from src.core.inference import provider_context as pc

        monkeypatch.setattr(pc, "_PROVIDERS_SEARCH_PATHS", [])
        monkeypatch.setattr(pc, "_live_context_length", 300_000)
        monkeypatch.setattr(pc, "_live_context_provider", "")
        _stub_model_id(monkeypatch, "qwen4-35b-a3b")
        assert pc._load_active_context_length() == 300_000

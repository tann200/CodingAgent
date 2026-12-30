"""model_capability_profile.py — Rich model profiles with VRAM/KV data.

Extends model_tiers.py with:
- Weight size calculations (Q4/Q6/Q8)
- KV cache estimates
- Architecture-aware settings (MoE vs dense)

Primary targets:
- gemma-4-27b-a4b (MoE, 4B active, ~13GB Q4) — MEDIUM tier
- qwen3.5-9b (GDN, ~5.5GB Q4) — SMALL tier
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .model_tiers import ModelTier, classify_model
from .thinking_utils import ThinkingMode


class Architecture(str, Enum):
    DENSE = "dense"  # Standard dense transformer (Qwen, Llama)
    MOE = "moe"  # Mixture of Experts (Gemma 4 A4B)
    GDN = "gdn"  # Gradient Deferred Notification (Qwen3.5)


@dataclass
class ModelProfile:
    name: str
    architecture: Architecture
    params_total: float  # Billions of parameters
    params_active: Optional[float] = None  # For MoE: active params only
    quantization: str = "q4"  # q4, q6, q8, fp16

    reasoning_score: float = 0.7  # 0-1, reasoning capability
    tool_call_reliability: float = 0.8  # 0-1, tool calling accuracy

    max_context: int = 32768  # Context window in tokens
    kv_per_token_mb: float = 1.6  # KV cache per 1K tokens

    tool_limit: int = 20
    max_turns: int = 30
    thinking_mode: ThinkingMode = ThinkingMode.AUTO
    native_tool_format: str = "json"  # json, xml

    weights_gb: Optional[float] = None  # Computed from params + quantization
    safe_context_tokens: Optional[int] = None  # VRAM-constrained context

    def compute_weights_gb(self) -> float:
        if self.weights_gb is not None:
            return self.weights_gb
        bits_per_param = {"q4": 4, "q6": 6, "q8": 8, "fp16": 16}.get(
            self.quantization, 4
        )
        bytes_per_param = bits_per_param / 8
        return self.params_total * bytes_per_param

    def compute_kv_cache_gb(self, tokens: int, kv_cache_quant: bool | str = False) -> float:
        base_gb = (tokens / 1000) * self.kv_per_token_mb / 1024
        if isinstance(kv_cache_quant, str):
            q = kv_cache_quant.strip().lower()
            if q in ("q4", "q4_0", "4bit"):
                return base_gb * 0.25
            if q in ("q8", "q8_0", "8bit", "true", "1"):
                return base_gb * 0.5
        elif kv_cache_quant:
            return base_gb * 0.5
        return base_gb

    def estimate_safe_context(self, vram_gb: float, overhead_gb: float = 1.5) -> int:
        available = vram_gb - self.compute_weights_gb() - overhead_gb
        if available <= 0:
            return 8192
        tokens_per_gb = 1024 / self.kv_per_token_mb
        safe_tokens = int(available * tokens_per_gb * 1000)
        return min(safe_tokens, self.max_context)


# Primary target profiles — these override generic model_tiers lookup
_PRIMARY_PROFILES: dict[str, ModelProfile] = {
    "gemma-4-26b-a4b": ModelProfile(
        name="gemma-4-26b-a4b",
        architecture=Architecture.MOE,
        params_total=26.0,
        params_active=3.8,
        quantization="q4",
        reasoning_score=0.82,
        tool_call_reliability=0.85,
        max_context=262144,
        kv_per_token_mb=1.6,
        tool_limit=35,
        max_turns=50,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="gemma4",
        weights_gb=None,
    ),
    "gemma-4-27b-a4b": ModelProfile(
        name="gemma-4-27b-a4b",
        architecture=Architecture.MOE,
        params_total=27.0,
        params_active=4.0,
        quantization="q4",
        reasoning_score=0.82,
        tool_call_reliability=0.85,
        max_context=262144,
        kv_per_token_mb=1.6,
        tool_limit=35,
        max_turns=50,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="gemma4",
        weights_gb=None,
    ),
    "qwen3.5-9b": ModelProfile(
        name="qwen3.5-9b",
        architecture=Architecture.GDN,
        params_total=9.0,
        params_active=None,
        quantization="q4",
        reasoning_score=0.78,
        tool_call_reliability=0.85,
        max_context=262144,  # 262K native, extensible to 1M
        kv_per_token_mb=0.05,  # GDN linear attention = constant KV (not growing with context!)
        tool_limit=13,  # 9B compact tier: 13 flat single-purpose tools
        max_turns=24,
        thinking_mode=ThinkingMode.OFF,
        native_tool_format="qwen3",
        weights_gb=6.6,
    ),
    "qwen3-14b": ModelProfile(
        name="qwen3-14b",
        architecture=Architecture.DENSE,
        params_total=14.0,
        params_active=None,
        quantization="q4",
        reasoning_score=0.78,
        tool_call_reliability=0.80,
        max_context=65536,
        kv_per_token_mb=1.4,
        tool_limit=13,
        max_turns=24,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="qwen3",
        weights_gb=8.2,
    ),
    "qwen3.5-27b-claude-4.6-opus-reasoning-distilled": ModelProfile(
        name="qwen3.5-27b-claude-4.6-opus-reasoning-distilled",
        architecture=Architecture.GDN,
        params_total=27.0,
        params_active=None,
        quantization="q4",
        reasoning_score=0.9,
        tool_call_reliability=0.9,
        max_context=262144,
        kv_per_token_mb=0.08,
        tool_limit=19,
        max_turns=36,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="qwen3",
        weights_gb=16.5,
    ),
    "jackrong/qwen3.5-27b-claude-4.6-opus-reasoning-distilled": ModelProfile(
        name="jackrong/qwen3.5-27b-claude-4.6-opus-reasoning-distilled",
        architecture=Architecture.GDN,
        params_total=27.0,
        params_active=None,
        quantization="q4",
        reasoning_score=0.9,
        tool_call_reliability=0.9,
        max_context=262144,
        kv_per_token_mb=0.08,
        tool_limit=19,
        max_turns=36,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="qwen3",
        weights_gb=16.5,
    ),
    "qwen4-35b-a3b": ModelProfile(
        name="qwen4-35b-a3b",
        architecture=Architecture.MOE,
        params_total=35.0,
        params_active=3.0,
        quantization="q4",
        reasoning_score=0.92,
        tool_call_reliability=0.90,
        max_context=262144,
        kv_per_token_mb=0.02,  # 10/40 QSA KV layers x 2 kv_heads x 256 head_dim (~20 KiB/tok FP16)
        tool_limit=14,
        max_turns=36,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="qwen3",
        weights_gb=15.5,
    ),
    # The abliterated Qwen4 on the second local Basalt server (port 8081).
    # The conf is the OpenCode provider of the same name: context 300000;
    # the shape is the base model's, the abliteration changes no sizing.
    "qwen4-35b-a3b-abliterated": ModelProfile(
        name="qwen4-35b-a3b-abliterated",
        architecture=Architecture.MOE,
        params_total=35.0,
        params_active=3.0,
        quantization="q4",
        reasoning_score=0.92,
        tool_call_reliability=0.90,
        max_context=300000,
        kv_per_token_mb=0.02,
        tool_limit=14,
        max_turns=36,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="qwen3",
        weights_gb=15.5,
    ),
    "gemma-4-4b": ModelProfile(
        name="gemma-4-4b",
        architecture=Architecture.DENSE,
        params_total=4.0,
        params_active=None,
        quantization="q4",
        reasoning_score=0.65,
        tool_call_reliability=0.70,
        max_context=32768,
        kv_per_token_mb=1.0,
        tool_limit=13,
        max_turns=20,
        thinking_mode=ThinkingMode.OFF,
        native_tool_format="json",
        weights_gb=2.5,
    ),
    "gpt-4o": ModelProfile(
        name="gpt-4o",
        architecture=Architecture.DENSE,
        params_total=200.0,  # Unknown actual, estimate
        params_active=None,
        quantization="fp16",  # Cloud uses fp16/bfloat16
        reasoning_score=0.95,
        tool_call_reliability=0.95,
        max_context=128000,
        kv_per_token_mb=2.0,
        tool_limit=60,
        max_turns=80,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="json",
        weights_gb=0,  # Cloud: no local weights
    ),
    "claude": ModelProfile(
        name="claude",
        architecture=Architecture.DENSE,
        params_total=200.0,
        params_active=None,
        quantization="fp16",
        reasoning_score=0.95,
        tool_call_reliability=0.95,
        max_context=200000,
        kv_per_token_mb=2.0,
        tool_limit=60,
        max_turns=80,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="json",
        weights_gb=0,
    ),
    "llama-4-scout": ModelProfile(
        name="llama-4-scout",
        architecture=Architecture.MOE,
        params_total=109.0,
        params_active=17.0,
        quantization="q4",
        reasoning_score=0.88,
        tool_call_reliability=0.90,
        max_context=131072,
        kv_per_token_mb=1.8,
        tool_limit=18,
        max_turns=36,
        thinking_mode=ThinkingMode.AUTO,
        native_tool_format="json",
        weights_gb=None,
    ),
    "gpt-6": ModelProfile(
        name="gpt-6",
        architecture=Architecture.DENSE,
        params_total=500.0,
        params_active=None,
        quantization="fp16",
        reasoning_score=0.99,
        tool_call_reliability=0.98,
        max_context=200000,
        kv_per_token_mb=2.0,
        tool_limit=60,
        max_turns=100,
        thinking_mode=ThinkingMode.ON,
        native_tool_format="json",
        weights_gb=0,
    ),
    "claude-sonnet-4.6": ModelProfile(
        name="claude-sonnet-4.6",
        architecture=Architecture.DENSE,
        params_total=300.0,
        params_active=None,
        quantization="fp16",
        reasoning_score=0.98,
        tool_call_reliability=0.98,
        max_context=1000000,
        kv_per_token_mb=2.0,
        tool_limit=60,
        max_turns=100,
        thinking_mode=ThinkingMode.ON,
        native_tool_format="json",
        weights_gb=0,
    ),
    "gemini": ModelProfile(
        name="gemini-1.5-pro",
        architecture=Architecture.DENSE,
        params_total=300.0,
        params_active=None,
        quantization="fp16",
        reasoning_score=0.98,
        tool_call_reliability=0.98,
        max_context=1000000,
        kv_per_token_mb=2.0,
        tool_limit=60,
        max_turns=100,
        thinking_mode=ThinkingMode.ON,
        native_tool_format="json",
        weights_gb=0,
    ),
}


def get_model_profile(model_name: str, context_window: int = 0) -> ModelProfile:
    """Get ModelProfile for a model name.

    First checks primary profiles (exact match), then falls back to
    model_tiers.py classification with derived defaults.
    """
    name_lower = model_name.lower()

    # 1. Primary profile match (longest key first so specific models like
    # "claude-sonnet-4.6" are not shadowed by broader family keys like "claude")
    for key in sorted(_PRIMARY_PROFILES, key=len, reverse=True):
        if key in name_lower:
            return _PRIMARY_PROFILES[key]

    # 2. Fallback: derive from model_tiers
    tier = classify_model(model_name, context_window)

    # Derive profile from tier
    if tier == ModelTier.SMALL:
        params = 14
        kv = 1.2
        weights = 8.0
    elif tier == ModelTier.MEDIUM:
        params = 27
        kv = 1.6
        weights = 14.0
    elif tier == ModelTier.LARGE:
        params = 70
        kv = 2.0
        weights = 35.0
    else:  # FRONTIER
        params = 200
        kv = 2.0
        weights = 0  # Cloud

    return ModelProfile(
        name=model_name,
        architecture=Architecture.DENSE,
        params_total=params,
        quantization="q4" if weights > 0 else "fp16",
        max_context=context_window or (131072 if tier == ModelTier.MEDIUM else 32768),
        kv_per_token_mb=kv,
        tool_limit={  # type: ignore
            ModelTier.SMALL: 20,
            ModelTier.MEDIUM: 35,
            ModelTier.LARGE: 50,
            ModelTier.FRONTIER: 60,
        }[tier],
        max_turns={  # type: ignore
            ModelTier.SMALL: 25,
            ModelTier.MEDIUM: 40,
            ModelTier.LARGE: 60,
            ModelTier.FRONTIER: 80,
        }[tier],
        thinking_mode=ThinkingMode.AUTO,
        weights_gb=weights,
    )


def list_available_profiles() -> list[str]:
    """List all primary profile names."""
    return list(_PRIMARY_PROFILES.keys())

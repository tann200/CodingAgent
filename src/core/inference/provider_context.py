"""F10: Dynamic token budget helper.

Reads the active provider's `context_length` from providers.json and returns
a token budget appropriate for context-building (a configurable fraction of
the total context window), clamped to sane min/max values.

Also provides a model pricing table (TASK-18) used by TUI-09 to compute
per-run cost estimates.  Prices are in USD per 1 000 tokens — tuple is
(input_price_per_1k, output_price_per_1k).
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# TASK-18: Model pricing table — (input $/1k tokens, output $/1k tokens).
# Prices sourced from public provider documentation; update as needed.
_PRICING: dict[str, tuple[float, float]] = {
    # OpenAI (2025-2026 + legacy)
    "gpt-6": (0.005, 0.020),
    "gpt-5": (0.0025, 0.010),
    "gpt-4o": (0.0025, 0.010),
    "gpt-4o-mini": (0.00015, 0.0006),
    "gpt-4-turbo": (0.010, 0.030),
    "gpt-4": (0.030, 0.060),
    "gpt-3.5-turbo": (0.0005, 0.0015),
    "o4-mini": (0.0011, 0.0044),
    "o3": (0.002, 0.008),
    "o3-mini": (0.0011, 0.0044),
    "o1": (0.015, 0.060),
    "o1-mini": (0.003, 0.012),
    # Anthropic (2025-2026 + legacy)
    "claude-opus-4-6": (0.015, 0.075),
    "claude-opus-4.6": (0.015, 0.075),
    "claude-sonnet-4-6": (0.003, 0.015),
    "claude-sonnet-4.6": (0.003, 0.015),
    "claude-sonnet-4-5": (0.003, 0.015),
    "claude-sonnet-4.5": (0.003, 0.015),
    "claude-haiku-4-5": (0.0008, 0.004),
    "claude-3-5-sonnet-20241022": (0.003, 0.015),
    "claude-3-5-haiku-20241022": (0.0008, 0.004),
    "claude-3-opus-20240229": (0.015, 0.075),
    "claude-3-sonnet-20240229": (0.003, 0.015),
    "claude-3-haiku-20240307": (0.00025, 0.00125),
    # Google Gemini & Gemma (2025-2026 + legacy)
    "gemini-3.6-flash": (0.0003, 0.0012),
    "gemini-3.5-flash-lite": (0.000075, 0.0003),
    "gemini-3.5-flash": (0.00025, 0.001),
    "gemini-3.1-pro-preview": (0.00125, 0.005),
    "gemini-3.1-flash-lite": (0.000075, 0.0003),
    "gemini-2.5-pro": (0.00125, 0.005),
    "gemini-2.5-flash": (0.00015, 0.0006),
    "gemma-4-31b-it": (0.0001, 0.0002),
    "gemma-4-26b-a4b-it": (0.00008, 0.00016),
    "gemini-1.5-pro": (0.00125, 0.005),
    "gemini-1.5-flash": (0.000075, 0.0003),
    "gemini-2.0-flash": (0.0001, 0.0004),
    # Groq / Open-weight (2025-2026 + legacy)
    "qwen/qwen3.8-27b": (0.0003, 0.0006),
    "openai/gpt-oss-120b": (0.0005, 0.001),
    "openai/gpt-oss-20b": (0.0001, 0.0002),
    "llama-3.3-70b-versatile": (0.00059, 0.00079),
    # Mistral
    "mistral-large-latest": (0.002, 0.006),
    "mistral-small-latest": (0.0002, 0.0006),
    # Meta / open-weight (OpenRouter pricing)
    "meta-llama/llama-3.1-70b-instruct": (0.0009, 0.0009),
    "meta-llama/llama-3.1-8b-instruct": (0.0001, 0.0001),
    # DeepSeek
    "deepseek/deepseek-chat": (0.00014, 0.00028),
    "deepseek/deepseek-r1": (0.00055, 0.00219),
    # Qwen
    "qwen/qwen-2.5-72b-instruct": (0.0009, 0.0009),
}

# Fallback rate used when the model is not in _PRICING.
_DEFAULT_INPUT_PRICE_PER_1K = 0.001  # $0.001 / 1k input tokens
_DEFAULT_OUTPUT_PRICE_PER_1K = 0.003  # $0.003 / 1k output tokens


def estimate_cost_usd(
    input_tokens: int,
    output_tokens: int,
    model: str = "",
) -> float:
    """Estimate the USD cost of a model call.

    Looks up *model* in ``_PRICING``.  If not found, applies a conservative
    fallback rate.  Returns a float rounded to 6 decimal places.

    Args:
        input_tokens:  Number of prompt / input tokens consumed.
        output_tokens: Number of completion / output tokens generated.
        model:         Model identifier string (case-sensitive, matched against
                       ``_PRICING`` keys).

    Returns:
        Estimated cost in USD.
    """
    # Try exact match first, then partial/prefix match for versioned IDs.
    price = _PRICING.get(model)
    if price is None:
        for key, val in _PRICING.items():
            if model.startswith(key) or key.startswith(model):
                price = val
                break
    if price is None:
        price = (_DEFAULT_INPUT_PRICE_PER_1K, _DEFAULT_OUTPUT_PRICE_PER_1K)

    input_price, output_price = price
    cost = (input_tokens / 1000.0) * input_price + (
        output_tokens / 1000.0
    ) * output_price
    return round(cost, 6)


_DEFAULT_CONTEXT_LENGTH = 32768

# Model-type dependent default context windows (CTX-BY-MODEL).
# Used ONLY when neither the live probe (set_active_context_length) nor a
# providers.json ``context_length`` entry exists.  Previously every model
# shared the generic 32K fallback, which under-budgeted 14–70B class models
# before the first probe.  Values mirror the runtime policy windows plus the
# 128K floor needed so the tier fraction still yields the 100K minimum
# usable budget (0.75 × 131,072 ≈ 98K, lifted to 100K by the tier floor).
_TIER_DEFAULT_CONTEXT_WINDOW: dict[str, int] = {
    "small": 32_768,  # 7–14B class
    "medium": 131_072,  # 14–70B class (Qwen4-35B, Gemma 4 26B A4B, Llama 4 Scout)
    "large": 262_144,  # >70B class
    "frontier": 262_144,  # cloud frontier / Gemma 4 31B
}
_NANO_DEFAULT_CONTEXT_WINDOW = 16_384  # sub-8.5B edge models (matches NANO policy)

# Cache of model-id → default window so repeated prompt builds do not
# re-read UserPrefs / re-classify on every turn.
_model_default_ctx_cache: dict[str, int] = {}

_PROVIDERS_SEARCH_PATHS = [
    Path(__file__).parent.parent.parent / "config" / "providers.json",
    Path(__file__).parent.parent.parent.parent / "config" / "providers.json",
]

# LIVE-CTX: Runtime override set by the provider.context_window event handler
# when the models endpoint returns the actual loaded context length.  Takes
# precedence over providers.json so that get_context_budget() reflects reality
# rather than a static config value.
_live_context_length: int = 0
_live_context_provider: str = ""
_context_lock = threading.Lock()


def set_active_context_length(length: int, provider_id: str = "") -> None:
    """Override the active context length with a live value from the models endpoint.

    Called by the TUI bridge (and any other subscriber of the
    ``provider.context_window`` event) as soon as the real loaded context length
    is known.  A value of 0 or negative clears the override so the file-based
    fallback is used again.

    Args:
        length:     Context window size in tokens.
        provider_id: Identifier of the provider that reported this length, so
                     callers can detect stale values from a previous provider.
    """
    global _live_context_length, _live_context_provider
    with _context_lock:
        _live_context_length = max(0, int(length))
        _live_context_provider = provider_id
        logger.debug(
            f"provider_context: live context length set to {_live_context_length} "
            f"for provider '{provider_id}'"
        )


def _model_type_default_context_length() -> int:
    """Return the model-type dependent default context window.

    CTX-BY-MODEL: derives the pre-probe fallback window from the active
    model's capability tier instead of returning the generic 32K constant
    for every model.  Falls back to ``_DEFAULT_CONTEXT_LENGTH`` when the
    model id is unknown or classification fails (fail-open to the old
    behaviour, never fail-closed on budgeting).
    """
    try:
        from src.core.inference.model_tiers import classify_model, is_nano_model
        from src.core.inference.thinking_utils import get_active_model_id

        model_id = str(get_active_model_id() or "").strip()
        if not model_id:
            return _DEFAULT_CONTEXT_LENGTH
        cached = _model_default_ctx_cache.get(model_id)
        if cached:
            return cached
        if is_nano_model(model_id):
            window = _NANO_DEFAULT_CONTEXT_WINDOW
        else:
            tier = classify_model(model_id)
            window = _TIER_DEFAULT_CONTEXT_WINDOW.get(
                str(tier.value).lower(), _DEFAULT_CONTEXT_LENGTH
            )
        _model_default_ctx_cache[model_id] = window
        return window
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("provider_context: model-type default lookup failed: %s", exc)
        return _DEFAULT_CONTEXT_LENGTH


def _load_active_context_length(provider_id: str = "") -> int:
    """Return the context_length of the active provider, or a sensible default.

    Prefers the live value set by ``set_active_context_length()`` (populated
    from the models endpoint at runtime) over the static providers.json entry.

    Args:
        provider_id: Expected provider identifier.  If provided and does not
                     match the stored provider, the live override is treated as
                     stale and the file-based fallback is used.
    """
    # LIVE-CTX: prefer runtime value from models endpoint
    with _context_lock:
        if _live_context_length > 0:
            if not provider_id or _live_context_provider == provider_id:
                return _live_context_length
            logger.debug(
                f"provider_context: live context length was set by "
                f"'{_live_context_provider}' but caller expects '{provider_id}'; "
                f"falling back to providers.json"
            )

    selected_provider = provider_id.strip().lower().replace(" ", "_").replace("-", "_") if provider_id else ""
    if not selected_provider:
        try:
            from src.core.user_prefs import UserPrefs

            prefs = UserPrefs.load()
            sp = getattr(prefs, "selected_model_provider", None)
            if sp:
                selected_provider = str(sp).strip().lower().replace(" ", "_").replace("-", "_")
        except Exception:
            pass

    for path in _PROVIDERS_SEARCH_PATHS:
        if path.exists():
            try:
                from src.core.inference.provider_schema import load_providers_file

                data = load_providers_file(path)
                # Canonical nested on-disk shape normalizes to a flat list;
                # prefer matching provider_id / UserPrefs, then explicit
                # active: true, before falling back to first entry.
                if data:
                    if selected_provider:
                        for provider in data:
                            if not isinstance(provider, dict):
                                continue
                            pname = str(provider.get("name") or "").strip().lower().replace(" ", "_").replace("-", "_")
                            ptype = str(provider.get("type") or "").strip().lower().replace(" ", "_").replace("-", "_")
                            if selected_provider in (pname, ptype):
                                ctx = provider.get("context_length")
                                if isinstance(ctx, int) and ctx > 0:
                                    return ctx
                                break
                    for provider in data:
                        if isinstance(provider, dict) and provider.get("active"):
                            ctx = provider.get("context_length")
                            if isinstance(ctx, int) and ctx > 0:
                                logger.debug(
                                    f"provider_context: active provider "
                                    f"'{provider.get('name')}' context_length={ctx}"
                                )
                                return ctx
                    # No explicit active flag — use first entry
                    if data and isinstance(data[0], dict):
                        ctx = data[0].get("context_length")
                        if isinstance(ctx, int) and ctx > 0:
                            return ctx
            except Exception as exc:
                logger.debug(f"provider_context: failed to load {path}: {exc}")
    # CTX-BY-MODEL: model-type dependent fallback instead of a flat 32K.
    return _model_type_default_context_length()


def get_live_context_window(provider_id: str = "") -> int:
    """Return the runtime-reported context window, or ``0`` when unavailable.

    Unlike :func:`get_actual_context_window`, this never falls back to
    ``providers.json`` or a hard-coded default.  Callers that need to avoid
    changing behavior when no live probe has run should prefer this helper.
    A non-empty *provider_id* that does not match the reporting provider is
    treated as stale and returns ``0``.
    """
    with _context_lock:
        if _live_context_length <= 0:
            return 0
        if not provider_id or _live_context_provider == provider_id:
            return _live_context_length
    return 0


def resolve_effective_context_window(
    *,
    explicit: int = 0,
    adapter: Any = None,
    provider_id: str = "",
    model: str = "",
    fallback: int = 0,
    include_configured: bool = False,
) -> tuple[int, str]:
    """Resolve one effective context window and report its source.

    Precedence is explicit override, adapter live probe, runtime live override,
    static providers.json (only when *include_configured* is true), then
    *fallback*.  Callers should persist the returned source in diagnostics when
    exact parity matters.
    """
    try:
        explicit_ctx = int(explicit or 0)
    except (TypeError, ValueError):
        explicit_ctx = 0
    if explicit_ctx > 0:
        return explicit_ctx, "explicit"

    if adapter is not None and hasattr(adapter, "get_loaded_context_length"):
        try:
            adapter_ctx = int(adapter.get_loaded_context_length(model) or 0)
        except TypeError:
            try:
                adapter_ctx = int(adapter.get_loaded_context_length() or 0)
            except Exception:
                adapter_ctx = 0
        except Exception:
            adapter_ctx = 0
        if adapter_ctx > 0:
            return adapter_ctx, "adapter"

    live_ctx = get_live_context_window(provider_id)
    if live_ctx > 0:
        return live_ctx, "live"

    if include_configured:
        configured = _load_active_context_length(provider_id)
        if configured > 0:
            return configured, "configured"

    try:
        fallback_ctx = int(fallback or 0)
    except (TypeError, ValueError):
        fallback_ctx = 0
    return fallback_ctx, "fallback"


def get_actual_context_window() -> int:
    """Return the raw context window size of the active provider.

    Unlike ``get_context_budget()``, this does NOT apply a fraction or an
    upper cap.  Use this for overflow detection where the goal is to know
    whether the prompt is approaching the hard limit, not the soft budget.

    OP-4: replaces ``get_context_budget()`` in the overflow-detection path of
    perception_node so that 200K-window models correctly detect overflow at
    ~196K tokens instead of the 131K cap that ``get_context_budget`` imposes.
    """
    return _load_active_context_length()


# P3-F: Per-tier context fractions.
# Gemma 4 26B A4B has 256K context - more room for prompt.
# SMALL: 60% (16K of 16K), MEDIUM: 75% (192K of 256K), LARGE: 80%.
_TIER_CONTEXT_FRACTION: dict[str, float] = {
    "nano": 0.55,  # <=7B / 8–16K ctx
    "compact": 0.60,  # 7–14B / 16–32K ctx
    "small": 0.60,  # 7–14B / 16K ctx
    "standard": 0.75,  # 14–70B / 32–256K ctx
    "medium": 0.75,  # 256K ctx (Gemma 4 26B A4B)
    "large": 0.80,  # 256K+ ctx
    "frontier": 0.80,  # cloud / 200K+ ctx
}

# CTX-BY-MODEL: minimum USABLE context budget per tier.  100K is the smallest
# budget that is practically useful for large-window models; nano/compact/small
# tiers keep the generic 6,000 floor because their models cannot support 100K.
# The floor is only honoured when the active window can actually support it
# (see ``get_context_budget``), so small real windows are never over-budgeted.
_TIER_MIN_BUDGET: dict[str, int] = {
    "standard": 100_000,
    "medium": 100_000,
    "large": 100_000,
    "frontier": 100_000,
}

# Headroom fraction kept for output/response reserve when the tier floor is
# applied, so the floor can never consume the whole window.
_TIER_FLOOR_HEADROOM = 0.85


def get_context_budget(
    fraction: float = 0.65,
    min_tokens: int = 6000,
    max_tokens: int = 262144,  # 256K for Gemma 4 26B A4B
    model_tier: str = "",
) -> int:
    """
    Return a token budget for context-building based on the active provider's
    context window.

    Prefers the live context length reported by the models endpoint (set via
    ``set_active_context_length()``) over the static providers.json value.

    P3-F: When *model_tier* is provided, overrides *fraction* with the
    tier-specific value from ``_TIER_CONTEXT_FRACTION`` so that SMALL models
    get a smaller budget than LARGE models that have 256K tokens to work with.

    fraction   — default fraction when model_tier is absent or unknown (0.65)
    min_tokens — lower clamp (guarantees a usable minimum even for tiny models)
    max_tokens — upper clamp (avoids bloated prompts for very large context windows)
    model_tier — optional tier string (e.g. "small", "medium", "frontier")

    CTX-BY-MODEL: when *model_tier* maps to a ``_TIER_MIN_BUDGET`` entry
    (standard/medium/large/frontier → 100K minimum usable), the floor is
    raised to that value — but only when the active context window is at
    least 100K, capped at 85% of the window so output headroom survives.
    Tiers absent from the table (nano/compact/small) keep the caller's
    ``min_tokens`` unchanged.
    """
    tier_key = model_tier.lower() if model_tier else ""
    if tier_key:
        fraction = _TIER_CONTEXT_FRACTION.get(tier_key, fraction)
    ctx_len = _load_active_context_length()
    budget = int(ctx_len * fraction)
    tier_floor = _TIER_MIN_BUDGET.get(tier_key, 0) if tier_key else 0
    if tier_floor > 0 and ctx_len >= tier_floor:
        tier_floor = min(tier_floor, int(ctx_len * _TIER_FLOOR_HEADROOM))
        min_tokens = max(min_tokens, tier_floor)
    return max(min_tokens, min(budget, max_tokens))


# OPT-03: Single-source response reserve and output-cap clamping (modeled on
# localharness's context reserve contract, with a strictly monotonic curve).
RESPONSE_RESERVE_TOKENS: int = 4096
_MIN_PROMPT_FLOOR_TOKENS: int = 1024


def response_reserve(
    max_context_tokens: int,
    max_response_tokens: int | None = None,
) -> int:
    """Return the output-token reserve held back from *max_context_tokens*.

    This is the single canonical planning reserve so prompt builders,
    compactors, and request builders never double-subtract output headroom:

    * Non-positive windows reserve ``0``.
    * Small windows scale monotonically at ``max_context_tokens // 4`` (floored
      at ``256``), capped so at least ``1,024`` tokens survive for the prompt
      when ``max_context_tokens > 1,024``.
    * Windows ``>= 16,384`` reserve at least ``RESPONSE_RESERVE_TOKENS``
      (4,096) and grow to accommodate an explicit ``max_response_tokens`` cap,
      bounded at ``max_context_tokens // 2`` so history always retains at least
      half the window.
    """
    if max_context_tokens <= 0:
        return 0
    prompt_cap = max(0, max_context_tokens - _MIN_PROMPT_FLOOR_TOKENS)
    if prompt_cap == 0:
        return min(max_context_tokens // 4, max_context_tokens)
    base_reserve = min(RESPONSE_RESERVE_TOKENS, max(256, max_context_tokens // 4))
    if max_context_tokens >= 16_384 and max_response_tokens and max_response_tokens > 0:
        wanted = max(base_reserve, int(max_response_tokens))
        return min(wanted, max_context_tokens // 2, prompt_cap)
    return min(base_reserve, prompt_cap)


def clamp_response_tokens(
    max_context_tokens: int,
    configured_max_tokens: int | None,
) -> int | None:
    """Clamp a configured per-request ``max_tokens`` so ``prompt + max_tokens`` fits.

    * ``None`` in -> ``None`` out (uncapped requests remain uncapped).
    * Unknown/non-positive windows or non-positive caps are returned unchanged.
    * Otherwise caps *configured_max_tokens* to ``response_reserve(...)`` so
      strict servers (vLLM, Ollama, LM Studio) never reject requests with 400
      when ``max_tokens`` exceeds the reserved output headroom.
    """
    if configured_max_tokens is None or configured_max_tokens <= 0:
        return configured_max_tokens
    if max_context_tokens <= 0:
        return configured_max_tokens
    reserve = response_reserve(max_context_tokens, configured_max_tokens)
    if reserve <= 0:
        return configured_max_tokens
    return min(int(configured_max_tokens), reserve)

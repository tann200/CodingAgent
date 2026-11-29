"""Deterministic, advisory-only quality-card profiles.

Profiles change only how much installed-bundle guidance is injected into a
prompt.  They never change phase selection, permissions, verification verdicts,
settlement, or tool budgets, and workspace configuration may not select one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping, Optional

QualityProfile = Literal["minimal", "standard", "strict"]


@dataclass(frozen=True)
class ProfileRule:
    """Fixed rendering rule for one advisory profile."""

    name: QualityProfile
    brief: bool
    acceptance_footer: bool
    token_cap: int


_PROFILE_RULES: Mapping[QualityProfile, ProfileRule] = {
    "minimal": ProfileRule("minimal", brief=True, acceptance_footer=False, token_cap=120),
    "standard": ProfileRule("standard", brief=False, acceptance_footer=False, token_cap=240),
    "strict": ProfileRule("strict", brief=False, acceptance_footer=True, token_cap=320),
}

_FALLBACKS: Mapping[QualityProfile, tuple[QualityProfile, ...]] = {
    "minimal": ("minimal",),
    "standard": ("standard", "minimal"),
    "strict": ("strict", "standard", "minimal"),
}

_POLICY_TIER_DEFAULT: Mapping[str, QualityProfile] = {
    "nano": "minimal",
    "compact": "minimal",
    "standard": "standard",
    "frontier": "strict",
}

_MODEL_TIER_DEFAULT: Mapping[str, QualityProfile] = {
    "nano": "minimal",
    "small": "minimal",
    "compact": "minimal",
    "medium": "standard",
    "standard": "standard",
    "large": "strict",
    "frontier": "strict",
}


def normalize_quality_profile(value: Any) -> Optional[QualityProfile]:
    """Return a known profile name or None; unknown values fail closed."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    if normalized in _PROFILE_RULES:
        return normalized  # type: ignore[return-value]
    return None


def quality_profile_for_policy_tier(policy_tier: Any) -> QualityProfile:
    """Return the deterministic default for a policy tier."""
    key = str(policy_tier or "").strip().lower()
    return _POLICY_TIER_DEFAULT.get(key, "standard")


def quality_profile_for_model_tier(model_tier: Any) -> QualityProfile:
    """Compatibility default when no explicit runtime profile is available."""
    key = str(model_tier or "").strip().lower()
    return _MODEL_TIER_DEFAULT.get(key, "standard")


def profile_rule(profile: Any) -> ProfileRule:
    """Return the fixed rule for a valid profile, defaulting to standard."""
    normalized = normalize_quality_profile(profile) or "standard"
    return _PROFILE_RULES[normalized]


def profile_fallbacks(profile: Any) -> tuple[QualityProfile, ...]:
    """Return bounded fallback order for a valid profile."""
    normalized = normalize_quality_profile(profile) or "standard"
    return _FALLBACKS[normalized]


def quality_profile_from_runtime_policy(
    runtime_policy: Any, orchestrator: Any = None
) -> QualityProfile:
    """Read the resolved profile from a runtime policy mapping or dataclass."""
    value = None
    if isinstance(runtime_policy, Mapping):
        value = runtime_policy.get("quality_profile")
    else:
        value = getattr(runtime_policy, "quality_profile", None)
    normalized = normalize_quality_profile(value)
    if normalized is not None:
        return normalized
    tier = None
    if isinstance(runtime_policy, Mapping):
        tier = runtime_policy.get("policy_tier")
    else:
        tier = getattr(runtime_policy, "policy_tier", None)
    if tier is None and orchestrator is not None:
        tier = getattr(orchestrator, "policy_tier", None)
    return quality_profile_for_policy_tier(tier)


def resolve_quality_profile(
    *,
    explicit: Any = None,
    model_override: Any = None,
    provider_override: Any = None,
    global_override: Any = None,
    policy_tier: Any = None,
) -> QualityProfile:
    """Resolve trusted overrides in precedence order, then tier default."""
    for candidate in (explicit, model_override, provider_override, global_override):
        normalized = normalize_quality_profile(candidate)
        if normalized is not None:
            return normalized
    return quality_profile_for_policy_tier(policy_tier)

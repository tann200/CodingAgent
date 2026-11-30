"""Deterministic advisory quality profiles for installed-bundle cards."""

from __future__ import annotations

import pytest

from src.core.config_loader import UNTRUSTED_WORKSPACE_KEYS
from src.core.context.context_builder import SYSTEM_PROMPT_DYNAMIC_BOUNDARY, ContextBuilder
from src.core.context.quality_cards import quality_card
from src.core.context.quality_profiles import (
    normalize_quality_profile,
    profile_fallbacks,
    profile_rule,
    quality_profile_for_policy_tier,
    quality_profile_from_runtime_policy,
    resolve_quality_profile,
)
from src.core.orchestration.graph.runtime_policy import (
    COMPACT_RUNTIME_POLICY,
    FRONTIER_RUNTIME_POLICY,
    NANO_RUNTIME_POLICY,
    STANDARD_RUNTIME_POLICY,
)
from src.core.orchestration.graph.quality_phase import ordinary_phase
from src.core.orchestration.graph.quality_report import build_quality_report


def test_quality_profile_enum_rejects_unknown_values():
    assert normalize_quality_profile(" STRICT ") == "strict"
    assert normalize_quality_profile("unknown") is None
    assert normalize_quality_profile(None) is None


def test_quality_profile_defaults_and_precedence():
    assert quality_profile_for_policy_tier("nano") == "minimal"
    assert quality_profile_for_policy_tier("compact") == "minimal"
    assert quality_profile_for_policy_tier("standard") == "standard"
    assert quality_profile_for_policy_tier("frontier") == "strict"
    assert quality_profile_for_policy_tier("bogus") == "standard"

    assert resolve_quality_profile(
        explicit="strict",
        model_override="standard",
        provider_override="minimal",
        global_override="standard",
        policy_tier="frontier",
    ) == "strict"
    assert resolve_quality_profile(
        model_override="minimal", provider_override="strict", policy_tier="frontier"
    ) == "minimal"
    assert resolve_quality_profile(
        global_override="strict", policy_tier="compact"
    ) == "strict"
    assert resolve_quality_profile(
        model_override="bogus", policy_tier="frontier"
    ) == "strict"


def test_profile_renderers_are_deterministic_and_bounded():
    footer = "Compare each requested deliverable with observed evidence"
    minimal = quality_card("review", profile="minimal")
    standard = quality_card("review", profile="standard")
    strict = quality_card("review", profile="strict")

    assert minimal == quality_card("review", profile="minimal")
    assert len(minimal) < len(standard) < len(strict)
    assert footer not in minimal
    assert footer not in standard
    assert footer in strict

    assert profile_rule("minimal").token_cap == 120
    assert profile_rule("standard").token_cap == 240
    assert profile_rule("strict").token_cap == 320
    assert profile_fallbacks("strict") == ("strict", "standard", "minimal")


def test_prompt_injects_selected_profile_after_dynamic_boundary(tmp_path):
    cb = ContextBuilder(working_dir=str(tmp_path))

    def prompt(profile: str) -> str:
        return cb.build_prompt(
            "operational",
            [],
            "Review the change",
            [],
            [],
            model_tier="medium",
            quality_phase="review",
            quality_profile=profile,
            max_tokens=8000,
        )[0]["content"]

    standard = prompt("standard")
    strict = prompt("strict")
    standard_prefix, standard_suffix = standard.split(SYSTEM_PROMPT_DYNAMIC_BOUNDARY)
    strict_prefix, strict_suffix = strict.split(SYSTEM_PROMPT_DYNAMIC_BOUNDARY)
    assert standard_prefix == strict_prefix
    assert "Compare each requested deliverable with observed evidence" in strict_suffix
    assert "Compare each requested deliverable with observed evidence" not in standard_suffix


@pytest.mark.parametrize(("budget", "expected"), [(160, "strict"), (110, "standard"), (60, "minimal"), (20, None)])
def test_profile_budget_fallback_is_deterministic(tmp_path, monkeypatch, budget, expected):
    # Hold non-card context and tokenization constant across machines. Exercise
    # the real installed cards and budget selection, including omission.
    cb = ContextBuilder(working_dir=str(tmp_path), token_estimator=lambda text: len(text.split()))
    monkeypatch.setattr(cb, "_build_static_system_prefix", lambda **kwargs: "Base prompt")
    monkeypatch.setattr(cb, "_build_dynamic_prompt_parts", lambda **kwargs: [])
    prompt = cb.build_prompt(
        "operational",
        [],
        "Review the change",
        [],
        [],
        model_tier="medium",
        quality_phase="review",
        quality_profile="strict",
        max_tokens=budget,
    )[0]["content"]
    expected_card = "\n\n" + quality_card("review", profile=expected) if expected else ""
    assert prompt == "Base prompt" + expected_card


def test_runtime_policy_quality_profile_defaults_and_serialization():
    assert NANO_RUNTIME_POLICY.quality_profile == "minimal"
    assert COMPACT_RUNTIME_POLICY.quality_profile == "minimal"
    assert STANDARD_RUNTIME_POLICY.quality_profile == "standard"
    assert FRONTIER_RUNTIME_POLICY.quality_profile == "strict"
    assert FRONTIER_RUNTIME_POLICY.to_policy_dict()["quality_profile"] == "strict"
    assert quality_profile_from_runtime_policy(
        {"policy_tier": "nano", "quality_profile": "strict"}
    ) == "strict"
    assert quality_profile_from_runtime_policy({"policy_tier": "frontier"}) == "strict"


def test_phase_selection_and_report_shape_are_profile_independent():
    assert ordinary_phase("operational", "Review tests") == "review"
    report = build_quality_report({"verification_result": {}}, "no_open_snapshot")
    assert set(report) == {
        "verification",
        "checks",
        "validation_debt",
        "settlement",
        "modified_file_count",
    }


def test_workspace_config_cannot_select_quality_profile():
    for key in ("quality_profile", "model_quality_profiles"):
        assert key in UNTRUSTED_WORKSPACE_KEYS

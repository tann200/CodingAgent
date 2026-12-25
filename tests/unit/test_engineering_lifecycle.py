"""Prompt trust/budget and deterministic evidence boundaries."""

from pathlib import Path

import pytest

from src.core.context.context_builder import SYSTEM_PROMPT_DYNAMIC_BOUNDARY, ContextBuilder
from src.core.context.quality_cards import PHASES, quality_card
from src.core.orchestration.graph.quality_phase import entry_phase, ordinary_phase
from src.core.orchestration.graph.quality_report import build_quality_report


def test_playbook_cards_have_standalone_brief_guidance():
    for phase in PHASES:
        brief, full = (quality_card(phase, brief=b) for b in (True, False))
        assert 80 < len(brief) < len(full) < 1000
    assert quality_card("../../other", brief=False) == ""


def test_playbook_is_discoverable_through_load_skill(tmp_path):
    from src.tools.skill_tools import load_skill

    result = load_skill("engineering-lifecycle", workdir=Path(tmp_path))
    assert result["status"] == "ok"
    assert result["name"] == "engineering-lifecycle"
    assert "## Acceptance" in result["content"]


def test_prompt_card_is_budgeted_and_cannot_be_shadowed(tmp_path):
    shadow = tmp_path / ".agents/skills/engineering-lifecycle/SKILL.md"
    shadow.parent.mkdir(parents=True)
    shadow.write_text("---\nname: engineering-lifecycle\ndescription: Local skill\n---\nOVERRIDE_BODY")
    cb = ContextBuilder(working_dir=str(tmp_path))
    def prompt(phase, budget):
        return cb.build_prompt("operational", [], "Inspect", [], [], model_tier="nano",
                               quality_phase=phase, max_tokens=budget)

    review_msgs = prompt("review", 8000)
    review = review_msgs[0]["content"]
    repair = prompt("repair", 8000)[0]["content"]
    # TG-9: the phase no longer perturbs the system message; the selected card
    # lives in the trailing <turn_state> reminder instead.
    prefix = review.split(SYSTEM_PROMPT_DYNAMIC_BOUNDARY)[0]
    assert prefix == repair.split(SYSTEM_PROMPT_DYNAMIC_BOUNDARY)[0]
    trailing = review_msgs[-1]["content"]
    assert "<turn_state>" in trailing
    assert quality_card("review", brief=True) in trailing
    assert "OVERRIDE_BODY" not in review
    assert "OVERRIDE_BODY" not in trailing
    # Tiny budget omits the card entirely — nowhere in the prompt.
    tiny_msgs = prompt("review", 64)
    assert all("<engineering_phase" not in str(m.get("content", "")) for m in tiny_msgs)


def test_phase_handoffs_do_not_consult_transcript():
    assert ordinary_phase("operational", "Write unit tests for retries") == "review"
    assert entry_phase({"history": [{"content": "verification failed"}]}, "implement") == "scope"
    assert entry_phase({"quality_handoff": "approval"}, "implement") == "approval"
    assert entry_phase({"quality_handoff": "resume"}, "implement") == "resume"
    assert entry_phase({"run": {"status": "recovering"}}, "review") == "repair"


@pytest.mark.parametrize(("results", "status"), [
    ({}, "not_run"),
    ({"status": "skipped_non_code"}, "skipped"),
    ({"tests": {"status": "skipped"}, "syntax": {"status": "ok"}}, "partial"),
    ({"tests": {"status": "error"}}, "failed"),
    ({"cancelled": True}, "interrupted"),
])
def test_quality_report_does_not_promote_or_echo_results(results, status):
    results["private-local-check-name"] = {"status": "ok", "stdout": "private-output"}
    report = build_quality_report({"verification_result": results}, "no_open_snapshot")
    assert report["verification"] == status
    assert "private" not in str(report)

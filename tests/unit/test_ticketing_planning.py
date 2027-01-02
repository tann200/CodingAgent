"""AU-7: project-agnostic goal intake + planning — red-first pins.

Acceptance (docs/TASKLIST.md, AU-7): the planning prompt accepts any goal
domain (not just code), reads supplied materials (docs, specs, code)
before decomposing, self-determines required tools/additions/checks from
the goal + materials, produces quality-first acceptance criteria, and
asks no mid-run questions (blocks only on structural impossibility).  No
domain-specific hardcoding in the planning prompt.

The offline pins: the prompt builder lives in the plugin
(``src.plugins.ticketing.planning``), is domain-agnostic (a forbidden-
vocabulary walk), carries the spec's vocabulary, keeps the phrases the
existing driver/split tests pin, and its taught schema produces
tickets that pass ``validate_ticket_schema``.  The live half — the two
example goals actually producing the right tickets on qwen4 — is the
owner-gated AU-8 run; these pins are its offline contract.
"""

from __future__ import annotations

import pytest

from src.plugins.ticketing.planning import (
    PLANNING_PROMPT_RULES,
    TICKET_SCHEMA,
    build_planning_prompt,
)
from src.plugins.ticketing.schema import validate_ticket_schema

#: Domain-specific vocabulary the planning prompt must NOT hardcode:
#: the goal + materials decide the toolchain, not the prompt.
_FORBIDDEN_DOMAIN_VOCAB = [
    "pytest",
    "npm",
    "cargo",
    "jest",
    "pip install",
    "game engine",
    "typescript",
    "webpack",
]


def test_the_planning_prompt_is_domain_agnostic():
    prompt = build_planning_prompt("create a QA solution for this product", "/w")
    lowered = prompt.lower()
    offenders = [word for word in _FORBIDDEN_DOMAIN_VOCAB if word in lowered]
    assert offenders == [], f"domain-specific hardcoding: {offenders}"


def test_the_prompt_reads_supplied_materials_before_decomposing():
    rules = PLANNING_PROMPT_RULES
    assert "look at the project" in rules
    assert "supplied materials" in rules
    assert "docs, specs" in rules


def test_the_prompt_self_determines_tools_additions_and_checks():
    rules = PLANNING_PROMPT_RULES
    assert "tools, additions, checks" in rules
    assert "any domain, not only code" in rules


def test_the_prompt_demands_quality_first_criteria_and_no_questions():
    rules = PLANNING_PROMPT_RULES
    assert "quality-first" in rules
    assert "no questions mid-run" in rules.lower() or "no questions" in rules.lower()
    assert "structural impossibility" in rules
    assert "assumptions" in rules


def test_the_prompt_keeps_the_phrases_the_existing_tests_pin():
    prompt = build_planning_prompt("Ship feature X", "/w")
    # Pinned by test_ticket_loop_driver / test_ticket_loop_splits_work.
    assert "Ship feature X" in prompt
    assert "manage_todo" in prompt
    assert "acceptance_criteria" in prompt
    assert "verify" in prompt
    assert "look at the project" in prompt
    assert "Do not split a single fix" in prompt
    assert "must fail now" in prompt
    assert "Do NOT execute the work yet" in prompt


def test_the_rejection_correction_path_is_preserved():
    prompt = build_planning_prompt("Goal", "/w", rejection="steps[0] is a bare string")
    assert "REJECTED" in prompt
    assert "steps[0] is a bare string" in prompt
    assert "manage_todo" in prompt


def test_the_taught_schema_produces_valid_tickets():
    # The offline proxy for "planning run produces a valid ticket schema":
    # a ticket built with the taught vocabulary passes validation.
    step, err = _normalize(
        {
            "description": "Add a coverage gate",
            "acceptance_criteria": ["coverage >= 90%"],
            "verify": ["python -m pytest -q tests"],
            "evidence": "docs/coverage.md",
        }
    )
    assert err is None
    violations = validate_ticket_schema([step])
    assert violations == [], violations


def _normalize(raw):
    from src.plugins.ticketing.schema import normalize_ticket_step

    step, err = normalize_ticket_step(raw, 0)
    return step, err


def test_the_driver_and_the_shim_use_the_plugin_planning_module():
    from src.cli.ticket_loop import build_planning_prompt as shim_builder
    from src.plugins.ticketing import driver as driver_module

    assert driver_module.build_planning_prompt is build_planning_prompt
    assert shim_builder is build_planning_prompt


def test_the_schema_vocabulary_teaches_evidence():
    assert "evidence" in TICKET_SCHEMA

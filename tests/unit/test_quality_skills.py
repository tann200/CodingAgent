"""Q9: the three skills of the quality plan — test-design, security-review, bug-report.

Each is a bundled skill under ``src/config/agent-brain/skills/``, under 60
lines.  The old ``security_review`` skill is replaced, not doubled: its file
carries the new short security-review skill (up to the OWASP Top 10:2025,
with the questions of S2), and the section-to-category table in ``skill.py``
is updated with it.  The bug-report skill carries the seven fields of Q4.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.context.agent_brain_loading import discover_skills
from src.core.security.change_review.skill import _MOST_LINES, _STEP_OF, _SKILL, excerpt_for
from src.tools.skill_tools import load_skill

SKILLS_DIR = Path(__file__).resolve().parents[2] / "src" / "config" / "agent-brain" / "skills"

THREE = {
    "test_design": SKILLS_DIR / "test_design.md",
    "security_review": SKILLS_DIR / "security_review.md",
    "bug_report": SKILLS_DIR / "bug_report.md",
}


@pytest.mark.parametrize("name", sorted(THREE))
def test_the_three_skills_exist_and_are_small(name: str) -> None:
    path = THREE[name]
    assert path.is_file(), f"{name} skill is missing"
    text = path.read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 60, f"{name} skill is over 60 lines"
    assert text.startswith("---\n"), "the skill carries its front matter"
    assert f"name: {name}" in text
    body = text.split("---", 2)[-1]
    assert len(body.strip()) > 200, "the skill body is not a stub"


@pytest.mark.parametrize("name", ["test-design", "security-review", "bug-report"])
def test_the_skills_load_by_their_plan_names(name: str) -> None:
    result = load_skill(name)
    assert result["status"] == "ok", result
    assert len(result.get("description", "")) >= 15


def test_security_review_is_replaced_not_doubled() -> None:
    # One security skill, the new one: the old content is gone.
    security = [p for p in SKILLS_DIR.glob("*.md") if "security" in p.stem]
    assert [p.name for p in security] == ["security_review.md"]
    text = _SKILL.read_text(encoding="utf-8")
    assert "Map trust boundaries" not in text  # the old step 2 is replaced
    assert "Top 10:2025" in text
    # The questions of S2 ride in the skill, with their proof form.
    assert "SAFE |" in text and "OPEN |" in text
    assert "code rather than a comment" in text


def test_the_security_review_covers_the_top_ten() -> None:
    text = _SKILL.read_text(encoding="utf-8")
    for category in ("A01", "A02", "A03", "A04", "A05", "A07", "A08", "A09", "A10"):
        assert category in text, f"{category} is not in the skill"


def test_the_step_table_matches_the_new_skill() -> None:
    # Every category maps to a step that exists, and the excerpt carries it.
    from src.core.security.change_review.skill import _sections

    steps = {number for number, _ in _sections(_SKILL.read_text(encoding="utf-8"))}
    assert steps, "the skill has no numbered steps"
    for category, step in _STEP_OF.items():
        assert step in steps, f"{category} maps to a step the skill does not have"
    rights = excerpt_for(["A01 Broken Access Control"])
    assert "4. **Rights, sign-in and secrets" in rights
    assert "1. **Supply chain" not in rights  # the other steps do not ride
    everything = excerpt_for(["A01", "A02", "A03", "A04", "A05", "A07", "A08", "A09", "A10"])
    assert len(everything.splitlines()) <= _MOST_LINES == 30


def test_test_design_covers_its_three_topics() -> None:
    text = THREE["test_design"].read_text(encoding="utf-8").lower()
    assert "which level" in text
    assert "which cases" in text
    assert "how to name" in text
    assert "fail without the change" in text  # the proof gate of Q1


def test_bug_report_carries_the_seven_fields_of_q4() -> None:
    text = THREE["bug_report"].read_text(encoding="utf-8").lower()
    for field in ("steps", "expected", "seen", "proof", "smallest example", "where in the code", "how bad"):
        assert field in text, f"the bug-report skill does not name {field}"
    assert ".codingagent/bugs/" in text
    assert "--bugs" in text


def test_the_skills_are_in_the_catalog() -> None:
    catalog = discover_skills(SKILLS_DIR.parents[2])
    for name in ("test_design", "bug_report", "security_review"):
        assert name in catalog, f"{name} is not discovered"

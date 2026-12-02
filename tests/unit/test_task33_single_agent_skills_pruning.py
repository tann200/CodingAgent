"""TASK-33 tests: single-agent + skills architecture and flat toolsets."""

from __future__ import annotations

from pathlib import Path

from src.config.toolsets.loader import (
    get_tools_for_toolset,
    get_toolset_for_role,
    list_available_toolsets,
)
from src.core.context.agent_brain_loading import discover_skills
from src.core.orchestration.agent_brain import get_agent_brain_manager
from src.tools.skill_tools import load_skill

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_only_three_canonical_flat_toolsets_remain() -> None:
    assert list_available_toolsets() == ["compact-flat", "frontier-flat", "standard-flat"]
    toolsets_dir = _REPO_ROOT / "src" / "config" / "toolsets"
    for retired in ("analysis.yaml", "coding.yaml", "debug.yaml", "planning.yaml", "review.yaml"):
        assert not (toolsets_dir / retired).exists()

    assert "delegate_task" not in get_tools_for_toolset("compact-flat")
    assert "delegate_task" not in get_tools_for_toolset("standard-flat")
    assert "delegate_task" not in get_tools_for_toolset("frontier-flat")
    assert "load_skill" in get_tools_for_toolset("compact-flat")
    assert "load_skill" in get_tools_for_toolset("standard-flat")
    assert "load_skill" in get_tools_for_toolset("frontier-flat")

    assert get_toolset_for_role("coder") == "standard-flat"
    assert get_toolset_for_role("scout") == "compact-flat"
    assert get_toolset_for_role("frontier") == "frontier-flat"


def test_skills_cover_retired_role_personas_and_brain_fallback() -> None:
    catalog = discover_skills(_REPO_ROOT)
    for skill_name in ("code_review", "debug_checklist", "explore_codebase", "refactor", "security_review", "write_tests"):
        assert skill_name in catalog
        assert len(catalog[skill_name].description) >= 15

    # Kebab-case alias lookup works seamlessly
    assert load_skill("code-review")["status"] == "ok"
    assert load_skill("security-review")["status"] == "ok"
    assert load_skill("explore-codebase")["status"] == "ok"

    # Retired role prompts fall back cleanly in AgentBrainManager
    brain = get_agent_brain_manager()
    brain.reload()
    for retired_role in ("analyst", "debugger", "reviewer", "strategic"):
        compiled = brain.compile_system_prompt(retired_role)
        assert len(compiled) > 50

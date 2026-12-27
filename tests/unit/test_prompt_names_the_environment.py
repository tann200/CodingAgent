"""The prompt says where the run is and which commands work (FA26-40)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from src.core.context import workspace_bootstrap as wb
from src.core.context.agent_brain_loading import discover_skills, render_skill_catalog


def test_environment_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CODINGAGENT_COMMAND_CHAINS", raising=False)
    monkeypatch.setattr(wb, "_shell_operators_allowed", lambda: False)
    text = wb.build_workspace_bootstrap_summary(tmp_path)
    assert f"Working directory: {tmp_path.resolve().as_posix()}" in text
    assert "Git repository: no" in text
    assert {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux") in text
    assert "one command per call" in text and "&&" in text
    (tmp_path / ".git").mkdir()
    assert "Git repository: yes" in wb.build_workspace_bootstrap_summary(tmp_path)


def test_no_shell_rule_where_operators_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wb, "_shell_operators_allowed", lambda: True)
    assert "one command per call" not in wb.build_workspace_bootstrap_summary(tmp_path)


def test_bug_fix_guidance_in_the_standard_role() -> None:
    role = (Path(wb.__file__).parents[2] / "config/agent-brain/roles/operational.md").read_text(encoding="utf-8")
    assert "## Fixing a Bug" in role and "cause" in role


def test_own_maintenance_skills_are_listed_only_in_this_repository(tmp_path: Path) -> None:
    here = Path(wb.__file__).resolve().parents[3]
    for root, listed in ((tmp_path, False), (here, True)):
        text = render_skill_catalog(discover_skills(root), workdir=root)
        assert ("agent-runner-workflow" in text) is listed
        assert "debug_checklist" in text

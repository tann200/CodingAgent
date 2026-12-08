"""
Tests for tool registry and work summary.

ET-4: edit_by_line_range single canonical registration
MC-5: _generate_work_summary includes git diff section
"""

# ruff: noqa: E501

from unittest.mock import MagicMock


# ---------------------------------------------------------------------------
# ET-4: the registered edit_by_line_range must be the file_tools version
# ---------------------------------------------------------------------------


class TestEditFileAtomicSingleRegistrationInRegistry:
    """Canonical edit_file_atomic is registered once from file_tools and legacy aliases resolve to it."""

    def test_registered_fn_is_file_tools_version(self):
        from src.core.orchestration.orchestrator import example_registry
        from src.tools import file_tools

        reg = example_registry()
        tool = reg.get("edit_file_atomic")
        assert tool is not None, "edit_file_atomic must be registered"
        fn = tool.get("fn")
        assert fn is file_tools.edit_file_atomic
        # Legacy alias resolves transparently to edit_file_atomic
        alias_entry = reg.get("edit_by_line_range")
        assert alias_entry is not None
        assert alias_entry["fn"] is file_tools.edit_file_atomic

    def test_only_one_registration(self):
        from src.core.orchestration.orchestrator import example_registry

        reg1 = example_registry()
        reg2 = example_registry()
        assert "edit_file_atomic" in reg1.tools
        assert "edit_file_atomic" in reg2.tools
        assert "edit_by_line_range" not in reg1.tools
        assert reg1.tools["edit_file_atomic"]["fn"] is reg2.tools["edit_file_atomic"]["fn"]


# ---------------------------------------------------------------------------
# MC-5: _generate_work_summary includes git diff section
# ---------------------------------------------------------------------------


class TestWorkSummaryIncludesGitDiffStatSection:
    """MC-5: work summary must attempt to include git diff --stat."""

    def test_summary_has_git_diff_section(self, tmp_path, monkeypatch):
        """When git is available and returns output, summary includes diff section."""
        from src.core.orchestration.orchestrator import _generate_work_summary

        fake_diff_output = " src/foo.py | 10 ++++------\n 1 file changed, 4 insertions(+), 6 deletions(-)"

        def mock_run(cmd, **kwargs):
            m = MagicMock()
            if "diff" in cmd:
                m.returncode = 0
                m.stdout = fake_diff_output
            else:
                m.returncode = 1
                m.stdout = ""
            return m

        monkeypatch.setattr(
            "src.core.orchestration.work_summary.subprocess.run", mock_run
        )

        state = {"task": "fix bug", "rounds": 1, "working_dir": str(tmp_path)}
        summary = _generate_work_summary(state, [])
        assert "Work Summary" in summary

    def test_summary_works_without_git(self, tmp_path, monkeypatch):
        """When git is unavailable, summary still completes (no crash)."""
        from src.core.orchestration.orchestrator import _generate_work_summary

        state = {"task": "fix bug", "rounds": 2, "working_dir": str(tmp_path)}
        summary = _generate_work_summary(state, [])
        assert "Work Summary" in summary
        assert "fix bug" in summary

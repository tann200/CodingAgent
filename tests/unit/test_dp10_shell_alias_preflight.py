"""DP-10a revalidation: shell aliases cannot bypass preflight or dry-run gates.

The dated Nov-28 finding was that raw aliases (``run``/``shell``) skipped the
bash AST preflight and that case-corrected names skipped the dry-run blocked
tool set. Keep named regressions on both paths and on multi-path confinement,
with canonical and alias cases run in both orders against fresh state.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest


class _Registry:
    def __init__(self, entries: dict[str, dict]) -> None:
        self.tools = entries

    def get(self, name: str) -> dict | None:
        return self.tools.get(name)


def _orch(tmp_path: Path, tools: dict[str, dict], *, dry_run: bool) -> SimpleNamespace:
    from src.core.orchestration.tool_preflight import preflight_check_impl

    orch = SimpleNamespace(
        working_dir=str(tmp_path),
        _dry_run=dry_run,
        _dry_run_log=[],
        _BASH_DANGEROUS_PATTERNS=True,
        active_agent=None,
        permission_policy=SimpleNamespace(is_denied=lambda _name: False),
        tool_registry=_Registry(tools),
        explore_mode=False,
        plan_mode=None,
        _plan_mode_approved=None,
        _session_read_files=set(),
        _session_modified_files=set(),
        _affected_files=[],
    )
    orch.preflight_check = lambda call: preflight_check_impl(orch, call)
    return orch


_BASH_TOOLS = {"bash": {"side_effects": ["execute"]}}
_WRITE_TOOLS = {"write_file": {"side_effects": ["write"]}}
_RENAME_TOOLS = {"rename_file": {"side_effects": ["write"]}}


@pytest.mark.parametrize("order", ["canonical_first", "alias_first"])
def test_shell_alias_cannot_bypass_bash_preflight(tmp_path: Path, order: str) -> None:
    from src.core.orchestration.tool_preflight import preflight_check_impl

    names = ["bash", "run", "shell"] if order == "canonical_first" else ["shell", "run", "bash"]
    results = []
    for name in names:
        orch = _orch(tmp_path, _BASH_TOOLS, dry_run=False)
        results.append(
            preflight_check_impl(orch, {"name": name, "arguments": {"command": "rm -rf /"}})
        )
    assert all(result.get("ok") is False for result in results)
    assert all("bash command blocked" in result.get("error", "") for result in results)


@pytest.mark.parametrize("order", ["canonical_first", "alias_first"])
def test_alias_and_case_correction_stay_in_dry_run_blocked_set(
    tmp_path: Path, order: str
) -> None:
    from src.core.orchestration.tool_execution_pipeline import execute_tool_impl

    names = ["write_file", "write", "Write_File"] if order == "canonical_first" else ["Write_File", "write", "write_file"]
    results = []
    for name in names:
        orch = _orch(tmp_path, _WRITE_TOOLS, dry_run=True)
        result = execute_tool_impl(orch, {"name": name, "arguments": {"path": "notes.txt"}})
        results.append(result)

    assert all(result.get("status") == "dry_run" for result in results)
    assert all(result.get("would_call") == "write_file" for result in results)


@pytest.mark.parametrize("order", ["src_first", "dst_first"])
def test_both_path_keys_are_confined(tmp_path: Path, order: str) -> None:
    from src.core.orchestration.tool_preflight import preflight_check_impl

    args = (
        {"src_path": "a.py", "dst_path": "../../outside.py"}
        if order == "src_first"
        else {"dst_path": "../../outside.py", "src_path": "a.py"}
    )
    orch = _orch(tmp_path, _RENAME_TOOLS, dry_run=False)
    result = preflight_check_impl(orch, {"name": "rename_file", "arguments": args})

    assert result.get("ok") is False
    assert "outside working directory" in result.get("error", "")

"""FA26-15: a test that failed the same way before the edit must not reject it.

Every case runs the real ``verification_node`` with a real step journal and a
real pytest run in a comparison copy.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional
from unittest.mock import patch

import pytest

from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.orchestration.graph.validation_authority import ValidationDebtTracker
from src.core.orchestration.rollback_manager import RollbackManager

_APP = "def add(a, b):\n    return a - b\n\n\ndef neg(a):\n    return -a\n"
_FIXED = _APP.replace("a - b", "a + b")
_TASK = "Fix the wrong result of adding two numbers."
_TESTS = (
    "import app\n\n\n"
    "def test_sum():\n    assert app.add(1, 2) == 3\n\n\n"
    "def test_neg():\n    assert app.neg(2) == -2\n\n\n"
    "def test_platform_only():\n    assert 'linux' == 'windows'\n"
)


@pytest.fixture(autouse=True)
def _allow_host_without_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.tools.sandbox._ALLOW_UNENFORCED", True)


async def _verify(
    tmp_path: Path, *, edited: str = _FIXED, tests: str = _TESTS, module: str = "app.py",
    recoveries: int = 1, task: str = _TASK, journal: bool = True,
    extra: Optional[Dict[str, str]] = None, edited_test: Optional[str] = None,
    debt: Any = None,
) -> Dict[str, Any]:
    ws = tmp_path.resolve() / "ws"
    files = {
        "pyproject.toml": '[project]\nname = "w"\nversion = "0.1"\n',
        module: _APP, "tests/test_app.py": tests, **(extra or {}),
    }
    for name, text in files.items():
        (ws / name).parent.mkdir(parents=True, exist_ok=True)
        (ws / name).write_text(text, encoding="utf-8", newline="\n")
    manager = RollbackManager(str(ws), private=True)
    captured = [module] if journal else ["pyproject.toml"]
    modified = [str(ws / module)]
    if edited_test is not None:
        captured.append("tests/test_app.py")
        modified.append(str(ws / "tests/test_app.py"))
    step = manager.capture_preimages(captured, step_id="step_1")
    (ws / module).write_text(edited, encoding="utf-8", newline="\n")
    if edited_test is not None:
        (ws / "tests/test_app.py").write_text(edited_test, encoding="utf-8", newline="\n")
    orch = SimpleNamespace(
        working_dir=str(ws), rollback_manager=manager,
        _step_snapshot_id=step, _current_snapshot_id=None,
        _session_modified_files=set(modified),
    )
    if debt is not None:
        orch._validation_debt_tracker = debt
    state = {
        "working_dir": str(ws), "modified_files": modified, "task": task,
        "current_plan": [{"description": "fix"}], "current_step": 0,
        "runtime": {"policy": {"verification_mode": "targeted"}},
        "last_result": {"status": "ok", "path": modified[0]},
        "last_tool_name": "edit_file_atomic", "model_tier": "standard",
        "run": {"recoveries": recoveries},
    }
    with patch(
        "src.core.orchestration.graph.nodes.verification_node._resolve_orchestrator",
        return_value=orch,
    ):
        result = await verification_node(state, config={})
    assert not list(ws.glob(".codingAgent/before-*")), "comparison copy was left behind"
    return result


def _tests(result: Dict[str, Any]) -> Dict[str, Any]:
    return dict(result["verification_result"]["tests"])


@pytest.mark.asyncio
async def test_old_failure_is_reported_as_skipped_and_does_not_block(tmp_path: Path) -> None:
    result = await _verify(tmp_path)
    assert result["verification_passed"] is True, result["verification_result"]
    assert _tests(result)["status"] == "skipped"  # never shown as passed
    assert _tests(result)["preexisting_failures"] == ["tests/test_app.py::test_platform_only"]


@pytest.mark.asyncio
async def test_agent_is_told_once_before_the_failure_is_accepted(tmp_path: Path) -> None:
    result = await _verify(tmp_path, recoveries=0)
    assert result["verification_passed"] is False
    assert result["verification_result"]["step_rollback"]["deferred"] is True
    feedback = result["history"][-1]["content"]
    assert "the same without your edits" in feedback
    assert "test_platform_only" in feedback


@pytest.mark.asyncio
async def test_old_unimportable_test_file_does_not_block(tmp_path: Path) -> None:
    result = await _verify(
        tmp_path, tests="import app\nimport not_installed_pkg_xyz\n\n\ndef test_a():\n    assert app\n")
    assert result["verification_passed"] is True, result["verification_result"]
    assert _tests(result)["preexisting_failures"] == ["tests/test_app.py"]


@pytest.mark.asyncio
async def test_new_failure_blocks(tmp_path: Path) -> None:
    result = await _verify(tmp_path, edited=_FIXED.replace("return -a", "return a"))
    assert result["verification_passed"] is False
    assert _tests(result)["status"] == "fail"


@pytest.mark.asyncio
async def test_changed_error_blocks(tmp_path: Path) -> None:
    # test_sum fails before (-1 == 3) and after (2 == 3): not the same failure.
    result = await _verify(tmp_path, edited=_APP.replace("a - b", "a * b"))
    assert result["verification_passed"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("task", [
    "Make test_platform_only pass.", "Fix the failures in tests/test_app.py.",
])
async def test_test_named_in_the_task_blocks(tmp_path: Path, task: str) -> None:
    result = await _verify(tmp_path, task=task)
    assert result["verification_passed"] is False


@pytest.mark.asyncio
async def test_test_changed_by_the_session_blocks(tmp_path: Path) -> None:
    result = await _verify(tmp_path, edited_test=_TESTS + "\n# touched\n")
    assert result["verification_passed"] is False


@pytest.mark.asyncio
async def test_missing_pre_edit_content_blocks(tmp_path: Path) -> None:
    result = await _verify(tmp_path, journal=False)
    assert result["verification_passed"] is False


@pytest.mark.asyncio
async def test_src_layout_compares_against_the_old_source(tmp_path: Path) -> None:
    result = await _verify(tmp_path, module="src/app.py")
    # test_sum passes now and failed before: only the old failure remains.
    assert _tests(result).get("preexisting_failures") == ["tests/test_app.py::test_platform_only"]
    assert result["verification_passed"] is True


@pytest.mark.asyncio
async def test_copy_that_imports_the_edited_code_blocks(tmp_path: Path) -> None:
    # The edit breaks neg().  A comparison that imported the edited module would
    # see the same failure "before" and wrongly accept it.
    real = str((tmp_path / "ws" / "lib").resolve())
    result = await _verify(
        tmp_path, module="lib/app.py", edited=_FIXED.replace("return -a", "return a"),
        extra={"tests/conftest.py": f"import sys\n\nsys.path.insert(0, {real!r})\n"})
    assert result["verification_passed"] is False
    assert "preexisting_failures" not in _tests(result)


@pytest.mark.asyncio
async def test_unpaid_red_debt_still_blocks(tmp_path: Path) -> None:
    debt = ValidationDebtTracker()
    debt.record_command("python -m pytest tests/test_app.py", passed=False, exit_code=1)
    debt.record_mutation()
    assert debt.unpaid_debt()
    result = await _verify(tmp_path, debt=debt)
    assert result["verification_passed"] is False
    assert debt.unpaid_debt()

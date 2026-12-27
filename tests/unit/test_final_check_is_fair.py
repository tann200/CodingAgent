"""The check after a run fails only for reasons that lie in the change (FA26-53).

pytest-440 on d4bf2ea, 2026-12-27: the model had finished in two runs that scored 0.
The final check failed, the turns ran out, and the edits were undone.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import patch

import pytest

from src.core.orchestration.graph.nodes.verification_helpers import discover_targeted_pytest_files
from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.orchestration.graph.quality_steps import missing_steps
from src.core.orchestration.rollback_manager import RollbackManager
from src.core.orchestration.whole_suite import refuse_whole_suite

_CACHE = ".pytest_cache/v/cache/lastfailed"


@pytest.fixture(autouse=True)
def _allow_host_without_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.tools.sandbox._ALLOW_UNENFORCED", True)


async def _verify(ws: Path, files: Dict[str, str], last_failed: Dict[str, bool]) -> Dict[str, Any]:
    files = {"pyproject.toml": '[project]\nname = "w"\nversion = "0.1"\n',
             "app.py": "def add(a, b):\n    return a - b\n", _CACHE: json.dumps(last_failed), **files}
    for name, text in files.items():
        (ws / name).parent.mkdir(parents=True, exist_ok=True)
        (ws / name).write_text(text, encoding="utf-8", newline="\n")
    manager = RollbackManager(str(ws), private=True)
    step = manager.capture_preimages(["app.py"], step_id="step_1")
    (ws / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
    modified = [str(ws / "app.py"), str(ws / _CACHE)]
    run = SimpleNamespace(working_dir=str(ws), rollback_manager=manager, _step_snapshot_id=step,
                          _current_snapshot_id=None, _session_modified_files=set(modified))
    state = {"working_dir": str(ws), "modified_files": modified, "task": "Fix adding two numbers.",
             "current_plan": [{"description": "fix"}], "current_step": 0,
             "runtime": {"policy": {"verification_mode": "targeted"}},
             "last_result": {"status": "ok", "path": modified[0]}, "last_tool_name": "edit_file_atomic",
             "model_tier": "standard", "run": {}}
    with patch("src.core.orchestration.graph.nodes.verification_node._resolve_orchestrator", return_value=run):
        return await verification_node(state, config={})


@pytest.mark.asyncio
async def test_the_cache_of_pytest_is_not_part_of_the_change(tmp_path: Path) -> None:
    result = await _verify(
        tmp_path.resolve(),
        {"tests/test_app.py": "import app\n\n\ndef test_add():\n    assert app.add(1, 2) == 3\n"},
        {"tests/test_app.py::test_add": True},
    )
    assert "revision" not in result["verification_result"], "our own test run rewrote the cache"
    assert result["verification_passed"] is True, result["verification_result"]


@pytest.mark.asyncio
async def test_a_test_file_that_needs_a_missing_package_costs_no_round(tmp_path: Path) -> None:
    result = await _verify(
        tmp_path.resolve(),
        {f"tests/test_{n}.py": "import not_installed_pkg_xyz\n\n\ndef test_a():\n    pass\n" for n in "pqrs"},
        {"tests/test_p.py": True, "tests/test_q.py": True},
    )
    assert result["verification_passed"] is True, result["verification_result"]
    assert result["verification_result"]["tests"]["status"] == "skipped", "never shown as passed"


@pytest.mark.asyncio
async def test_a_missing_module_of_the_project_itself_is_still_reported(tmp_path: Path) -> None:
    result = await _verify(
        tmp_path.resolve(),
        {"pkg/__init__.py": "", **{f"tests/test_{n}.py": "import pkg.gone\n\n\ndef test_a():\n    pass\n" for n in "pqrs"}},
        {"tests/test_p.py": True},
    )
    assert result["verification_passed"] is False


def test_tests_that_are_named_like_the_module_are_found(tmp_path: Path) -> None:
    for name, text in {
        "src/_app/fixtures.py": "x = 1\n",
        "testing/python/fixtures.py": "def test_x():\n    pass\n",
        "testing/deep/test_fixtures.py": "def test_x():\n    pass\n",
        "testing/example/fixtures.py": "VALUE = 1\n",
        "testing/python/other.py": "def test_x():\n    pass\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    found = discover_targeted_pytest_files(["src/_app/fixtures.py"], tmp_path)
    names = sorted(Path(f).relative_to(tmp_path.resolve()).as_posix() for f in found)
    assert names == ["testing/deep/test_fixtures.py", "testing/python/fixtures.py"]


def _run(root: Path, task: str) -> Any:
    (root / "tests").mkdir(exist_ok=True)
    for n in range(40):
        (root / f"tests/test_{n}.py").write_text("", encoding="utf-8")
    (root / "scratch_repro").mkdir(exist_ok=True)
    (root / "scratch_repro/test_y.py").write_text("x = 1\n", encoding="utf-8")
    item = SimpleNamespace(path="scratch_repro/test_y.py", content="", exists=False)
    return SimpleNamespace(_task_of_run=task, _step_snapshot_id="step_1", working_dir=str(root),
                           rollback_manager=SimpleNamespace(_load_snapshot_data=lambda step: ([item], {})))


@pytest.mark.parametrize(("task", "refused"), [
    ("Fix it.\n```\ndef test_a():\n    # All tests should output the same content.\n```", True),
    ("Fix it. All tests should output the same content except for the value.", True),
    ("Fix it so that the repository's existing tests still pass.", True),
    ("Fix it.\n```\n# run all tests\n```", True),
    ("Fix it and run all tests.", False),
    ("Make all tests pass", False),
    ("Fix it; the full suite must be green", False),
    ("Run the whole test suite", False),
])
def test_only_a_real_request_runs_the_whole_suite(tmp_path: Path, task: str, refused: bool) -> None:
    assert (refuse_whole_suite(_run(tmp_path, task), "bash", {"command": "pytest"}) is not None) is refused


def test_scratch_files_have_to_go_late_in_a_run_too(tmp_path: Path) -> None:
    run = _run(tmp_path, "Fix it")
    assert "scratch_repro/test_y.py" in str(missing_steps(run, [], 104, 120))
    assert missing_steps(_run(tmp_path, "Fix it"), [], 115, 120) is None

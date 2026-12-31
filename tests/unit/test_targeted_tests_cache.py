"""N3: the same check on the same files runs once per run.

The settlement journey re-ran the targeted tests and the pre-edit comparison
on every recovery round although nothing in the workspace had changed.  The
cache answers the same check only while every file, the journal and the task
are unchanged; a changed file re-runs it, because a cache that can answer for
changed files is not allowed.  These tests count the real pytest subprocess
runs of the check, exactly as the FA26-15 file counts real outcomes.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from src.core.orchestration.graph.nodes import preexisting_failures as pf
from src.core.orchestration.rollback_manager import RollbackManager
from src.tools import verification_tools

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


def _workspace(tmp_path: Path) -> tuple[Path, SimpleNamespace]:
    """The FA26-15 workspace: one edited module, one old test failure."""
    ws = tmp_path.resolve() / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "w"\nversion = "0.1"\n', encoding="utf-8", newline="\n"
    )
    (ws / "app.py").write_text(_APP, encoding="utf-8", newline="\n")
    (ws / "tests" / "test_app.py").write_text(_TESTS, encoding="utf-8", newline="\n")
    manager = RollbackManager(str(ws), private=True)
    step = manager.capture_preimages(["app.py"], step_id="step_1")
    (ws / "app.py").write_text(_FIXED, encoding="utf-8", newline="\n")
    orch = SimpleNamespace(
        working_dir=str(ws), rollback_manager=manager,
        _step_snapshot_id=step, _current_snapshot_id=None,
        _session_modified_files={str(ws / "app.py")},
    )
    return ws, orch


class _Counter:
    """Counts the real subprocess runs the check starts."""

    def __init__(self) -> None:
        self.runs: List[List[str]] = []
        self._patch: Any = None

    def __enter__(self) -> "_Counter":
        real = verification_tools._run_subprocess

        def counting(cmd: Any, *args: Any, **kwargs: Any) -> Any:
            self.runs.append([str(part) for part in cmd])
            return real(cmd, *args, **kwargs)

        self._patch = patch.object(verification_tools, "_run_subprocess", counting)
        self._patch.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._patch.stop()


def _call(orch: Any, ws: Path, task: str = _TASK) -> Dict[str, Any]:
    return pf.run_targeted_tests(
        orch, ws, ["tests/test_app.py"],
        session_modified=[str(ws / "app.py")], task=task,
        recoveries=1, cancelled=lambda: False,
    )


@pytest.mark.asyncio
async def test_the_same_check_on_the_same_files_runs_once(tmp_path: Path) -> None:
    ws, orch = _workspace(tmp_path)
    with _Counter() as counter:
        first = _call(orch, ws)
        second = _call(orch, ws)
    assert first["status"] == "skipped", first
    assert first == second, "the same check on the same files decides the same"
    assert len(counter.runs) == 3, "one pass: the test run, the now-run, the before-run"


@pytest.mark.asyncio
async def test_a_changed_file_re_runs_the_check(tmp_path: Path) -> None:
    ws, orch = _workspace(tmp_path)
    with _Counter() as counter:
        first = _call(orch, ws)
        (ws / "app.py").write_text(
            _FIXED.replace("return -a", "return a"), encoding="utf-8", newline="\n"
        )
        second = _call(orch, ws)
    assert first["status"] == "skipped", first
    assert second["status"] == "fail", second  # test_neg is a new failure now
    assert len(counter.runs) == 6, "the changed file re-runs every subprocess"


@pytest.mark.asyncio
async def test_a_different_task_re_runs_the_check(tmp_path: Path) -> None:
    ws, orch = _workspace(tmp_path)
    with _Counter() as counter:
        first = _call(orch, ws)
        second = _call(orch, ws, task="Make test_platform_only pass.")
    assert first["status"] == "skipped", first
    assert second["status"] == "fail", second  # the task names the failing test
    assert len(counter.runs) == 5, "the task is part of the question, not of the cache"


@pytest.mark.asyncio
async def test_without_an_orchestrator_the_check_never_caches(tmp_path: Path) -> None:
    ws, _orch = _workspace(tmp_path)
    with _Counter() as counter:
        first = _call(None, ws)
        second = _call(None, ws)
    assert first["status"] == second["status"] == "fail"
    assert len(counter.runs) == 2, "both calls run the test: no orchestrator, no cache"

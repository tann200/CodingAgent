"""The whole test suite of a large project only runs when the task asks for it (FA26-51)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core import config_loader
from src.core.orchestration.graph.nodes.verification_helpers import changed_crates, changed_go_packages
from src.core.orchestration.graph.quality_steps import verification_scope
from src.core.orchestration.tool_preflight import preflight_check_impl
from src.core.orchestration.whole_suite import is_whole_suite, refuse_whole_suite
from src.tools import command_approval


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    values: dict[str, Any] = {}
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: values.get(key, default))
    return values


@pytest.mark.parametrize(("command", "whole"), [
    ("pytest", True), ("python -m pytest -q", True), (".venv/Scripts/python.exe -m pytest -x -q --tb short", True),
    ("pytest tests", True), ("pytest testing/ -q", True), ("pytest .", True), ("CI=1 pytest -n 4", True),
    ("uv run pytest", True), ("cd src && pytest", True), ("npm test", True), ("npm run test", True), ("go test ./...", True),
    ("cargo test --quiet", True), ("tox", True), ("make test", True), ("dotnet test", True),
    ("pytest tests/test_a.py", False), ("pytest tests/unit -q", False), ("pytest -k name", False), ("pytest --lf", False),
    ("pytest tests/test_a.py::test_b", False), ("python -m pytest --version", False), ("python run.py", False),
    ("npm test -- a.test.js", False), ("npm install", False), ("go test ./pkg/a", False), ("cargo test -p core", False),
    ("cargo test name", False), ("grep -rn pytest .", False), ("pytest 'unclosed", False),
])
def test_which_commands_run_everything(tmp_path: Path, command: str, whole: bool) -> None:
    (tmp_path / "tests/unit").mkdir(parents=True)
    assert is_whole_suite(command, tmp_path) is whole


def _run(root: Path, files: int = 40, task: str = "Fix the bug") -> Any:
    for number in range(files):
        path = root / f"tests/test_part{number:02}.py"
        path.parent.mkdir(exist_ok=True)
        path.write_text("", encoding="utf-8")
    (root / "part07.py").write_text("x = 1\n", encoding="utf-8")
    item = SimpleNamespace(path="part07.py", content="", exists=True)
    return SimpleNamespace(_task_of_run=task, _step_snapshot_id="step_1", working_dir=str(root),
                           rollback_manager=SimpleNamespace(_load_snapshot_data=lambda step: ([item], {})))


def test_it_is_refused_with_the_related_tests(tmp_path: Path) -> None:
    refusal = refuse_whole_suite(_run(tmp_path), "bash", {"command": "pytest -q"})
    assert refusal and refusal["ok"] is False
    assert "40 test files" in refusal["error"] and "tests/test_part07.py" in refusal["error"]
    assert refuse_whole_suite(_run(tmp_path), "run_tests", {}) is not None
    assert refuse_whole_suite(_run(tmp_path), "run_tests", {"test_files": ["tests/test_part07.py"]}) is None


@pytest.mark.parametrize("task", ["Run the whole test suite", "Make all tests pass", "Fix it; the full suite must be green"])
def test_a_task_can_ask_for_it(tmp_path: Path, task: str) -> None:
    assert refuse_whole_suite(_run(tmp_path, task=task), "bash", {"command": "pytest"}) is None


def test_small_projects_and_approved_commands_are_free(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert refuse_whole_suite(_run(tmp_path, files=10), "bash", {"command": "pytest"}) is None
    run = _run(tmp_path)
    monkeypatch.setattr(command_approval, "get_autonomous_approve_commands", lambda: frozenset({"pytest -q"}))
    assert refuse_whole_suite(run, "bash", {"command": "pytest -q"}) is None
    run._step_snapshot_id = None
    assert refuse_whole_suite(run, "bash", {"command": "pytest"}) is None, "the checks of the ticket loop"


def test_it_can_be_switched_off(tmp_path: Path, _settings: dict[str, Any]) -> None:
    _settings["quality_steps"] = False
    assert refuse_whole_suite(_run(tmp_path), "bash", {"command": "pytest"}) is None


def test_go_and_rust_only_test_what_changed(tmp_path: Path) -> None:
    (tmp_path / "pkg/a").mkdir(parents=True)
    (tmp_path / "main.go").write_text("", encoding="utf-8")
    assert changed_go_packages(["pkg/a/x.go", "main.go", "README.md"], tmp_path) == [".", "./pkg/a"]
    (tmp_path / "crates/core/src").mkdir(parents=True)
    (tmp_path / "Cargo.toml").write_text("[workspace]\n", encoding="utf-8")
    (tmp_path / "crates/core/Cargo.toml").write_text('[package]\nname = "my-core"\n', encoding="utf-8")
    assert changed_crates(["crates/core/src/lib.rs"], tmp_path) == ["my-core"]
    assert changed_crates(["build.rs"], tmp_path) == []


def test_a_small_change_never_needs_the_full_check(tmp_path: Path) -> None:
    run = _run(tmp_path)
    assert verification_scope("full", run, ["part07.py"]) == ("targeted", ["part07.py"])
    (tmp_path / "part07.py").write_text("x = 1\n" * 100, encoding="utf-8")
    assert verification_scope("full", run, ["part07.py"]) == ("full", [])
    assert verification_scope("full", None, ["part07.py"]) == ("full", [])


def test_an_open_failure_is_not_narrowed_away(tmp_path: Path) -> None:
    run = _run(tmp_path)
    run._validation_debt_tracker = SimpleNamespace(unpaid_debt=lambda: ["go test ./..."])
    assert verification_scope("full", run, ["part07.py"]) == ("full", [])
    assert verification_scope("targeted", run, ["part07.py"]) == ("targeted", [])
    assert refuse_whole_suite(run, "bash", {"command": "go test ./..."}) is None
    run._validation_debt_tracker = SimpleNamespace(unpaid_debt=lambda: ["pytest tests/test_part07.py"])
    assert refuse_whole_suite(run, "bash", {"command": "pytest"}), "one open related test does not unlock it"


def test_the_refusal_reaches_the_tool_call(tmp_path: Path) -> None:
    run = _run(tmp_path)
    run.tool_registry = SimpleNamespace(get=lambda name: {"name": name, "side_effects": ["execute"]})
    result = preflight_check_impl(run, {"name": "bash", "arguments": {"command": "pytest -q"}})
    assert result["ok"] is False and "40 test files" in result["error"]

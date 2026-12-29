"""An answer is not accepted while a quality step is missing (FA26-49)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

from src.core import config_loader
from src.core.orchestration.graph.code_findings import find_code_problems
from src.core.orchestration.graph.quality_steps import missing_steps, unchecked_edit
from src.core.orchestration.graph.untried_conditions import changed_conditions, find_conditions

BEFORE = "def close(items):\n    return len(items)\n"
AFTER = '''def close(items):
    if items is None:
        return 0
    seen = []
    for item in items:
        seen.append(item)
    for item in items:
        if item.done:
            continue
        item.close()
    try:
        flush()
    except OSError:
        pass
    if seen:
        report(seen)
    return len(items)
'''


@pytest.fixture(autouse=True)
def _default_settings(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    settings: Dict[str, Any] = {}
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: settings.get(key, default))
    return settings


def _run(root: Path, files: Dict[str, tuple[Optional[str], str]]) -> Any:
    """A run that changed *files* from the first to the second text."""
    snapshots = []
    for name, (before, after) in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(after, encoding="utf-8")
        snapshots.append(SimpleNamespace(path=name, content=before or "", exists=before is not None))
    manager = SimpleNamespace(_load_snapshot_data=lambda step: (snapshots, {}))
    return SimpleNamespace(rollback_manager=manager, _step_snapshot_id="step_1", working_dir=str(root))


def test_the_places_where_new_code_stops_are_found() -> None:
    found = {(c.code, c.kind) for c in find_conditions("a.py", BEFORE, AFTER)}
    assert found == {
        ("if items is None: return 0", "leaves"),
        ("if item.done: continue", "leaves"),
        ("for item in items:", "loop"),
        ("except OSError:", "error"),
        ("if seen:", "only_if"),
    }


def test_code_that_was_there_before_is_not_listed() -> None:
    assert find_conditions("a.py", AFTER, AFTER.replace("len(items)", "len(seen)")) == []
    assert find_conditions("a.py", AFTER, AFTER.replace("\n", "\r\n")) == [], "line endings are no change"


def test_other_languages_and_broken_files() -> None:
    js = "function f(a) {\n  if (!a) return;\n  try { g(); } catch (e) {}\n}\n"
    assert [c.code for c in find_conditions("a.js", "", js)] == ["if (!a) return;"]
    assert find_conditions("a.py", "", "def broken(:\n    if x:\n") == []


def test_tests_and_scratch_files_do_not_count(tmp_path: Path) -> None:
    names = ["tests/helper.py", "test_a.py", "repro_1.py", "scratch/x.py", "src/a_test.go", ".cache/a.py", "notes.md"]
    assert changed_conditions(_run(tmp_path, {name: ("", AFTER) for name in names})) == []
    assert changed_conditions(_run(tmp_path, {"src/latest/contest.py": (BEFORE, AFTER)}))


CHANGE = {"src/a.py": (BEFORE, AFTER)}


def _history(*calls: tuple[str, Dict[str, Any], Dict[str, Any]]) -> list[Dict[str, Any]]:
    out: list[Dict[str, Any]] = [{"role": "user", "content": "Fix it"}]
    for n, (name, arguments, reply) in enumerate(calls):
        function = {"name": name, "arguments": json.dumps(arguments)}
        out.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}", "function": function}]})
        out.append({"role": "tool", "tool_call_id": f"c{n}", "name": name, "content": json.dumps(reply)})
    return out


def _edit(path: str = "src/a.py", ok: bool = True) -> tuple[str, Dict[str, Any], Dict[str, Any]]:
    return "edit_file_atomic", {"path": path}, {"ok": ok, "result": {"status": "ok"}}


def _shell(command: str, code: int = 0) -> tuple[str, Dict[str, Any], Dict[str, Any]]:
    return "bash", {"command": command}, {"ok": True, "result": {"status": "ok", "returncode": code}}


TESTED = _history(_edit(), _shell("python -m pytest tests/test_a.py -q"))


def test_each_step_is_asked_once_per_run(tmp_path: Path) -> None:
    run = _project(tmp_path)
    text = missing_steps(run, TESTED, 20, 120)
    assert text and "No test covers" in text
    assert "No test or script" not in text, "what is done is not mentioned"
    assert missing_steps(run, TESTED, 25, 120) is None
    run._step_snapshot_id = "step_2"
    assert missing_steps(run, TESTED, 5, 120)


@pytest.mark.parametrize(("calls", "unchecked"), [
    ([_edit(), _shell("pytest -q")], False),
    ([_shell("pytest -q"), _edit()], True),
    ([_edit(), _shell("pytest -q", code=1)], True),
    ([_edit(), _shell("git diff"), _shell("ls src")], True),
    ([_edit(), _shell("npm test")], False),
    ([_edit(), _shell("pytest -q"), _edit("repro.py")], False),
    ([_edit(ok=False)], False),
    ([], False),
])
def test_an_edit_needs_a_check_that_passed_after_it(calls: Any, unchecked: bool) -> None:
    assert (unchecked_edit(_history(*calls)) is not None) is unchecked


def test_an_edit_after_the_first_request_is_noticed_again(tmp_path: Path) -> None:
    run = _run(tmp_path, {"src/a.py": ("", "x = 2\n" * 5)})
    assert "No test or script" in str(missing_steps(run, _history(_edit()), 10, 120))
    assert missing_steps(run, TESTED, 12, 120) is None
    again = missing_steps(run, [*TESTED, *_history(_edit())], 14, 120)
    assert again and "No test or script" in again
    assert missing_steps(run, _history(_edit()), 16, 120) is None, "it never becomes a loop"


def test_a_tiny_edit_in_a_project_without_tests_just_ends(tmp_path: Path) -> None:
    files = {"src/a.py": ("x = 1\n", "x = 2\n")}
    assert missing_steps(_run(tmp_path, files), _history(_edit()), 3, 24) is None
    (tmp_path / "tests").mkdir()
    assert missing_steps(_run(tmp_path, files), _history(_edit()), 3, 24)


def test_scratch_files_of_the_run_have_to_go(tmp_path: Path) -> None:
    run = _run(tmp_path, {"repro_1.py": (None, "x = 1\n"), "tmp_old.py": ("x = 1\n", "x = 2\n")})
    text = missing_steps(run, [], 10, 120)
    assert text and "repro_1.py" in text and "tmp_old.py" not in text
    (tmp_path / "repro_1.py").unlink()
    run._step_snapshot_id = "step_2"
    assert missing_steps(run, [], 10, 120) is None


def _project(root: Path, *extra: str) -> Any:
    (root / "tests").mkdir()
    plain = "def f():\n    return 2\n"
    return _run(root, {"src/a.py": ("", plain), **{name: (None, "def test_f(): pass\n") for name in extra}})


def test_new_behavior_needs_a_test(tmp_path: Path) -> None:
    text = missing_steps(_project(tmp_path), TESTED, 10, 120, "Fix the bug")
    assert text and "No test covers your change in src/a.py" in text


@pytest.mark.parametrize("task", ["Fix it. Do not modify the tests.", "Fix it without changing any test files"])
def test_a_task_can_forbid_new_tests(tmp_path: Path, task: str) -> None:
    assert missing_steps(_project(tmp_path), TESTED, 10, 120, task) is None


def test_a_test_in_the_change_is_enough(tmp_path: Path) -> None:
    # Q1 added the proof step on top: this trivial test passes without the
    # change, so the full call now asks for a test that fails on the old code.
    # The claim of this test is the tests step, which the change satisfies.
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    assert missing_steps(_project(first, "tests/test_a.py"), TESTED, 10, 120, steps=("tests",)) is None
    asked = missing_steps(_project(second, "tests/test_a.py"), TESTED, 10, 120)
    assert asked and "tests/test_a.py" in asked


def test_a_project_without_tests_is_left_alone(tmp_path: Path) -> None:
    assert missing_steps(_run(tmp_path, {"src/a.py": ("", "x = 1\n")}), TESTED, 10, 120) is None


def test_clear_breaches_of_coding_principles_are_named() -> None:
    long = "def big():\n" + "    x = 1\n" * 90
    code = f"def f():\n    try:\n        g()\n    except Exception:\n        pass\n    breakpoint()  # TODO\n{long}"
    text = "\n".join(find_code_problems("a.py", "", code))
    assert "a.py:4 hides every error" in text and "a.py:6 unfinished" in text and "`big` has 91 lines" in text
    assert find_code_problems("a.py", code, code + "x = 1\n") == [], "older code is not the matter of this change"
    fine = "def f():\n    try:\n        g()\n    except OSError:\n        pass\n"
    assert find_code_problems("a.py", "", fine) == []


def test_steps_come_one_at_a_time(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    run = _run(tmp_path, {**CHANGE, "repro.py": (None, "x = 1\n")})
    asked = [str(missing_steps(run, h, n, 120)) for n, h in enumerate([_history(_edit()), TESTED, TESTED, TESTED])]
    for text, part in zip(asked, ["No test or script", "No test covers", "scratch files", "None"], strict=True):
        assert part in text


def test_not_when_the_turns_run_out(tmp_path: Path) -> None:
    """At the turn limit the changes are undone; a skipped step costs less."""
    assert missing_steps(_run(tmp_path, CHANGE), [], 111, 120) is None


def test_it_stays_short(tmp_path: Path) -> None:
    many = "def f(x):\n" + "".join(f"    if x == {n}:\n        return {n}\n" for n in range(40))
    text = missing_steps(_run(tmp_path, {"src/a.py": ("", many)}), TESTED, 1, 120, steps=("conditions",))
    assert text and text.count("src/a.py:") == 8


def test_it_can_be_switched_off(tmp_path: Path, _default_settings: Dict[str, Any]) -> None:
    _default_settings["quality_steps"] = False
    assert missing_steps(_run(tmp_path, CHANGE), [], 1, 120) is None


def test_a_problem_never_stops_a_finished_run(tmp_path: Path) -> None:
    run = _run(tmp_path, CHANGE)
    run.rollback_manager = SimpleNamespace(_load_snapshot_data=lambda step: 1 / 0)
    assert missing_steps(run, TESTED, 1, 120) is None


@pytest.mark.parametrize("task", ["Fix the code, not the tests.", "Leave the existing tests as they are."])
def test_a_task_can_say_that_the_tests_stay(tmp_path: Path, task: str) -> None:
    assert missing_steps(_project(tmp_path), _history(_edit(), _shell("pytest")), 1, 100, task) is None


@pytest.mark.parametrize(
    "calls,asked",
    [
        ([_shell("python -m pytest tests -q", 1), _edit(), _shell("python -m pytest  tests -q")], False),
        ([_shell("node tests/a.test.js", 1), _edit(), _shell("node tests/a.test.js")], False),
        ([_shell("dotnet test", 1), _edit(), _edit(), _shell("dotnet test")], False),
        ([_shell("pytest tests/b.py", 1), _edit(), _shell("pytest tests/a.py")], True),
        ([_shell("pytest", 0), _edit(), _shell("pytest")], True),
        ([_edit(), _shell("pytest", 1), _edit(), _shell("pytest")], True),
        ([_shell("python repro.py", 1), _edit(), _shell("python repro.py")], True),
    ],
)
def test_no_new_test_when_one_turned_green(tmp_path: Path, calls: Any, asked: bool) -> None:
    found = missing_steps(_project(tmp_path), _history(*calls), 1, 100)
    assert bool(found and "Add tests" in found) == asked


def test_a_large_change_still_needs_its_own_tests(tmp_path: Path) -> None:
    big = "def f():\n" + "".join(f"    x{n} = {n}\n" for n in range(60)) + "    return 2\n"
    (tmp_path / "tests").mkdir()
    run = _run(tmp_path, {"src/a.py": ("", big)})
    history = _history(_shell("pytest", 1), _edit(), _shell("pytest"))
    assert "Add tests" in str(missing_steps(run, history, 1, 100))

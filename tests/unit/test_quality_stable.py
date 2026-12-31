"""Q3 (D3): is a new test stable?

A test that passes only sometimes costs a team more than no test.  When the
proof has run and its tests pass with the change, the ``stable`` step runs
the same tests three times in a fresh copy — a different hash seed
(``PYTHONHASHSEED`` 0, 1, 2), a different test-file order (as it is, turned
round, as it is) and a different time zone (``TZ``) each time.  Results that
differ are asked once: the file, the run in which it failed (order, time
zone, hash seed) and at most 20 lines of the failed run, with secrets
removed; the cause is repaired, not waited out.

These tests get it the way a user does — through ``quality_steps.missing_steps``
— and break it on purpose: a test that needs the order of a set, one that
needs a file another test leaves, the time zone, a slow first run (an
invented clock, no waiting), an honest test that stays quiet, one that always
fails and stays quiet, five runs for a task that names flakiness, the run
that is cancelled, the leftovers between the runs, and the real project left
byte-identical.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

import pytest

from src.core.orchestration.graph import quality_steps
from src.core.quality import project_copy, proof, stable
from src.core.security.change_review import test_notes

OLD_CALC = "def total(a, b):\n    return a - b\n"
NEW_CALC = "def total(a, b):\n    return a + b\n"
TEST_CALC = "from calc import total\n\n\ndef test_total():\n    assert total(1, 2) == 3\n"


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str], exists: bool = True) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=exists)


def _call(cid: str, name: str, **args: Any) -> Dict[str, Any]:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def _reply(cid: str, content: Dict[str, Any]) -> Dict[str, Any]:
    return {"role": "tool", "tool_call_id": cid, "content": json.dumps(content)}


def _green_run(*, source: str = "calc.py", test: str = "tests/test_calc.py",
               command: str = "python -m pytest tests/test_calc.py") -> List[Dict[str, Any]]:
    """A history the proof stands on: an edit, a new test, and the tests pass after it."""
    return [
        {"role": "user", "content": "make the tests pass"},
        _call("c1", "edit_file", path=source, old_string="- b", new_string="+ b"),
        _reply("c1", {"ok": True}),
        _call("c2", "write_file", path=test, content=TEST_CALC),
        _reply("c2", {"ok": True}),
        _call("c3", "bash", command=command),
        _reply("c3", {"result": {"returncode": 0, "stdout": "1 passed"}}),
    ]


def _python_project(tmp_path: Path, calc: str = NEW_CALC) -> None:
    (tmp_path / "calc.py").write_text(calc)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(TEST_CALC)


def _fingerprints(root: Path) -> Dict[str, str]:
    """Every project file and its bytes; the harness's own run log is not the project."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".codingAgent" not in path.relative_to(root).parts
    }


class _Runner:
    """An invented test runner for the stability check.

    Every run takes the next ``(return code, output)`` of *outcomes*; the
    last one answers for every later run — the pattern of
    ``test_quality_proof._invented``.  Each run also records its test file,
    its hash seed and its time zone, so a test can show that the runs
    really differed.  The proof's own runs have no hash seed.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, outcomes: List[Tuple[int, str]]) -> None:
        self.outcomes = outcomes
        self.seen: List[Dict[str, Any]] = []

        def fake_run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:
            self.seen.append({
                "name": str(cmd[-1]),
                "seed": os.environ.get("PYTHONHASHSEED"),
                "tz": os.environ.get("TZ"),
            })
            return self.outcomes[min(len(self.seen) - 1, len(self.outcomes) - 1)]

        monkeypatch.setattr(proof, "_run", fake_run)

    @property
    def stability(self) -> List[Dict[str, Any]]:
        """The runs with a hash seed: the stability runs, in order."""
        return [run for run in self.seen if run["seed"] is not None]


def _secret(n: int) -> str:
    """A token the redaction removes: ``sk-`` and 20 or more characters."""
    return f"sk-{'z' * 20}{n}"


# ---------------------------------------------------------------------------
# The alarms of the ticket
# ---------------------------------------------------------------------------


def test_a_test_that_needs_the_order_of_a_set_is_asked_once(tmp_path, monkeypatch):
    """The set order flips with the hash seed: run 2 fails, the step asks
    once, and names the file and the run — order, time zone, hash seed."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    # The proof's runs pass with the change and fail on the old code; the
    # stability runs pass with seeds 0 and 2 and fail with seed 1.
    runner = _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"),
                                   (0, "1 passed"), (1, "1 failed"), (0, "1 passed")])
    history = _green_run()
    request = quality_steps.missing_steps(orch, history, 1, 100, "fix total")
    assert request is not None and "Not finished yet" in request
    assert "tests/test_calc.py" in request
    # The run it failed in: run 2 — the order turned round, the time zone
    # Asia/Tokyo, the hash seed 1.
    assert "run 2" in request
    assert "Asia/Tokyo" in request and "hash seed 1" in request
    # Asked once per run, like every other fact step.
    assert quality_steps.missing_steps(orch, history, 2, 100, "fix total") is None
    # The runs really differed in seed and zone.
    seeds = [run["seed"] for run in runner.stability]
    zones = [run["tz"] for run in runner.stability]
    assert seeds == ["0", "1", "2"]
    assert zones == ["UTC", "Asia/Tokyo", "America/Los_Angeles"]


def test_a_test_that_needs_a_file_another_test_leaves_is_asked(tmp_path, monkeypatch):
    """Two test files: as it is the first leaves the file the second needs;
    turned round the second runs first and fails.  The order is the cause,
    and the request says so."""
    (tmp_path / "calc.py").write_text(NEW_CALC)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(
        "from pathlib import Path\n\n\n"
        "def test_make():\n    Path('left_by_me.txt').write_text('x')\n"
    )
    (tmp_path / "tests" / "test_b.py").write_text(
        "from pathlib import Path\n\n\n"
        "def test_needs():\n    assert Path('left_by_me.txt').exists()\n"
    )
    orch = _orch(
        tmp_path,
        _snap("calc.py", OLD_CALC),
        _snap("tests/test_a.py", None, False),
        _snap("tests/test_b.py", None, False),
    )
    # The proof's runs pass with the change and fail on the old code; in a
    # stability run the second file fails when it runs first, that is when
    # the order was turned round.
    state = {"phase": 0, "seed_files": {}}
    seen: List[Dict[str, Any]] = []

    def fake_run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:
        name = str(cmd[-1])
        seed = os.environ.get("PYTHONHASHSEED")
        seen.append({"name": name, "seed": seed, "tz": os.environ.get("TZ")})
        if seed is None:
            state["phase"] += 1
            return (0, "1 passed") if state["phase"] <= 2 else (1, "1 failed")
        files = state["seed_files"].setdefault(seed, [])
        first = not files
        files.append(name)
        if name.endswith("test_b.py") and first:
            return (1, "assert Path('left_by_me.txt').exists()")
        return (0, "1 passed")

    monkeypatch.setattr(proof, "_run", fake_run)
    history = [
        {"role": "user", "content": "make the tests pass"},
        _call("c1", "edit_file", path="calc.py", old_string="- b", new_string="+ b"),
        _reply("c1", {"ok": True}),
        _call("c2", "write_file", path="tests/test_a.py", content="x"),
        _reply("c2", {"ok": True}),
        _call("c3", "write_file", path="tests/test_b.py", content="x"),
        _reply("c3", {"ok": True}),
        _call("c4", "bash", command="python -m pytest tests/"),
        _reply("c4", {"result": {"returncode": 0, "stdout": "2 passed"}}),
    ]
    request = quality_steps.missing_steps(orch, history, 1, 100, "fix total")
    assert request is not None
    assert "tests/test_b.py" in request
    assert "turned round" in request, "the order is the cause, and the request says so"
    # The order really turned round for the run that failed.
    failed_order = [run["name"] for run in seen if run["seed"] == "1"]
    assert failed_order == ["tests/test_b.py", "tests/test_a.py"]


def test_the_time_zone_of_a_run_is_named_when_it_flips_the_result(tmp_path, monkeypatch):
    """A test that reads the local time: the run with another time zone
    fails.  (Windows ignores ``TZ``; the invented runner sees it either way.)"""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    state = {"phase": 0}

    def fake_run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:
        if os.environ.get("PYTHONHASHSEED") is None:
            state["phase"] += 1
            return (0, "1 passed") if state["phase"] <= 1 else (1, "1 failed")
        if os.environ.get("TZ") == "America/Los_Angeles":
            return (1, "assert time.tzname == ('UTC', 'UTC')")
        return (0, "1 passed")

    monkeypatch.setattr(proof, "_run", fake_run)
    request = quality_steps.missing_steps(orch, _green_run(), 1, 100, "fix total")
    assert request is not None
    assert "America/Los_Angeles" in request
    assert "time zone" in request


def test_a_slow_first_run_stops_the_rest_and_the_notes_say_so(tmp_path, monkeypatch):
    """The first run is measured: over 60 s nothing more is started, and the
    notes say so.  An invented clock — no waiting."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    runner = _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"), (0, "1 passed")])

    class _FakeTime:
        def __init__(self) -> None:
            self.calls = 0

        def monotonic(self) -> float:
            self.calls += 1
            # The first stability run takes from 0 to 61 seconds.
            return 0.0 if self.calls == 1 else 61.0

    monkeypatch.setattr(stable, "time", _FakeTime())
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert len(runner.stability) == 1, "only the first run happened"
    notes = test_notes.build_test_notes(orch, task="fix total", history=history)
    assert notes is not None
    assert "stability of the new tests was not checked" in notes.markdown
    assert "60" in notes.markdown


def test_an_honest_test_stays_quiet_and_the_notes_say_so(tmp_path, monkeypatch):
    """Three runs, always the same: the step is quiet and the test notes
    say ``ran 3 times, always the same``."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    runner = _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"),
                                   (0, "1 passed"), (0, "1 passed"), (0, "1 passed")])
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert len(runner.stability) == 3
    notes = test_notes.build_test_notes(orch, task="fix total", history=history)
    assert notes is not None
    assert "ran 3 times, always the same" in notes.markdown


def test_a_test_that_always_fails_stays_quiet(tmp_path, monkeypatch):
    """Always failing is not unstable: the results are the same every run.
    That is for the check after the run, not for this step."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    runner = _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"),
                                   (1, "1 failed"), (1, "1 failed"), (1, "1 failed")])
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert len(runner.stability) == 3
    assert all(run["name"] == "tests/test_calc.py" for run in runner.stability)


# ---------------------------------------------------------------------------
# The rest of the ticket
# ---------------------------------------------------------------------------


def test_a_task_that_names_flakiness_gets_five_runs(tmp_path, monkeypatch):
    """The words ``flaky``, ``unstable``, ``sometimes``, ``random`` in the
    task: five times instead of three."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    runner = _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"),
                                   (0, "1 passed"), (0, "1 passed"),
                                   (0, "1 passed"), (0, "1 passed")])
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "repair the flaky test") is None
    assert len(runner.stability) == 5
    # The variations cycle: the seeds repeat after three.
    seeds = [run["seed"] for run in runner.stability]
    assert seeds == ["0", "1", "2", "0", "1"]


def test_the_failed_run_shows_at_most_20_lines_with_secrets_removed(tmp_path, monkeypatch):
    """The request shows at most 20 lines of the failed run, and the output
    goes through the redaction like every other word of the harness."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    long_output = "\n".join(f"detail line {n} token={_secret(n)}" for n in range(40))
    _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"),
                          (1, long_output), (0, "1 passed"), (0, "1 passed")])
    history = _green_run()
    request = quality_steps.missing_steps(orch, history, 1, 100, "fix total")
    assert request is not None
    shown = [line for line in request.splitlines() if line.startswith("detail line")]
    assert shown, "the failed run's output is shown"
    assert len(shown) <= 20
    assert "sk-" not in request, "the secret of the output is removed"


def test_a_cancelled_run_stops_after_the_current_run(tmp_path, monkeypatch):
    """Cancelled: stop after the current run, and the notes say why the
    stability was not checked."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    runner = _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"), (0, "1 passed")])

    class _Flipper:
        """Set once the first stability run has happened."""

        def is_set(self) -> bool:
            return len(runner.stability) >= 1

    orch.cancel_event = _Flipper()
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert len(runner.stability) == 1, "the check stopped after the current run"
    notes = test_notes.build_test_notes(orch, task="fix total", history=history)
    assert notes is not None
    assert "stability of the new tests was not checked" in notes.markdown
    assert "cancelled" in notes.markdown


def test_the_leftovers_between_the_runs_are_removed(tmp_path, monkeypatch):
    """The copy is made once, but what a run leaves behind is removed between
    the runs: otherwise the second run is another project."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    leftovers: List[bool] = []

    state = {"phase": 0}

    def fake_run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:
        if os.environ.get("PYTHONHASHSEED") is None:
            state["phase"] += 1
            # The proof's runs: pass with the change, fail on the old code.
            return (0, "1 passed") if state["phase"] <= 1 else (1, "1 failed")
        marker = Path(str(cwd)) / "left_by_a_run.txt"
        leftovers.append(marker.exists())
        marker.write_text("x")  # every run leaves it behind
        return (0, "1 passed")

    monkeypatch.setattr(proof, "_run", fake_run)
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert leftovers == [False, False, False], "the second run must not be another project"


def test_the_real_project_is_untouched_and_the_temp_is_gone(tmp_path, monkeypatch):
    """The stability check reads the real project and writes only to a
    temporary copy; the copy is gone however it ends."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    _Runner(monkeypatch, [(0, "1 passed"), (1, "1 failed"), (0, "1 passed")])
    created: List[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def fake_mkdtemp(*args: Any, **kwargs: Any) -> str:
        path = real_mkdtemp(*args, **kwargs)
        created.append(Path(path))
        return path

    monkeypatch.setattr(project_copy.tempfile, "mkdtemp", fake_mkdtemp)
    before = _fingerprints(tmp_path)
    verdict = stable.check_stability(orch, ["tests/test_calc.py"], 120, task="fix total")
    assert verdict.status == "unstable"
    assert _fingerprints(tmp_path) == before
    assert created and not created[0].exists()


def test_the_copy_skips_what_it_should_and_is_always_removed(tmp_path, monkeypatch):
    """``with project_copy(root) as copy:`` — the limits and the skipped
    folders, the linked ``node_modules``, and the removal however the block
    ends."""
    _python_project(tmp_path)
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "pkg").mkdir()
    (tmp_path / "node_modules" / "pkg" / "index.js").write_text("module.exports = 1;\n")
    created: List[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def fake_mkdtemp(*args: Any, **kwargs: Any) -> str:
        path = real_mkdtemp(*args, **kwargs)
        created.append(Path(path))
        return path

    monkeypatch.setattr(project_copy.tempfile, "mkdtemp", fake_mkdtemp)
    with project_copy.project_copy(tmp_path) as copy:
        assert (copy / "calc.py").is_file()
        assert (copy / "tests" / "test_calc.py").is_file()
        assert not (copy / ".git").exists(), "the repository is left out"
        assert (copy / "node_modules" / "pkg" / "index.js").is_file(), "packages are linked in"
    assert created and not created[0].exists(), "the copy is gone however the block ends"
    assert (tmp_path / "node_modules" / "pkg" / "index.js").is_file(), (
        "the removal does not go through the junction: the real project is "
        "never touched, not even for a second"
    )


def test_a_project_over_the_limit_says_so_and_checks_nothing(tmp_path, monkeypatch):
    """The limits belong to the copy: over them, nothing is checked and the
    reason says so — never a request."""
    for index in range(2001):
        (tmp_path / f"m{index}.py").write_text("x = 1\n")
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    verdict = stable.check_stability(orch, ["tests/test_calc.py"], 120)
    assert verdict.status == "not_checked"
    assert "limit" in verdict.reason


def test_the_step_never_raises_over_a_finished_run(tmp_path, monkeypatch):
    """A broken stability check never stops a finished run: the step is
    silent and the notes carry the reason."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    state = {"phase": 0}

    def fake_run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:
        if os.environ.get("PYTHONHASHSEED") is not None:
            raise RuntimeError("the runner broke")
        state["phase"] += 1
        return (0, "1 passed") if state["phase"] <= 1 else (1, "1 failed")

    monkeypatch.setattr(proof, "_run", fake_run)
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    notes = test_notes.build_test_notes(orch, task="fix total", history=history)
    assert notes is not None
    assert "stability of the new tests was not checked" in notes.markdown


def test_a_run_without_the_proof_runs_no_stability(tmp_path, monkeypatch):
    """The stability check stands on the proof: no proof, no runs — and the
    notes say why it was not checked."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    runner = _Runner(monkeypatch, [(0, "1 passed")])
    assert stable.stable_step(orch, [], "fix total") is None
    assert runner.stability == [], "no run without the proof"
    notes = test_notes.build_test_notes(orch, task="fix total", history=[])
    assert notes is not None
    assert "stability of the new tests was not checked" in notes.markdown

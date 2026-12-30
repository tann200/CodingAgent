"""Q1: a new test has to fail without the change.

The ``proof`` step of the quality plan: when a run changed source files and
added or changed tests, and those tests pass, the harness copies the project,
runs the new tests there with the change, puts the source back the way it was
and runs them again.  At least one has to fail on the old code; when all
pass, the step names them and asks for one that fails on the old code.

These tests get it the way a user does — through ``quality_steps.missing_steps``
— and break it on purpose: a test the old code passes, a run that only adds
tests, a rename, a text-only change, a project over the limit, a test that
does not compile, a language with no runner, the time limit of the related
tests, the project left byte-identical, and the proof recomputed when the
facts change.

R1 adds the corrections of the review: the tests run with the change first
and a test that fails with the change itself is not checked; the project's
own environment runs its own tests; a proof that was not checked is said in
the run log and the test notes, not asked of the model; Maven, Gradle, Go
and Cargo have runners, each with an invented runner in the tests; and the
C# tests no longer depend on the computer.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

import pytest

from src.core.orchestration.graph import quality_steps
from src.core.quality import proof
from src.core.security.change_review import test_notes

OLD_CALC = "def total(a, b):\n    return a - b\n"
NEW_CALC = "def total(a, b):\n    return a + b\n"
TEST_CALC = "from calc import total\n\n\ndef test_total():\n    assert total(1, 2) == 3\n"
_CSPROJ = (
    '<Project Sdk="Microsoft.NET.Sdk">\n'
    "  <PropertyGroup>\n    <TargetFramework>net10.0</TargetFramework>\n"
    "    <Nullable>enable</Nullable>\n    <ImplicitUsings>enable</ImplicitUsings>\n"
    "    <IsPackable>false</IsPackable>\n  </PropertyGroup>\n"
    "  <ItemGroup>\n    <PackageReference Include=\"xunit\" Version=\"2.9.2\" />\n"
    '    <PackageReference Include="xunit.runner.visualstudio" Version="2.8.2" />\n'
    '    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.1" />\n'
    "  </ItemGroup>\n</Project>\n"
)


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
               command: str = "python -m pytest tests/test_calc.py",
               timeout: Optional[int] = None) -> List[Dict[str, Any]]:
    """A history the proof stands on: an edit, a new test, and the tests pass after it."""
    args: Dict[str, Any] = {"command": command}
    if timeout is not None:
        args["timeout_secs"] = timeout
    return [
        {"role": "user", "content": "make the tests pass"},
        _call("c1", "edit_file", path=source, old_string="- b", new_string="+ b"),
        _reply("c1", {"ok": True}),
        _call("c2", "write_file", path=test, content=TEST_CALC),
        _reply("c2", {"ok": True}),
        _call("c3", "bash", **args),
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


def test_a_new_test_that_fails_without_the_change_is_quiet(tmp_path):
    """The change is real and the test catches it: nothing is asked."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    assert quality_steps.missing_steps(orch, _green_run(), 1, 100, "fix total") is None


def test_a_test_that_passes_with_the_old_code_is_asked_for_and_named_once(tmp_path):
    """The change added ``half``; the new test never touches it — the old code passes it too."""
    (tmp_path / "calc.py").write_text(NEW_CALC + "\n\ndef half(x):\n    return x / 2\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(TEST_CALC)
    orch = _orch(tmp_path, _snap("calc.py", NEW_CALC), _snap("tests/test_calc.py", None, False))
    history = _green_run()
    request = quality_steps.missing_steps(orch, history, 1, 100, "add half")
    assert request is not None
    assert "Not finished yet" in request
    assert "tests/test_calc.py" in request
    assert "passes with the change put back" in request
    # Asked once per run, like every other fact step.
    assert quality_steps.missing_steps(orch, history, 2, 100, "add half") is None


@pytest.mark.parametrize("kind", ["tests only", "text only"])
def test_a_run_without_a_source_change_has_nothing_to_prove(tmp_path, kind):
    """A task that only adds tests or only changes text has nothing to prove."""
    if kind == "tests only":
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_calc.py").write_text(TEST_CALC)
        snapshots = [_snap("tests/test_calc.py", None, False)]
    else:
        (tmp_path / "README.md").write_text("fixed text\n")
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_calc.py").write_text(TEST_CALC)
        snapshots = [_snap("README.md", "old text\n"), _snap("tests/test_calc.py", None, False)]
    orch = _orch(tmp_path, *snapshots)
    history = [
        {"role": "user", "content": "docs"},
        _call("c1", "write_file", path="README.md", content="fixed text\n"),
        _reply("c1", {"ok": True}),
        _call("c2", "write_file", path="tests/test_calc.py", content=TEST_CALC),
        _reply("c2", {"ok": True}),
        _call("c3", "bash", command="python -m pytest tests/test_calc.py"),
        _reply("c3", {"result": {"returncode": 0, "stdout": "1 passed"}}),
    ]
    assert proof.proof_target(orch) is None
    assert quality_steps.missing_steps(orch, history, 1, 100, "docs") is None


def test_a_rename_is_not_a_change(tmp_path):
    """The same text under a new name: the pair goes back and nothing is asked."""
    (tmp_path / "new.py").write_text("VALUE = 42\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_new.py").write_text("from new import VALUE\n\n\ndef test_value():\n    assert VALUE == 42\n")
    orch = _orch(
        tmp_path,
        _snap("old.py", "VALUE = 42\n"),
        _snap("new.py", None, False),
        _snap("tests/test_new.py", None, False),
    )
    assert proof.proof_target(orch) is None


def test_a_project_over_the_limit_is_a_note_and_a_log_line_not_a_request(tmp_path):
    """R1: more than 2,000 files — not checked.  The model cannot repair it,
    so it is not a request; the run log and the notes for the user say it."""
    for index in range(2001):
        (tmp_path / f"m{index}.py").write_text("x = 1\n")
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    log = (tmp_path / ".codingAgent" / "run_log.jsonl").read_text(encoding="utf-8")
    assert '"event": "quality_proof"' in log
    assert '"status": "too_big"' in log
    notes = test_notes.build_test_notes(orch, task="fix total", history=history)
    assert notes is not None
    assert "was not checked (too_big)" in notes.markdown
    assert "the change stands without proof" in notes.markdown


def test_a_test_that_does_not_compile_is_not_checked(tmp_path):
    """R1: a syntax error fails with the change itself — the test never ran,
    so its failure proves nothing about the old code: not checked, and the
    reason names the test."""
    _python_project(tmp_path)
    (tmp_path / "tests" / "test_calc.py").write_text("def test_total(:\n    assert total(1, 2) == 3\n")
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    result = proof.prove(orch, 120)
    assert result.status == "not_checked"
    assert "tests/test_calc.py" in result.reason
    assert "with the change itself" in result.reason


def test_a_language_without_a_runner_is_a_note_and_a_log_line_not_a_request(tmp_path):
    """R1: Ruby tests and no Ruby runner — not checked.  Not a request the
    model answers with a turn it cannot use: the run log and the notes say it."""
    (tmp_path / "calc.rb").write_text("def total(a, b) = a + b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.rb").write_text("require_relative '../calc'\n")
    orch = _orch(tmp_path, _snap("calc.rb", "def total(a, b) = a - b\n"), _snap("tests/test_calc.rb", None, False))
    history = _green_run(source="calc.rb", test="tests/test_calc.rb", command="rspec tests/test_calc.rb")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    log = (tmp_path / ".codingAgent" / "run_log.jsonl").read_text(encoding="utf-8")
    assert '"event": "quality_proof"' in log
    assert '"status": "no_runner"' in log
    notes = test_notes.build_test_notes(orch, task="fix total", history=history)
    assert notes is not None
    assert "was not checked (no_runner)" in notes.markdown
    assert "test_calc.rb" in notes.markdown


def test_the_proof_uses_the_time_limit_of_the_related_tests(tmp_path, monkeypatch):
    """The limit comes from the test command of the run, and reaches the copy run."""
    history = _green_run(timeout=17)
    green, limit = proof.run_facts(history)
    assert (green, limit) == (True, 17)
    seen: List[int] = []

    def fake_run(cmd: List[str], cwd: Path, timeout: int):  # noqa: ANN202
        seen.append(timeout)
        return 1, "1 failed"

    monkeypatch.setattr(proof, "_run", fake_run)
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert seen == [17]


def test_the_real_project_is_untouched_and_the_temp_is_gone(tmp_path, monkeypatch):
    """The proof reads the real project and writes only to a temporary copy."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    created: List[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def fake_mkdtemp(*args: Any, **kwargs: Any) -> str:
        path = real_mkdtemp(*args, **kwargs)
        created.append(Path(path))
        return path

    monkeypatch.setattr(proof.tempfile, "mkdtemp", fake_mkdtemp)
    before = _fingerprints(tmp_path)
    assert proof.prove(orch, 120).status == "proved"
    assert _fingerprints(tmp_path) == before
    assert created and not created[0].exists()


def test_a_proof_stopped_mid_check_leaves_nothing_behind(tmp_path, monkeypatch):
    """Stopped between the copy and the verdict: the project is whole, the temp is gone."""
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    created: List[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def fake_mkdtemp(*args: Any, **kwargs: Any) -> str:
        path = real_mkdtemp(*args, **kwargs)
        created.append(Path(path))
        return path

    monkeypatch.setattr(proof.tempfile, "mkdtemp", fake_mkdtemp)

    def stopped(*args: Any, **kwargs: Any) -> None:
        raise ValueError("stopped")

    monkeypatch.setattr(proof, "_run_tests", stopped)
    before = _fingerprints(tmp_path)
    with pytest.raises(ValueError):
        proof.prove(orch, 120)
    assert _fingerprints(tmp_path) == before
    assert created and not created[0].exists()


def test_the_proof_is_recomputed_when_the_facts_change(tmp_path, monkeypatch):
    """The model rewrites the test between requests: the cached verdict must not stand."""
    _python_project(tmp_path)
    (tmp_path / "calc.py").write_text(NEW_CALC + "\n\ndef half(x):\n    return x / 2\n")
    orch = _orch(tmp_path, _snap("calc.py", NEW_CALC), _snap("tests/test_calc.py", None, False))
    calls: List[int] = []
    real_prove = proof.prove

    def counting(orchestrator: Any, timeout: int = 300):  # noqa: ANN202
        calls.append(1)
        return real_prove(orchestrator, timeout)

    monkeypatch.setattr(proof, "prove", counting)
    history = _green_run()
    # The first test never touches ``half``: the old code passes it, the step asks.
    assert quality_steps.missing_steps(orch, history, 1, 100, "add half") is not None
    assert len(calls) == 1
    # The model rewrites the test to check the new function: it fails on the old
    # code, the proof goes quiet, and it had to run again to see that.
    (tmp_path / "tests" / "test_calc.py").write_text("from calc import half\n\n\ndef test_half():\n    assert half(4) == 2\n")
    assert quality_steps.missing_steps(orch, history, 2, 100, "add half") is None
    assert len(calls) == 2


def _has_modern_node() -> bool:
    if shutil.which("node") is None:
        return False
    try:
        import subprocess

        out = subprocess.run(
            ["node", "--version"], capture_output=True, text=True, timeout=15, check=False
        ).stdout.strip()
        return int(out.lstrip("v").split(".")[0]) >= 18
    except Exception:  # a probe, never fatal
        return False


@pytest.mark.skipif(not _has_modern_node(), reason="no node >= 18")
def test_a_javascript_test_that_proves_nothing_is_named(tmp_path):
    """The empty case in JavaScript: the new test passes with the old lib too."""
    old_lib = "export const total = (a, b) => a + b;\n"
    (tmp_path / "lib.js").write_text(old_lib + "\nexport const half = (x) => x / 2;\n")
    (tmp_path / "total.test.js").write_text(
        'import { test } from "node:test";\nimport assert from "node:assert/strict";\n'
        'import { total } from "./lib.js";\n\ntest("total adds", () => {\n  assert.equal(total(1, 2), 3);\n});\n'
    )
    (tmp_path / "package.json").write_text(json.dumps({"name": "demo", "type": "module"}))
    orch = _orch(tmp_path, _snap("lib.js", old_lib), _snap("total.test.js", None, False))
    history = _green_run(source="lib.js", test="total.test.js", command="node --test total.test.js")
    before = _fingerprints(tmp_path)
    request = quality_steps.missing_steps(orch, history, 1, 100, "add half")
    assert request is not None
    assert "total.test.js" in request
    assert "passes with the change put back" in request
    assert _fingerprints(tmp_path) == before


@pytest.mark.skipif(not _has_modern_node(), reason="no node >= 18")
def test_a_javascript_change_is_proved_by_node_tests(tmp_path):
    """The JavaScript way: ``node --test`` runs the new test in the copy."""
    old_lib = "export const total = (a, b) => a - b;\n"
    (tmp_path / "lib.js").write_text("export const total = (a, b) => a + b;\n")
    (tmp_path / "total.test.js").write_text(
        'import { test } from "node:test";\nimport assert from "node:assert/strict";\n'
        'import { total } from "./lib.js";\n\ntest("total adds", () => {\n  assert.equal(total(1, 2), 3);\n});\n'
    )
    (tmp_path / "package.json").write_text(json.dumps({"name": "demo", "type": "module"}))
    orch = _orch(tmp_path, _snap("lib.js", old_lib), _snap("total.test.js", None, False))
    history = _green_run(source="lib.js", test="total.test.js", command="node --test total.test.js")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None


def _invented(monkeypatch, tool: str, outcomes: List[Tuple[int, str]]) -> List[List[str]]:
    """An invented runner (R1): *tool* is the only program installed, and
    every run takes the next ``(return code, output)`` of *outcomes* — the
    last one answers for every later run.  The first run is the one with the
    change; the rest are on the old source.  Returns the seen commands."""
    monkeypatch.setattr(proof.shutil, "which", lambda name: f"/invented/{name}" if name == tool else None)
    seen: List[List[str]] = []

    def fake_run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:  # noqa: ANN202
        seen.append([str(part) for part in cmd])
        return outcomes[min(len(seen) - 1, len(outcomes) - 1)]

    monkeypatch.setattr(proof, "_run", fake_run)
    return seen


def test_a_csharp_test_that_proves_nothing_is_named(tmp_path, monkeypatch):
    """R1: the empty case in C#, with an invented runner — the machine's
    ``dotnet`` and its package restore are not part of the test."""
    old_calc = "public static class Calc\n{\n    public static int Total(int a, int b) => a + b;\n}\n"
    (tmp_path / "Calc.csproj").write_text(_CSPROJ)
    (tmp_path / "Calc.cs").write_text(
        old_calc + "\npublic static class More\n{\n    public static int Half(int x) => x / 2;\n}\n"
    )
    (tmp_path / "CalcTests.cs").write_text(
        "using Xunit;\n\npublic class CalcTests\n{\n    [Fact]\n"
        "    public void TotalAdds() => Assert.Equal(3, Calc.Total(1, 2));\n}\n"
    )
    passed = (0, "Passed!  - Failed: 0, Passed: 1, Skipped: 0")
    seen = _invented(monkeypatch, "dotnet", [passed])
    orch = _orch(tmp_path, _snap("Calc.cs", old_calc), _snap("CalcTests.cs", None, False))
    history = _green_run(source="Calc.cs", test="CalcTests.cs", command="dotnet test")
    before = _fingerprints(tmp_path)
    request = quality_steps.missing_steps(orch, history, 1, 100, "add half")
    assert request is not None
    assert "CalcTests.cs" in request
    assert "passes with the change put back" in request
    assert _fingerprints(tmp_path) == before
    # The test ran twice: once with the change, once with the old source.
    assert len(seen) == 2
    assert seen[0][0] == "dotnet"


def test_a_csharp_change_is_proved_by_dotnet_test(tmp_path, monkeypatch):
    """The compiled way, with an invented runner: the test passes with the
    change and fails on the old class — the proof is real."""
    new_calc = "public static class Calc\n{\n    public static int Total(int a, int b) => a + b;\n}\n"
    old_calc = "public static class Calc\n{\n    public static int Total(int a, int b) => a - b;\n}\n"
    (tmp_path / "Calc.csproj").write_text(_CSPROJ)
    (tmp_path / "Calc.cs").write_text(new_calc)
    (tmp_path / "CalcTests.cs").write_text(
        "using Xunit;\n\npublic class CalcTests\n{\n    [Fact]\n"
        "    public void TotalAdds() => Assert.Equal(3, Calc.Total(1, 2));\n}\n"
    )
    _invented(
        monkeypatch,
        "dotnet",
        [(0, "Passed!  - Failed: 0, Passed: 1, Skipped: 0"),
         (1, "Failed!  - Failed: 1, Passed: 0, Skipped: 0")],
    )
    orch = _orch(tmp_path, _snap("Calc.cs", old_calc), _snap("CalcTests.cs", None, False))
    history = _green_run(source="Calc.cs", test="CalcTests.cs", command="dotnet test")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None


# --- R1: the tests run with the change first; not-checked goes to the notes


def test_a_test_that_fails_with_the_change_itself_is_not_checked(tmp_path):
    """R1: the change makes ``total`` multiply; the new test expects the sum.
    It fails with the change itself — its failure proves nothing about the
    old code, so the proof is not checked and the reason names the test."""
    (tmp_path / "calc.py").write_text("def total(a, b):\n    return a * b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(TEST_CALC)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    result = proof.prove(orch, 120)
    assert result.status == "not_checked"
    assert "tests/test_calc.py" in result.reason
    assert "with the change itself" in result.reason
    # Not a request either: the notes for the user carry it.
    history = _green_run()
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    notes = test_notes.build_test_notes(orch, task="fix total", history=history)
    assert notes is not None
    assert "was not checked (not_checked)" in notes.markdown


def test_the_projects_own_environment_runs_its_own_tests(tmp_path, monkeypatch):
    """R1: the project has a ``.venv`` with pytest — its interpreter runs the
    project's tests, not the interpreter of the harness."""
    _python_project(tmp_path)
    (tmp_path / ".venv" / "Scripts").mkdir(parents=True)
    venv_python = tmp_path / ".venv" / "Scripts" / "python.exe"
    venv_python.touch()
    probes: List[List[str]] = []

    def fake_subprocess(cmd: Any, **kwargs: Any) -> Any:  # noqa: ANN202
        probes.append([str(part) for part in cmd])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(proof.subprocess, "run", fake_subprocess)
    runs: List[List[str]] = []

    def fake_run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:  # noqa: ANN202
        runs.append([str(part) for part in cmd])
        return 0, "1 passed"

    monkeypatch.setattr(proof, "_run", fake_run)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    assert proof.prove(orch, 120).status == "proved_nothing"
    # The probe asked whether the project's environment has pytest …
    assert probes and probes[0][0] == str(venv_python)
    assert "-c" in probes[0]
    # … and both test runs — with the change and on the old source — are its.
    assert runs and all(run[0] == str(venv_python) for run in runs)


def test_a_java_change_is_proved_by_maven(tmp_path, monkeypatch):
    """R1: a Java project with a ``pom.xml`` and an invented ``mvn``: the new
    test passes with the change and fails on the old class."""
    (tmp_path / "pom.xml").write_text("<project><modelVersion>4.0.0</modelVersion></project>\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Calc.java").write_text("class Calc { int total(int a, int b) { return a + b; } }\n")
    (tmp_path / "src" / "test").mkdir()
    (tmp_path / "src" / "test" / "java").mkdir()
    (tmp_path / "src" / "test" / "java" / "CalcTest.java").write_text(
        "class CalcTest { void totalAdds() { assert new Calc().total(1, 2) == 3; } }\n"
    )
    seen = _invented(monkeypatch, "mvn", [(0, "BUILD SUCCESS"), (1, "BUILD FAILURE")])
    orch = _orch(
        tmp_path,
        _snap("src/Calc.java", "class Calc { int total(int a, int b) { return a - b; } }\n"),
        _snap("src/test/java/CalcTest.java", None, False),
    )
    history = _green_run(source="src/Calc.java", test="src/test/java/CalcTest.java", command="mvn test")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert seen[0][:4] == ["mvn", "-q", "test", "-Dtest=CalcTest"]


def test_a_java_change_is_proved_by_gradle(tmp_path, monkeypatch):
    """R1: the same project under Gradle, with the wrapper: ``gradlew test``
    over the changed test class."""
    (tmp_path / "build.gradle").write_text("apply plugin: 'java'\n")
    wrapper = tmp_path / "gradlew"
    wrapper.write_text("#!/bin/sh\nexec gradle \"$@\"\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Calc.java").write_text("class Calc { int total(int a, int b) { return a + b; } }\n")
    (tmp_path / "src" / "test").mkdir()
    (tmp_path / "src" / "test" / "java").mkdir()
    (tmp_path / "src" / "test" / "java" / "CalcTest.java").write_text(
        "class CalcTest { void totalAdds() { assert new Calc().total(1, 2) == 3; } }\n"
    )
    seen = _invented(monkeypatch, "gradle", [(0, "BUILD SUCCESSFUL"), (1, "BUILD FAILED")])
    orch = _orch(
        tmp_path,
        _snap("src/Calc.java", "class Calc { int total(int a, int b) { return a - b; } }\n"),
        _snap("src/test/java/CalcTest.java", None, False),
    )
    history = _green_run(source="src/Calc.java", test="src/test/java/CalcTest.java", command="gradle test")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert seen[0][-2:] == ["--tests", "CalcTest"]
    assert "test" in seen[0]


def test_a_go_change_is_proved_by_go_test(tmp_path, monkeypatch):
    """R1: a Go project with an invented ``go``: ``go test`` runs the new test
    in the copy; it passes with the change and fails on the old one."""
    (tmp_path / "calc.go").write_text("package main\n\nfunc total(a, b int) int { return a + b }\n")
    (tmp_path / "calc_test.go").write_text(
        "package main\n\nimport \"testing\"\n\nfunc TestTotal(t *testing.T) {\n"
        "\tif total(1, 2) != 3 {\n\t\tt.Fatalf(\"got %d\", total(1, 2))\n\t}\n}\n"
    )
    seen = _invented(monkeypatch, "go", [(0, "ok  \tcalc\t0.1s"), (1, "FAIL\tcalc\t0.1s")])
    orch = _orch(
        tmp_path,
        _snap("calc.go", "package main\n\nfunc total(a, b int) int { return a - b }\n"),
        _snap("calc_test.go", None, False),
    )
    history = _green_run(source="calc.go", test="calc_test.go", command="go test ./...")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert seen[0] == ["go", "test", "."]


def test_a_rust_change_is_proved_by_cargo_test(tmp_path, monkeypatch):
    """R1: a Rust project with an invented ``cargo``: ``cargo test --test``
    runs the new integration test; it passes with the change, fails on the old."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "lib.rs").write_text("pub fn total(a: i32, b: i32) -> i32 { a + b }\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_total.rs").write_text(
        "use demo::total;\n\n#[test]\nfn total_adds() {\n    assert_eq!(total(1, 2), 3);\n}\n"
    )
    seen = _invented(monkeypatch, "cargo", [(0, "test result: ok. 1 passed"), (1, "test result: FAILED")])
    orch = _orch(
        tmp_path,
        _snap("src/lib.rs", "pub fn total(a: i32, b: i32) -> i32 { a - b }\n"),
        _snap("tests/test_total.rs", None, False),
    )
    history = _green_run(source="src/lib.rs", test="tests/test_total.rs", command="cargo test")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None
    assert seen[0] == ["cargo", "test", "--test", "test_total"]

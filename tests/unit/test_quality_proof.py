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

R1 adds the corrections of the review: the tests run with the change first,
a test that fails with the change itself is not checked and the notes say
so, and the project's own environment runs its own tests.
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


def test_a_project_over_the_limit_is_said_to_be_unchecked(tmp_path):
    """More than 2,000 files: not checked, and the step says so — it does not pretend."""
    for index in range(2001):
        (tmp_path / f"m{index}.py").write_text("x = 1\n")
    _python_project(tmp_path)
    orch = _orch(tmp_path, _snap("calc.py", OLD_CALC), _snap("tests/test_calc.py", None, False))
    request = quality_steps.missing_steps(orch, _green_run(), 1, 100, "fix total")
    assert request is not None
    assert "was not checked" in request
    assert "do not claim it is tested" in request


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


def test_a_language_without_a_runner_is_said_to_be_unchecked(tmp_path):
    """Ruby tests and no Ruby runner: not checked, said so, no false proof."""
    (tmp_path / "calc.rb").write_text("def total(a, b) = a + b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.rb").write_text("require_relative '../calc'\n")
    orch = _orch(tmp_path, _snap("calc.rb", "def total(a, b) = a - b\n"), _snap("tests/test_calc.rb", None, False))
    history = _green_run(source="calc.rb", test="tests/test_calc.rb", command="rspec tests/test_calc.rb")
    request = quality_steps.missing_steps(orch, history, 1, 100, "fix total")
    assert request is not None
    assert "was not checked" in request
    assert "test_calc.rb" in request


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


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="no dotnet")
def test_a_csharp_test_that_proves_nothing_is_named(tmp_path):
    """The empty case in C#: the new test passes with the old class too."""
    old_calc = "public static class Calc\n{\n    public static int Total(int a, int b) => a + b;\n}\n"
    (tmp_path / "Calc.csproj").write_text(_CSPROJ)
    (tmp_path / "Calc.cs").write_text(
        old_calc + "\npublic static class More\n{\n    public static int Half(int x) => x / 2;\n}\n"
    )
    (tmp_path / "CalcTests.cs").write_text(
        "using Xunit;\n\npublic class CalcTests\n{\n    [Fact]\n"
        "    public void TotalAdds() => Assert.Equal(3, Calc.Total(1, 2));\n}\n"
    )
    orch = _orch(tmp_path, _snap("Calc.cs", old_calc), _snap("CalcTests.cs", None, False))
    history = _green_run(source="Calc.cs", test="CalcTests.cs", command="dotnet test")
    before = _fingerprints(tmp_path)
    request = quality_steps.missing_steps(orch, history, 1, 100, "add half")
    assert request is not None
    assert "CalcTests.cs" in request
    assert "passes with the change put back" in request
    assert _fingerprints(tmp_path) == before


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="no dotnet")
def test_a_csharp_change_is_proved_by_dotnet_test(tmp_path):
    """The compiled way: ``dotnet test`` with a filter over the changed test class."""
    (tmp_path / "Calc.csproj").write_text(_CSPROJ)
    (tmp_path / "Calc.cs").write_text("public static class Calc\n{\n    public static int Total(int a, int b) => a - b;\n}\n")
    (tmp_path / "CalcTests.cs").write_text(
        "using Xunit;\n\npublic class CalcTests\n{\n    [Fact]\n"
        "    public void TotalAdds() => Assert.Equal(3, Calc.Total(1, 2));\n}\n"
    )
    orch = _orch(
        tmp_path,
        _snap("Calc.cs", "public static class Calc\n{\n    public static int Total(int a, int b) => a - b;\n}\n"),
        _snap("CalcTests.cs", None, False),
    )
    history = _green_run(source="Calc.cs", test="CalcTests.cs", command="dotnet test")
    assert quality_steps.missing_steps(orch, history, 1, 100, "fix total") is None


# --- R1: the tests run with the change first; the project runs its own tests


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

"""PK-6: the .NET pack builds, tests and teaches the model."""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration.graph.untried_conditions import is_shown, is_test
from src.core.packs.detect import packs_for
from src.core.packs.run_checks import run_pack_checks

MANIFEST = Path(__file__).resolve().parents[2] / "src" / "config" / "packs" / "dotnet" / "pack.json"


def test_detect_patterns():
    manifest = Path(MANIFEST)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data["name"] == "dotnet" and data["visual"] is False
    assert set(data["detect"]) == {"*.sln", "*.slnx", "*.csproj"}
    checks = {c["name"]: c for c in data["checks"]}
    assert checks["build"]["command"] == ["dotnet", "build", "{project_file}", "--nologo", "-v", "q"]
    assert checks["build"]["when"] == "always" and checks["build"]["timeout_s"] == 300
    assert checks["build"]["needs"] == "dotnet"
    assert checks["test"]["command"][:4] == ["dotnet", "test", "{project_file}", "--nologo"]
    assert checks["test"]["when"] == "small" and checks["test"]["timeout_s"] == 300


def test_skill_at_most_sixty_lines():
    skill = Path(MANIFEST).parent / "skills" / "dotnet-checks" / "SKILL.md"
    lines = skill.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 60
    text = "\n".join(lines).lower()
    for word in ("build", "test", "filter", "csproj", "sln"):
        assert word in text


@pytest.mark.parametrize("name,expected", [
    ("FooTests.cs", True), ("FooTest.cs", True), ("src/Foo.Tests/Thing.cs", True),
    ("Tests/Foo.cs", True), ("Assets/Test/a.gd", True), ("TEST_a.py", True),
    ("Contests.cs", False), ("Latest.cs", False), ("Foo.cs", False),
])
def test_test_naming(name, expected):
    assert is_test(name) is expected
    assert is_shown(name) is not expected


@pytest.mark.parametrize("folder", sorted({"tests", "test", "testing", "__tests__", "spec", "specs"}))
def test_test_folders(folder):
    assert is_test(f"{folder}/Thing.cs") and not is_shown(f"{folder}/Thing.cs")


def test_graph_runs_dotnet_for_csproj(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "App.csproj").touch()
    (root / "AppTests.cs").touch()
    user = tmp_path / "user"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(user))
    monkeypatch.setenv("DOTNET_BIN", shutil.which("dotnet") or "dotnet")
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    monkeypatch.setattr("src.tools.sandbox_setting.counts_without_sandbox", lambda: True)
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0, sandbox_enforced=True, stdout="", stderr="")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", run)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools.shutil.which", lambda tool: "dotnet")
    monkeypatch.setattr("src.tools.sandbox_setting.counts_without_sandbox", lambda: True)
    orch = SimpleNamespace(working_dir=root, trusted=True)
    results = run_pack_checks(orch, root, ["AppTests.cs"], True, lambda: False)
    assert results["custom_cmd_dotnet_build"]["status"] == "ok"
    assert calls[-1][-5:] == ["--nologo", "-v", "q", "--filter", "FullyQualifiedName~AppTests"]
    results = run_pack_checks(orch, root, ["App.cs"], False, lambda: False)
    assert [c[1] for c in calls[-2:] if c[1] in ("build", "test")] == ["build", "test"]


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="dotnet not installed")
def test_compiler_error_fails(tmp_path, monkeypatch):
    root = tmp_path / "broken"
    root.mkdir()
    (root / "Broken.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>',
        encoding="utf-8")
    (root / "Bad.cs").write_text("namespace Broken; public class Bad { public int X => ; }", encoding="utf-8")
    user = tmp_path / "user"
    (user / "packs" / "dotnet").mkdir(parents=True)
    shutil.copy(MANIFEST, user / "packs" / "dotnet" / "pack.json")
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(user))
    monkeypatch.setenv("DOTNET_BIN", shutil.which("dotnet"))
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools.shutil.which", lambda tool: "dotnet")
    monkeypatch.setattr("src.tools.sandbox_setting.counts_without_sandbox", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools._run_subprocess",
                        lambda argv, **kw: SimpleNamespace(returncode=1, sandbox_enforced=True, stdout="", stderr="CS0000"))
    results = run_pack_checks(SimpleNamespace(trusted=True), root, ["Bad.cs"], True, lambda: False)
    assert results["custom_cmd_dotnet_build"]["status"] == "fail", results


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="dotnet not installed")
def test_real_dotnet_green_then_red(tmp_path, monkeypatch):
    project = tmp_path / "RealCs"
    project.mkdir()
    (project / "RealCs.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net$(BundledNETCoreAppTargetFrameworkVersion)</TargetFramework>'
        '<UseAppHost>false</UseAppHost><OutputType>Exe</OutputType></PropertyGroup></Project>',
        encoding="utf-8",
    )
    (project / "NuGet.config").write_text("<configuration><packageSources><clear/></packageSources></configuration>", encoding="utf-8")
    (project / "Class1.cs").write_text(
        "namespace RealCs; public class Class1 { public int Add(int a, int b) => a + b; }", encoding="utf-8")
    (project / "Class1Tests.cs").write_text(
        "namespace RealCs; public class Class1Tests "
        "{ public static void Main() { var c = new Class1(); if (c.Add(1, 2) != 3) System.Environment.Exit(1); } }",
        encoding="utf-8")
    user = tmp_path / "user"
    (user / "packs" / "dotnet").mkdir(parents=True)
    shutil.copy(MANIFEST, user / "packs" / "dotnet" / "pack.json")
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(user))
    monkeypatch.setenv("DOTNET_BIN", shutil.which("dotnet"))
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: False)
    monkeypatch.setattr("src.tools.sandbox_setting.counts_without_sandbox", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools._run_subprocess",
                        lambda argv, **kw: subprocess.run([argv[0], *argv[1:]], capture_output=True, text=True, check=False,
                                                          cwd=kw.get("cwd"), timeout=300))

    def run(small: bool):
        return run_pack_checks(SimpleNamespace(trusted=True), project, ["Class1.cs"], small, lambda: False)

    ok = run(True)
    assert ok["custom_cmd_dotnet_build"]["status"] == "ok", ok
    (project / "Class1.cs").write_text(
        "namespace RealCs; public class Class1 { public int Add(int a, int b) => a + b; } BROKEN", encoding="utf-8")
    bad = run(True)
    assert bad["custom_cmd_dotnet_build"]["status"] == "fail", bad


def test_dotnet_missing_is_skipped(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "App.csproj").touch()
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DOTNET_BIN", raising=False)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools.shutil.which", lambda tool: None)
    results = run_pack_checks(SimpleNamespace(trusted=True), root, ["App.cs"], True, lambda: False)
    entry = results["custom_cmd_dotnet_build"]
    assert entry["status"] == "skipped" and entry["reason"] == "dotnet is not installed"
    assert entry["unchecked"]


def _checks(monkeypatch, tmp_path, returncode=0, stdout=""):
    calls = []

    def run(argv, **_):
        calls.append(argv)
        return SimpleNamespace(returncode=returncode, sandbox_enforced=True, stdout=stdout, stderr="")

    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "user"))
    monkeypatch.setenv("DOTNET_BIN", sys.executable)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", run)
    root = tmp_path / "repo"
    root.mkdir()
    return root, calls, lambda *names: run_pack_checks(SimpleNamespace(trusted=True), root, names, True, lambda: False)


def test_a_solution_beside_a_project_is_named(tmp_path, monkeypatch):
    """`dotnet build FOLDER` ends with MSB1050 there; every Godot project with C# looks like this."""
    root, calls, check = _checks(monkeypatch, tmp_path)
    (root / "My Game.sln").touch()
    (root / "Game.csproj").touch()
    check("Unit.cs")
    assert calls[0][1:3] == ["build", str(root / "My Game.sln")]
    (root / "Other.sln").touch()
    check("Unit.cs")
    assert calls[-1][1:3] == ["build", str(root / "Game.csproj")]
    (root / "Other.csproj").touch()
    count = len(calls)
    entry = check("Unit.cs")["custom_cmd_dotnet_build"]
    assert entry["status"] == "skipped" and entry["unchecked"] and len(calls) == count


def test_no_network_is_not_the_fault_of_the_change(tmp_path, monkeypatch):
    root, _, check = _checks(monkeypatch, tmp_path, 1, "App.csproj : error NU1301: Unable to load the service index")
    (root / "App.csproj").touch()
    entry = check("Unit.cs")["custom_cmd_dotnet_build"]
    assert entry["status"] == "skipped" and entry["unchecked"] and "fetched" in entry["reason"]


def test_a_script_beside_the_project_builds_nothing(tmp_path, monkeypatch):
    root, calls, check = _checks(monkeypatch, tmp_path)
    (root / "App.csproj").touch()
    assert check("tools/export.py", "readme.html") == {} and not calls
    assert check("App.csproj") and calls


def test_the_reason_of_a_missing_program_stays():
    from src.core.orchestration.unfinished import set_aside_unchecked

    results = {"custom_cmd_dotnet_build": {"status": "skipped", "error": "missing_toolchain", "reason": "dotnet is not installed"}}
    set_aside_unchecked(results)
    assert results["custom_cmd_dotnet_build"]["reason"] == "dotnet is not installed"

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


# PK-22 part 2 (the PK-6 review note): tests in a project of their own
# beside the changed one are run too — the referring test project is
# found by its <ProjectReference> to the changed project file and by a
# test marker in its .csproj; its own related tests run through its
# project file.  No real dotnet: DOTNET_BIN=sys.executable, _run_subprocess
# records argv.


def test_a_change_also_runs_the_test_project_that_refers_to_it(tmp_path, monkeypatch):
    """PK-22 part 2: the referring test project's related tests run."""
    root, calls, check = _checks(monkeypatch, tmp_path)
    app = root / "App"
    app.mkdir()
    (app / "App.csproj").touch()
    (app / "Service.cs").touch()
    tests = root / "App.Tests"
    tests.mkdir()
    (tests / "App.Tests.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
        '<ProjectReference Include="../App/App.csproj" />'
        '</ItemGroup><ItemGroup>'
        '<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.8.0" />'
        '</ItemGroup></Project>',
        encoding="utf-8",
    )
    (tests / "ServiceTests.cs").touch()
    results = check("App/Service.cs")
    # The changed project holds no tests of its own: its own test check is skipped.
    assert results["custom_cmd_dotnet_test"]["reason"] == "no related tests"
    # The referring test project runs through its own project file.
    test_calls = [
        c for c in calls
        if len(c) > 1 and c[1] == "test" and any("App.Tests.csproj" in str(part) for part in c)
    ]
    assert test_calls, calls
    assert test_calls[0][-2:] == ["--filter", "FullyQualifiedName~ServiceTests"]
    entry = results.get("custom_cmd_dotnet_test_App_Tests")
    assert entry is not None and entry["status"] == "ok", results


def test_a_referring_project_without_a_test_marker_does_not_run(tmp_path, monkeypatch):
    """The reference alone is not enough: the project must look like a test project."""
    root, calls, check = _checks(monkeypatch, tmp_path)
    app = root / "App"
    app.mkdir()
    (app / "App.csproj").touch()
    (app / "Service.cs").touch()
    cli = root / "Cli"
    cli.mkdir()
    (cli / "Cli.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
        '<ProjectReference Include="../App/App.csproj" />'
        '</ItemGroup></Project>',
        encoding="utf-8",
    )
    check("App/Service.cs")
    assert not [c for c in calls if len(c) > 1 and c[1] == "test"], calls


def test_a_referring_test_project_without_related_tests_says_so(tmp_path, monkeypatch):
    """No test named after the change: the referring run is skipped with a reason."""
    root, calls, check = _checks(monkeypatch, tmp_path)
    app = root / "App"
    app.mkdir()
    (app / "App.csproj").touch()
    (app / "Service.cs").touch()
    tests = root / "App.Tests"
    tests.mkdir()
    (tests / "App.Tests.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
        '<ProjectReference Include="../App/App.csproj" />'
        '<PackageReference Include="xunit" Version="2.6.0" />'
        '</ItemGroup></Project>',
        encoding="utf-8",
    )
    (tests / "UnrelatedTests.cs").touch()
    results = check("App/Service.cs")
    entry = results.get("custom_cmd_dotnet_test_App_Tests")
    assert entry is not None and entry["status"] == "skipped", results
    assert "no related tests" in entry.get("reason", ""), entry
    assert not [c for c in calls if len(c) > 1 and c[1] == "test"], calls


def test_a_test_project_inside_build_output_does_not_run(tmp_path, monkeypatch):
    """The walk prunes whole_suite._SKIP folders: build output is not a source project."""
    root, calls, check = _checks(monkeypatch, tmp_path)
    app = root / "App"
    app.mkdir()
    (app / "App.csproj").touch()
    (app / "Service.cs").touch()
    stale = root / "build" / "App.Tests"
    stale.mkdir(parents=True)
    (stale / "App.Tests.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
        '<ProjectReference Include="../App/App.csproj" />'
        '<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.8.0" />'
        '</ItemGroup></Project>',
        encoding="utf-8",
    )
    (stale / "ServiceTests.cs").touch()
    results = check("App/Service.cs")
    # The pruned copy never runs; the only test key is the changed project's own.
    assert "custom_cmd_dotnet_test_App_Tests" not in results, results
    assert not [c for c in calls if len(c) > 1 and c[1] == "test"
                and any("build" in str(part) for part in c)], calls


def test_two_referring_test_projects_both_run(tmp_path, monkeypatch):
    """App.Tests and App.IntegrationTests beside the change: both run, both keyed."""
    root, calls, check = _checks(monkeypatch, tmp_path)
    app = root / "App"
    app.mkdir()
    (app / "App.csproj").touch()
    (app / "Service.cs").touch()
    for folder, project_file, test_file, marker in [
        ("App.Tests", "App.Tests.csproj", "ServiceTests.cs", "Microsoft.NET.Test.Sdk"),
        ("App.IntegrationTests", "App.IntegrationTests.csproj", "ServiceContractTests.cs", "xunit"),
    ]:
        tests = root / folder
        tests.mkdir()
        (tests / project_file).write_text(
            '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
            '<ProjectReference Include="../App/App.csproj" />'
            f'<PackageReference Include="{marker}" Version="17.8.0" />'
            '</ItemGroup></Project>',
            encoding="utf-8",
        )
        (tests / test_file).touch()
    results = check("App/Service.cs")
    first = results.get("custom_cmd_dotnet_test_App_Tests")
    second = results.get("custom_cmd_dotnet_test_App_IntegrationTests")
    assert first is not None and first["status"] == "ok", results
    assert second is not None and second["status"] == "ok", results
    ran = [" ".join(str(part) for part in c) for c in calls if len(c) > 1 and c[1] == "test"]
    assert any("App.Tests.csproj" in text for text in ran), ran
    assert any("App.IntegrationTests.csproj" in text for text in ran), ran

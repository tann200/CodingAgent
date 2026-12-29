"""D5 (CI-8): the Java pack (Maven, Gradle, Selenide), and the command that
runs one test here.

The tests need no Java and no browser: they check the command that would
run, for Windows and Linux, for Maven and Gradle with and without a wrapper,
for a project that is a part of a larger one, and that Selenide is recognised
by its dependency.  The command is built by ``src.core.ci.rerun``.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.core.ci.rerun import (
    allure_agent_prefix,
    has_selenide,
    java_build_tool,
    java_command,
    java_wrapper,
    rerun_command,
)

MANIFEST = (
    Path(__file__).resolve().parents[2]
    / "src" / "config" / "packs" / "java" / "pack.json"
)


def _project(tmp_path: Path, files: dict[str, str], name: str = "proj") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


# ------------------------------------------------------- the pack itself


def test_the_pack_is_recognised_by_its_build_files():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["name"] == "java"
    assert data["visual"] is False
    assert set(data["detect"]) >= {"pom.xml", "build.gradle", "build.gradle.kts"}


def test_selenide_is_recognised_by_its_dependency(tmp_path):
    root = _project(
        tmp_path,
        {
            "pom.xml": (
                "<project><dependencies><dependency>"
                "<groupId>com.codeborne</groupId><artifactId>selenide</artifactId>"
                "</dependency></dependencies></project>"
            )
        },
    )
    assert has_selenide(root) is True


def test_selenide_is_absent_when_no_dependency(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project><dependencies/></project>"})
    assert has_selenide(root) is False


# -------------------------------------------- the build tool and wrapper


def test_maven_is_chosen_by_its_pom(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"})
    assert java_build_tool(root) == "maven"


def test_gradle_is_chosen_by_its_build_file(tmp_path):
    assert java_build_tool(_project(tmp_path, {"build.gradle": ""}, name="g1")) == "gradle"


def test_gradle_kts_is_chosen(tmp_path):
    assert java_build_tool(_project(tmp_path, {"build.gradle.kts": ""}, name="g2")) == "gradle"


def test_no_build_file_means_no_tool(tmp_path):
    root = _project(tmp_path, {"README.md": "x"}, name="empty")
    assert java_build_tool(root) is None


def test_the_wrapper_is_found(tmp_path):
    maven = _project(tmp_path, {"pom.xml": "<project/>", "mvnw": ""}, name="m")
    assert java_wrapper(maven, "maven") == "mvnw"
    gradle = _project(tmp_path, {"build.gradle": "", "gradlew": ""}, name="g")
    assert java_wrapper(gradle, "gradle") == "gradlew"


def test_no_wrapper_means_none(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="nw")
    assert java_wrapper(root, "maven") is None


# ---- break inputs of my own: a real project the ticket does not name ----


def test_a_wrapper_without_a_build_file_is_not_a_tool(tmp_path):
    # gradlew alone is not a Gradle project; the build file decides.
    root = _project(tmp_path, {"gradlew": ""}, name="lonely")
    assert java_build_tool(root) is None


def test_two_build_files_still_give_one_answer(tmp_path):
    # A project mid-migration can hold both; the answer is one, and named.
    root = _project(
        tmp_path, {"pom.xml": "<project/>", "build.gradle": ""}, name="both"
    )
    assert java_build_tool(root) in ("maven", "gradle")


# ------------------------------------------------ the command that runs


def test_maven_wrapper_on_linux(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>", "mvnw": ""}, name="m1")
    assert java_command(root, "CartTest", "checkout", windows=False) == [
        "./mvnw", "test", "-Dtest=CartTest#checkout"
    ]


def test_maven_wrapper_on_windows(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>", "mvnw.cmd": ""}, name="m2")
    assert java_command(root, "CartTest", "checkout", windows=True) == [
        "mvnw.cmd", "test", "-Dtest=CartTest#checkout"
    ]


def test_maven_without_a_wrapper_uses_the_installed_program(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="m3")
    assert java_command(root, "CartTest", "checkout", windows=False) == [
        "mvn", "test", "-Dtest=CartTest#checkout"
    ]


def test_gradle_wrapper_on_linux(tmp_path):
    root = _project(tmp_path, {"build.gradle": "", "gradlew": ""}, name="g1")
    assert java_command(root, "CartTest", "checkout", windows=False) == [
        "./gradlew", "test", "--tests", "CartTest.checkout"
    ]


def test_gradle_wrapper_on_windows(tmp_path):
    root = _project(tmp_path, {"build.gradle": "", "gradlew.bat": ""}, name="g2")
    assert java_command(root, "CartTest", "checkout", windows=True) == [
        "gradlew.bat", "test", "--tests", "CartTest.checkout"
    ]


def test_gradle_without_a_wrapper_uses_the_installed_program(tmp_path):
    root = _project(tmp_path, {"build.gradle": ""}, name="g3")
    assert java_command(root, "CartTest", "checkout", windows=False) == [
        "gradle", "test", "--tests", "CartTest.checkout"
    ]


def test_the_wrapper_comes_before_the_installed_program(tmp_path):
    # Both the wrapper and an installed program are present: the wrapper wins.
    root = _project(tmp_path, {"pom.xml": "<project/>", "mvnw": ""}, name="m4")
    assert java_command(root, "CartTest", "checkout", windows=False)[0] == "./mvnw"


def test_one_class_without_a_method(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="m5")
    assert java_command(root, "CartTest", None, windows=False) == [
        "mvn", "test", "-Dtest=CartTest"
    ]
    gradle = _project(tmp_path, {"build.gradle": ""}, name="g4")
    assert java_command(gradle, "CartTest", None, windows=False) == [
        "gradle", "test", "--tests", "CartTest"
    ]


def test_a_title_with_special_characters_is_not_split(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="m6")
    command = java_command(root, "CartTest", "checkout $ (x)", windows=False)
    assert command[-1] == "-Dtest=CartTest#checkout $ (x)"


# ------------------------------------------------------- Allure 3 (CI-8)


def test_allure_three_adds_the_agent_prefix_to_java(tmp_path):
    root = _project(
        tmp_path,
        {
            "pom.xml": (
                "<project><dependencies><dependency>"
                "<groupId>io.qameta.allure</groupId><artifactId>allure-junit5</artifactId>"
                "<version>3.0.0</version></dependency></dependencies></project>"
            )
        },
        name="a1",
    )
    assert allure_agent_prefix(root) == ["allure", "agent", "--"]
    assert java_command(root, "CartTest", "checkout", windows=False)[:3] == [
        "allure", "agent", "--"
    ]


# ---------------------------------------------------------- a monorepo


def test_a_part_of_a_larger_project_uses_its_own_build_file(tmp_path):
    root = tmp_path / "mono"
    service = root / "services" / "cart"
    service.mkdir(parents=True)
    (service / "build.gradle").write_text("", encoding="utf-8")
    assert java_build_tool(service) == "gradle"
    assert java_command(service, "CartTest", "checkout", windows=False)[0] == "gradle"


# ------------------------------------ from a failed test to the command


def _case(name, full_name, suite, status="failed"):
    from src.core.ci.report_files import TestCase

    return TestCase(
        name=name,
        full_name=full_name,
        suite=suite,
        status=status,
        message="boom",
        trace=None,
        duration_ms=None,
        start_ms=None,
        labels={},
        history_id=None,
        tries=1,
        unstable=False,
        attachments=(),
    )


def test_a_failed_java_test_maps_to_its_command(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="m7")
    case = _case("checkout", "com.shop.CartTest.checkout", "com.shop.CartTest")
    result = rerun_command(case, root, windows=False)
    assert result["framework"] == "java"
    assert result["command"][-1] == "-Dtest=com.shop.CartTest#checkout"


def test_a_case_that_is_neither_says_so(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="m8")
    case = _case("something", "some thing", "notes.txt")
    result = rerun_command(case, root, windows=False)
    assert result["framework"] is None
    assert result.get("message")


# -------------------------------------------- the pack script itself


SCRIPT = MANIFEST.parent / "scripts" / "java_check.py"


def _load_script():
    import importlib.util

    spec = importlib.util.spec_from_file_location("java_check_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_pack_script_is_present():
    assert SCRIPT.is_file()


def test_the_script_builds_the_maven_wrapper_plan(tmp_path):
    mod = _load_script()
    root = _project(tmp_path, {"pom.xml": "<project/>", "mvnw": ""}, name="s1")
    assert mod.commands(root, [], windows=False) == [("build", ["./mvnw", "test-compile"])]


def test_the_script_builds_the_gradle_installed_plan(tmp_path):
    mod = _load_script()
    root = _project(tmp_path, {"build.gradle": ""}, name="s2")
    assert mod.commands(root, [], windows=False) == [("build", ["gradle", "testClasses"])]


def test_the_script_runs_a_changed_test_class(tmp_path):
    mod = _load_script()
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="s3")
    plan = mod.commands(root, ["src/test/java/com/shop/CartTest.java"], windows=False)
    assert plan[-1] == ("test", ["mvn", "test", "-Dtest=com.shop.CartTest"])


def test_the_script_with_no_build_file_checks_nothing(tmp_path, capsys):
    mod = _load_script()
    root = _project(tmp_path, {"README.md": "x"}, name="s4")
    assert mod.main([str(root)]) == mod.NOT_CHECKED
    assert "no Maven" in capsys.readouterr().out


def test_the_script_main_runs_the_plan(tmp_path, monkeypatch):
    mod = _load_script()
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="s5")
    seen = []

    def fake_resolve(program, cwd):
        return program  # the machine is assumed to have what the plan names

    def fake_run(argv, cwd, timeout):
        seen.append(list(argv))
        return 0, "all good"

    monkeypatch.setattr(mod, "_resolve", fake_resolve)
    monkeypatch.setattr(mod, "_run", fake_run)
    assert mod.main([str(root)]) == 0
    assert seen == [["mvn", "test-compile"]]


def test_the_script_says_what_to_do_when_the_tool_is_missing(tmp_path, monkeypatch, capsys):
    mod = _load_script()
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="s6")
    monkeypatch.setattr(mod, "_resolve", lambda program, cwd: None)
    assert mod.main([str(root)]) == mod.NOT_CHECKED
    out = capsys.readouterr().out
    assert "mvn is not installed" in out
    assert "install it" in out  # what to do now


# ---- break inputs of my own: the program is resolved before it runs ----


def test_the_wrapper_is_resolved_from_the_project(tmp_path):
    mod = _load_script()
    root = _project(tmp_path, {"pom.xml": "<project/>", "mvnw": ""}, name="s7")
    assert mod._resolve("./mvnw", root) == str(root / "mvnw")


def test_a_gone_wrapper_is_not_resolved(tmp_path):
    mod = _load_script()
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="s8")
    assert mod._resolve("./mvnw", root) is None


def test_an_unknown_program_is_not_resolved(tmp_path):
    mod = _load_script()
    root = _project(tmp_path, {"pom.xml": "<project/>"}, name="s9")
    assert mod._resolve("definitely-not-a-program-xyz", root) is None

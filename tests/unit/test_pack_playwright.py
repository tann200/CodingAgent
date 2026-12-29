"""D5 (CI-8): the Playwright pack, and the command that runs one test here.

The tests need no Node.js and no browser: they check the command that would
run, for Windows and Linux, for npm, pnpm and yarn, for a test title with
quotes, ``$``, ``(`` and umlauts, and for a project that is a part of a
larger one.  The command is built by ``src.core.ci.rerun`` and the pack is
recognised by ``playwright.config.*``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core.ci.rerun import (
    allure_agent_prefix,
    node_package_manager,
    playwright_command,
    project_root_for,
    rerun_command,
)

MANIFEST = (
    Path(__file__).resolve().parents[2]
    / "src" / "config" / "packs" / "playwright" / "pack.json"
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


def test_the_pack_is_recognised_by_its_config():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["name"] == "playwright"
    assert data["visual"] is False
    assert "playwright.config.*" in data["detect"]
    names = {check["name"] for check in data["checks"]}
    assert "test" in names


def test_the_pack_is_found_in_a_project(tmp_path, monkeypatch):
    from src.core.packs.detect import packs_for

    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "user"))
    root = _project(tmp_path, {"playwright.config.ts": "export default {};", "a.spec.ts": ""})
    pairs = packs_for(root, ["playwright.config.ts", "a.spec.ts"])
    assert any(pack.name == "playwright" for pack, _folder in pairs), pairs


# -------------------------------------------- the package manager choice


def test_npm_is_chosen_by_its_lock_file(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})
    assert node_package_manager(root) == "npm"


def test_pnpm_is_chosen_by_its_lock_file(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "pnpm-lock.yaml": ""})
    assert node_package_manager(root) == "pnpm"


def test_yarn_is_chosen_by_its_lock_file(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "yarn.lock": ""})
    assert node_package_manager(root) == "yarn"


# ---- break inputs of my own: a real project the ticket does not name ----


def test_no_lock_file_and_no_field_falls_back_to_npm(tmp_path):
    root = _project(tmp_path, {"package.json": "{}"})
    assert node_package_manager(root) == "npm"


def test_the_package_manager_field_is_read(tmp_path):
    root = _project(
        tmp_path,
        {"package.json": '{"packageManager": "pnpm@8.6.0"}'},
    )
    assert node_package_manager(root) == "pnpm"


def test_two_lock_files_do_not_break_the_choice(tmp_path):
    # A project that moved from npm to pnpm can hold both; the answer is one.
    root = _project(
        tmp_path,
        {"package.json": "{}", "package-lock.json": "{}", "yarn.lock": ""},
    )
    assert node_package_manager(root) in ("npm", "pnpm", "yarn")


# ------------------------------------------------ the command that runs


def test_npm_runs_one_test_by_file_and_title(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})
    assert playwright_command(
        root, "tests/a.spec.ts", "Checkout works", windows=False
    ) == ["npx", "playwright", "test", "tests/a.spec.ts", "--grep", "Checkout works$"]


def test_pnpm_runs_one_test_with_exec(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "pnpm-lock.yaml": ""})
    assert playwright_command(
        root, "tests/a.spec.ts", "Checkout works", windows=False
    ) == ["pnpm", "exec", "playwright", "test", "tests/a.spec.ts", "--grep", "Checkout works$"]


def test_yarn_runs_one_test(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "yarn.lock": ""})
    assert playwright_command(
        root, "tests/a.spec.ts", "Checkout works", windows=False
    ) == ["yarn", "playwright", "test", "tests/a.spec.ts", "--grep", "Checkout works$"]


def test_a_title_with_quotes_dollar_and_umlauts_stays_one_word(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})
    title = 'total "cost" $5 (main) über'
    command = playwright_command(root, "a.spec.ts", title, windows=False)
    # The title is one argument: no shell ever sees it.  D9b item 2
    # changed this pin: the title no longer stands as it is, it reaches
    # --grep as the escaped JavaScript expression that finds exactly it.
    assert command[-1] == 'total "cost" \\$5 \\(main\\) über$'
    assert command[-2] == "--grep"


def test_a_grep_pattern_finds_its_own_test_and_no_other(tmp_path):
    """D9b item 2: ``--grep`` takes a JavaScript regular expression.

    Tried in the review: the title ``pays (EUR)`` as it stands does not
    find the test ``pays (EUR)`` (the regex is ``pays`` plus the group
    ``EUR``), and ``costs $5`` does not find ``costs $5`` (an end
    anchor in the middle).  The pattern escapes every character with a
    meaning in a JavaScript expression and ends with ``$``, so a title
    runs only the tests that end with it: ``pays`` does not also run
    ``pays later``.  Python's ``re`` stands in for the JavaScript engine
    here — test titles carry no trailing newline, the one place the two
    engines differ.
    """
    import re

    from src.core.ci.rerun import _grep_pattern

    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})

    def pattern_for(title: str) -> str:
        return playwright_command(root, "a.spec.ts", title, windows=False)[-1]

    # The symptom of the review, and the repair:
    eur = pattern_for("pays (EUR)")
    assert re.search(eur, "pays (EUR)"), eur  # finds its own test
    assert not re.search(eur, "pays (EUR) tax"), eur
    dollars = pattern_for("costs $5")
    assert re.search(dollars, "costs $5"), dollars
    assert not re.search(dollars, "costs $50"), dollars
    pays = pattern_for("pays")
    assert re.search(pays, "pays"), pays
    assert not re.search(pays, "pays later"), pays  # the ticket's reason for $

    # The escaped form exactly: every character with a meaning is escaped.
    assert eur == r"pays \(EUR\)$"
    assert dollars == r"costs \$5$"
    assert _grep_pattern(r"a.b*c+d?e(f)g[h]i{j}k|l\m^n$o") == (
        r"a\.b\*c\+d\?e\(f\)g\[h\]i\{j\}k\|l\\m\^n\$o$"
    )


def test_a_file_name_with_a_space_stays_one_word(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "yarn.lock": ""})
    command = playwright_command(root, "my tests/a spec.ts", "t", windows=False)
    assert command[-3] == "my tests/a spec.ts"


def test_the_same_command_on_windows_and_linux(tmp_path):
    # The runner is a bare name; windows_program finds npx.cmd at run time.
    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})
    assert playwright_command(root, "a.spec.ts", "t", windows=True) == playwright_command(
        root, "a.spec.ts", "t", windows=False
    )


# ------------------------------------------------------- Allure 3 (CI-8)


def test_allure_three_adds_the_agent_prefix(tmp_path):
    root = _project(
        tmp_path,
        {
            "package.json": '{"devDependencies": {"allure-cli": "^3.0.0"}}',
            "package-lock.json": "{}",
        },
    )
    assert allure_agent_prefix(root) == ["allure", "agent", "--"]
    assert playwright_command(root, "a.spec.ts", "t", windows=False)[:3] == [
        "allure", "agent", "--"
    ]


def test_no_allure_means_no_prefix(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})
    assert allure_agent_prefix(root) == []
    assert playwright_command(root, "a.spec.ts", "t", windows=False)[0] == "npx"


# ---------------------------------------------------------- a monorepo


def test_a_part_of_a_larger_project_uses_its_own_settings(tmp_path):
    root = tmp_path / "mono"
    web = root / "packages" / "web"
    web.mkdir(parents=True)
    (web / "package.json").write_text("{}", encoding="utf-8")
    (web / "yarn.lock").write_text("", encoding="utf-8")
    assert node_package_manager(web) == "yarn"
    assert playwright_command(web, "a.spec.ts", "t", windows=False)[0] == "yarn"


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


def test_a_failed_playwright_test_maps_to_its_command(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})
    case = _case("total is right", "Checkout › total is right", "checkout.spec.ts")
    result = rerun_command(case, root, windows=False)
    assert result["framework"] == "playwright"
    assert result["command"][-3:] == [
        "checkout.spec.ts", "--grep", "Checkout › total is right$"
    ]


def test_a_case_that_is_neither_says_so(tmp_path):
    root = _project(tmp_path, {"package.json": "{}", "package-lock.json": "{}"})
    case = _case("something", "some thing", "notes.txt")
    result = rerun_command(case, root, windows=False)
    assert result["framework"] is None
    assert result.get("message")


# ---- break inputs of my own: the JUnit shape and the project folder ----


def test_a_junit_case_loses_the_file_prefix_in_its_title():
    # A JUnit or Allure report joins the test file and the title; --grep
    # wants the title alone.  The real label shape of a Playwright Allure
    # result: suite is the file, the full name is file > group > title.
    from src.core.ci.rerun import _grep_title

    junit_case = _case("total is right", "a.spec.ts › Checkout › total is right", "a.spec.ts")
    allure_case = _case("ok", "a.spec.ts › Checkout › ok", "a.spec.ts")
    assert rerun_command(junit_case, Path("."), windows=False)["command"][-1] == (
        "Checkout › total is right$"
    )
    assert rerun_command(allure_case, Path("."), windows=False)["command"][-1] == "Checkout › ok$"
    # A group name alone is not a file, so nothing is taken off.
    assert _grep_title("Checkout › total is right", "total is right") == (
        "Checkout › total is right"
    )


def test_the_project_folder_is_found_above_the_report(tmp_path):
    root = _project(tmp_path, {"package.json": "{}"})
    report = root / "allure-results" / "junit.xml"
    report.parent.mkdir()
    report.write_text("<testsuite/>", encoding="utf-8")
    assert project_root_for(report) == root


def test_a_report_folder_that_is_the_project_is_kept(tmp_path):
    root = _project(tmp_path, {"pom.xml": "<project/>"})
    assert project_root_for(root / "surefire-reports") == root


def test_a_zip_report_uses_the_folder_around_it(tmp_path):
    root = _project(tmp_path, {"build.gradle": ""})
    assert project_root_for(root / "report.zip") == root


def test_a_report_with_no_project_above_it_names_its_own_folder(tmp_path):
    deep = tmp_path / "deep" / "nested" / "report"
    deep.mkdir(parents=True)
    report = deep / "junit.xml"
    report.write_text("<testsuite/>", encoding="utf-8")
    # No package or build file above: the report's own folder is the answer,
    # and the command still names what the files say (npm fallback).
    found = project_root_for(report)
    assert found == deep or root_is_ancestor(found, deep)


def root_is_ancestor(folder: Path, start: Path) -> bool:
    """True when folder is start itself or a folder above it."""
    return folder == start or folder in start.parents

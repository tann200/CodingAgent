"""Freshness checks for active docs and CI, not historical audit evidence."""

import ast
from pathlib import Path
import re
from urllib.parse import unquote

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LINK_CHECKED = (
    "README.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "docs/GUIDE.md",
    "ARCHITECTURE.md",
    "docs/README.md",
    "docs/TASKLIST.md",
    "docs/audit/2026-12-13-remediation-review.md",
    "tests/exercises/README.md",
    "docs/audit/2026-12-12-full-stack-and-tui-audit.md",
    "docs/measurements/2026-12-12-google-cli-tui-exercises.md",
)


@pytest.mark.parametrize("name", LINK_CHECKED)
def test_active_document_links_resolve(name: str):
    source = ROOT / name
    for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", source.read_text(encoding="utf-8")):
        if "://" in target or target.startswith(("#", "mailto:")):
            continue
        path = unquote(target.split("#", 1)[0])
        assert (source.parent / path).exists(), f"{name}: broken link {target}"


def test_tasklist_is_the_single_backlog():
    docs = ROOT / "docs"
    tasklist = docs / "TASKLIST.md"
    assert list(docs.rglob("*TASKLIST*.md")) == [tasklist]
    for source in (ROOT / "README.md", ROOT / "ARCHITECTURE.md", docs / "README.md"):
        assert re.search(r"\]\((?:docs/)?TASKLIST\.md\)", source.read_text(encoding="utf-8"))
    text = tasklist.read_text(encoding="utf-8")
    rows = re.findall(r"^\| (DP-\d+) / P\d+ /", text, re.MULTILINE)
    assert rows
    assert len(rows) == len(set(rows))
    assert set(re.findall(r"\bDP-\d+", text)) == set(rows)
    for path in docs.rglob("*.md"):
        if path != tasklist:
            assert not re.search(r"^\| DP-\d+ / P\d+ /", path.read_text(encoding="utf-8"), re.MULTILINE), path


def test_ci_pytest_file_arguments_exist():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            run = step.get("run", "")
            if "pytest" not in run:
                continue
            for name in re.findall(r"\btests/[\w./-]+\.py", run):
                assert (ROOT / name).is_file(), f"CI references missing test: {name}"


@pytest.mark.parametrize("job_name", ["unit-tests", "integration-mock", "e2e-mock", "acceptance"])
def test_offline_ci_jobs_exclude_live_markers(job_name: str):
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"][job_name]["steps"]
    pytest_steps = [step["run"] for step in steps if "pytest " in step.get("run", "")]
    assert pytest_steps
    for run in pytest_steps:
        for marker in ("real_llm", "strata", "basalt"):
            assert f"not {marker}" in run


@pytest.mark.parametrize(
    "name",
    ["tests/e2e/test_stack_exercises_live.py", "tests/e2e/test_tui_google_live.py"],
)
def test_paid_exercise_entrypoints_remain_live_marked_and_opted_in(name: str):
    source = (ROOT / name).read_text(encoding="utf-8")
    tree = ast.parse(source)
    global_live = any(
        isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in node.targets)
        and "pytest.mark.real_llm" in ast.unparse(node.value)
        for node in tree.body
    )
    tests = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name.startswith("test_")]
    assert tests
    for test in tests:
        assert global_live or any("pytest.mark.real_llm" in ast.unparse(dec) for dec in test.decorator_list)
    assert "pytest.skip" in source and '!= "1"' in source

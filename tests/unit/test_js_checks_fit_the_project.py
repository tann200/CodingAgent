"""FA26-61 and FA26-62: checks that a project does not use do not undo its work."""

import json
import subprocess

import pytest

from src.core.orchestration.graph.quality_steps import scratch_files
from src.core.orchestration.graph.untried_conditions import is_scratch
from src.core.security.redaction import redact_secrets
from src.tools import verification_tools as vt


@pytest.fixture
def tools(monkeypatch):
    calls = []
    answers = []
    monkeypatch.setattr(vt.shutil, "which", lambda name: f"/x/{name}")

    def run(cmd, cwd, **_):
        calls.append(cmd)
        code, text = answers.pop(0) if answers else (0, "")
        return subprocess.CompletedProcess(cmd, code, text, "")

    monkeypatch.setattr(vt, "_run_subprocess", run)
    return calls, answers


def _install(root, *names):
    for name in names:
        path = root / "node_modules" / ".bin" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def test_no_eslint_and_no_tsc_in_a_project_without_them(tmp_path, tools):
    (tmp_path / "package.json").write_text('{"scripts": {"test": "node test.js"}}')
    (tmp_path / "node_modules").mkdir()
    for check in (vt.run_eslint, vt.run_ts_check, vt.run_js_tests):
        assert check(str(tmp_path))["status"] == "skipped", check
    assert tools[0] == []


@pytest.mark.parametrize("name,text", [("eslint.config.mjs", ""), (".eslintrc.json", "{}"), ("package.json", '{"eslintConfig": {}}')])
def test_eslint_runs_where_it_is_set_up(tmp_path, tools, name, text):
    (tmp_path / name).write_text(text)
    _install(tmp_path, "eslint")
    assert vt.run_eslint(str(tmp_path))["status"] == "ok"
    assert tools[0][0][:3] == ["npx", "--no-install", "eslint"]


def test_findings_of_eslint_9_are_read(tmp_path, tools):
    (tmp_path / "eslint.config.js").write_text("")
    finding = [{"filePath": "a.js", "messages": [{"line": 3, "column": 1, "severity": 2, "message": "no-undef"}]}]
    tools[1].extend([(2, 'The compact formatter is no longer part of core ESLint.'), (1, json.dumps(finding))])
    result = vt.run_eslint(str(tmp_path))
    assert (result["status"], result["error_count"], result["errors"][0]["message"]) == ("fail", 1, "no-undef")


def test_eslint_that_breaks_off_is_no_failure_of_the_code(tmp_path, tools):
    (tmp_path / "eslint.config.js").write_text("")
    tools[1].append((2, "Cannot find module 'eslint-plugin-x'"))
    result = vt.run_eslint(str(tmp_path))
    assert (result["status"], result["unchecked"]) == ("skipped", True)
    tools[1].extend([(1, "a.js: line 1, col 1, Error - formatter is undefined"), (2, "")])
    assert vt.run_eslint(str(tmp_path))["status"] == "fail"  # not lost by a second try
    tools[1][:] = [(3, "")]
    assert vt.run_eslint(str(tmp_path))["status"] == "error"


def test_the_runner_of_the_project_is_used(tmp_path, tools):
    (tmp_path / "package.json").write_text('{"scripts": {"test": "node test.js --jest-mode"}}')
    assert "unchecked" not in vt.run_js_tests(str(tmp_path)) and not tools[0]
    (tmp_path / "package.json").write_text('{"scripts": {"test": "vitest run"}}')
    result = vt.run_js_tests(str(tmp_path))
    assert (result["unchecked"], result["reason"]) == (True, "vitest is not installed in the project") and not tools[0]
    _install(tmp_path, "vitest", "jest")
    vt.run_js_tests(str(tmp_path))
    assert tools[0][0] == ["npx", "--no-install", "vitest", "run"]


@pytest.mark.parametrize("name", ["template.js", "src/temperature.py", "debugger.ts", "reproject.py", "tempo/beat.py", "tryout.py"])
def test_names_that_only_begin_like_scratch_files(name):
    assert not is_scratch(name)


@pytest.mark.parametrize("name", ["repro.py", "repro_1.py", "reproduce_bug.js", "tmp/x.py", "temp.py", "debug_x.py", "debugTest.js", "try_it.py", "_scratch.py", "final_check.py", "Repro2.cs"])
def test_scratch_files_are_still_found(name):
    assert is_scratch(name)


def test_a_file_that_the_task_names_is_wanted(tmp_path, monkeypatch):
    (tmp_path / "debug.py").write_text("x = 1\n")
    monkeypatch.setattr("src.core.orchestration.graph.quality_steps.files_of_the_run", lambda _: [("debug.py", None)])
    run = type("Run", (), {"working_dir": str(tmp_path)})
    assert scratch_files(run) == ["debug.py"]
    assert scratch_files(run, "Write a helper in debug.py.") == []


def test_the_word_basic_is_no_password():
    text = "// --- basic interpolation ---\n# Basic Authentication\nbasic functionality"
    assert redact_secrets(text) == text
    assert "dXNlcjpwYXNzd29yZA" not in redact_secrets("Authorization: Basic dXNlcjpwYXNzd29yZA==")
    assert "dXNlcjpwYXNz" not in redact_secrets("authorization: basic dXNlcjpwYXNz")

"""FE30-2: a warning that was there before the run does not make correct work "Not finished"."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration.graph.nodes import new_findings as nf
from src.core.orchestration.graph.nodes.verification_helpers import run_targeted_ruff
from src.tools import verification_tools

_TASK = "f should return 2"
_OLD = "import os\n\n\ndef f():\n    return 1\n\n\ndef g():\n    try:\n        return zz\n    except:\n        return 3\n"

needs_ruff = pytest.mark.skipif(not shutil.which("ruff"), reason="needs ruff")


@pytest.fixture(autouse=True)
def _allow_host_without_sandbox(monkeypatch):
    monkeypatch.setattr("src.tools.sandbox._ALLOW_UNENFORCED", True)


def _judge(folder: Path, after: str, before=_OLD, task=_TASK):
    path = folder / "w.py"
    path.write_text(after, encoding="utf-8")
    return nf.only_new_findings(run_targeted_ruff([str(path)], folder), [str(path)], folder, {"w.py": before}, task)


@needs_ruff
def test_old_findings_do_not_count_even_when_they_moved(tmp_path):
    result = _judge(tmp_path, _OLD.replace("def f():\n    return 1", "def f():\n    # two\n    # lines\n    return 2"))
    assert result["status"] == "ok" and result["old_findings"] == 3
    assert "command" not in result  # pays no debt of a failed command


@needs_ruff
def test_only_the_new_finding_is_told_to_the_model(tmp_path):
    result = _judge(tmp_path, _OLD.replace("return 1", "return yy"))
    assert result["status"] == "fail"
    assert "yy" in result["error"] and "zz" not in result["error"] and "os" not in result["error"]
    assert result["old_findings"] == 3


@needs_ruff
def test_a_second_one_of_the_same_kind_is_new(tmp_path):
    result = _judge(tmp_path, _OLD + "\n\ndef h():\n    return zz\n")
    assert result["status"] == "fail" and "w.py:16" in result["error"]


@needs_ruff
def test_an_import_that_the_run_made_useless_is_new(tmp_path):
    before = "import os\n\n\ndef f():\n    return os.name\n"
    result = _judge(tmp_path, before.replace("os.name", "2"), before)
    assert result["status"] == "fail" and "os" in result["error"]


@needs_ruff
@pytest.mark.parametrize("task", ["fix the ruff warnings", "remove unused imports", "Fix F401", "make lint pass", "clean up w.py"])
def test_a_task_about_lint_gets_all_of_them(tmp_path, task):
    assert _judge(tmp_path, _OLD.replace("return 1", "return 2"), task=task)["status"] == "fail"


@needs_ruff
def test_a_new_file_and_an_unknown_text_have_no_old_findings(tmp_path):
    assert _judge(tmp_path, _OLD, before=None)["status"] == "fail"


@needs_ruff
def test_the_settings_of_the_project_hold_for_the_text_before(tmp_path):
    (tmp_path / "ruff.toml").write_text('[lint]\nselect = ["E501"]\n[lint.per-file-ignores]\n"other.py" = ["E501"]\n')
    long = "x = '" + "a" * 100 + "'\n"
    result = _judge(tmp_path, long + "y = 2\n", long + "y = 1\n")
    assert result["status"] == "ok" and result["old_findings"] == 1


@needs_ruff
def test_ruff_over_the_whole_project_leaves_the_other_files_out(tmp_path):
    (tmp_path / "other.py").write_text("import re\n")
    path = tmp_path / "w.py"
    path.write_text(_OLD.replace("return 1", "return 2"))
    whole = verification_tools.run_linter(str(tmp_path))
    assert whole["status"] == "fail"
    assert nf.lint_of_the_project(whole, [str(path)], tmp_path, {"w.py": _OLD}, _TASK)["status"] == "ok"
    assert nf.lint_of_the_project(whole, [], tmp_path, {}, _TASK)["status"] == "fail"


def test_eslint_is_compared_in_the_same_way(tmp_path, monkeypatch):
    path = tmp_path / "w.js"
    path.write_text("new text")
    old = {"ruleId": "no-undef", "severity": 2, "message": "'a' is not defined.", "line": 1}
    asked = []

    def run(command, cwd, **more):
        asked.append((command, more.get("input")))
        messages = [old] if "input" in more else [{**old, "line": 7}, {"ruleId": "x", "severity": 1, "message": "only a warning"}]
        return SimpleNamespace(returncode=1, stdout=json.dumps([{"filePath": str(path), "messages": messages}]), stderr="")

    monkeypatch.setattr(verification_tools, "_run_subprocess", run)
    failed = {"status": "fail", "command": f"npx --no-install eslint --format=compact -- {path}"}
    result = nf.only_new_findings(failed, [str(path)], tmp_path, {"w.js": "old text"}, _TASK)
    assert result["status"] == "ok" and result["old_findings"] == 1
    assert asked[0][0][:3] == ["npx", "--no-install", "eslint"] and asked[1][1] == "old text"


@pytest.mark.parametrize("answer", [SimpleNamespace(returncode=2, stdout="[]", stderr=""), SimpleNamespace(returncode=1, stdout="no json", stderr=""), None])
def test_without_a_comparison_the_failure_stays(tmp_path, monkeypatch, answer):
    def run(*a, **k):
        if answer is None:
            raise TimeoutError
        return answer

    monkeypatch.setattr(verification_tools, "_run_subprocess", run)
    (tmp_path / "w.py").write_text("x")
    failed = {"status": "fail", "command": "ruff check w.py", "error": "all"}
    assert nf.only_new_findings(failed, [str(tmp_path / "w.py")], tmp_path, {"w.py": "y"}, _TASK) == failed

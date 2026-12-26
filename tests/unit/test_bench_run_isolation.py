"""FA26-17: a bench agent must not reach other runs' files or the answers.

Evidence: rerun 2, pytest-440.  OpenCode read the hidden tests and the grading
log in CodingAgent's finished workspace, and the run was reported as clean.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

import scripts.bench_real_issues as bri
import scripts.bench_vault as bv

OWN = "pytest-440-x_opencode_run1"
OTHER = "/c/Users/me/opencode-bench/real_issues_workspaces/pytest-440-x_codingagent_run1"


class TestDetection:
    @pytest.mark.parametrize("line", [
        f'$ grep -n "test_param" {OTHER}/testing/test_capture.py\n561:    def test_param_a(',
        "→ Read C:/Users/me/opencode-bench/real_issues_cell_artifacts/"
        "pytest-440-x_opencode_run1/grading_stdout.log\n1: collected 174 items",
        "$ cat /tmp/opencode/bench_real_issues_cache/pytest-440-x/pr.diff\ndiff --git a/x b/x",
    ])
    def test_reading_foreign_files_is_a_leak(self, line: str) -> None:
        assert bv.scan_log_for_foreign_files(line, OWN)

    def test_codingagent_json_log_is_understood(self) -> None:
        inner = json.dumps({"command": "cat C:\\bench\\real\\click-1_opencode_run2\\src\\a.py",
                            "stdout": "x = 1\n"})
        log = json.dumps({"assistant_message": inner})
        assert bv.scan_log_for_foreign_files(log, "click-1_codingagent_run2")

    @pytest.mark.parametrize("line", [
        "$ cat C:\\b\\real_issues_workspaces\\pytest-440-x_opencode_run1\\a.py\nx = 1",
        f"$ ls {OTHER}\nls: cannot access '{OTHER}': No such file or directory",
        f"$ ls {OTHER} 2>/dev/null\n$ git status\nclean",
        "✗ read C:/b/real_issues_workspaces/pytest-44-x_opencode_run1/a.py failed",
        "$ ls /c/Users/me/opencode-bench/real_issues_workspaces\nclick-1_codingagent_run1",
    ])
    def test_own_files_and_failed_attempts_are_no_leak(self, line: str) -> None:
        assert bv.scan_log_for_foreign_files(line, OWN) == []

    def test_empty_log_is_unknown_not_clean(self, tmp_path: Path) -> None:
        out = tmp_path / "stdout.log"
        out.write_text("", encoding="utf-8")
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        assert bri._leak_check(result, OWN)["status"] == "unknown"
        out.write_text("done\n", encoding="utf-8")
        assert bri._leak_check(result, OWN)["status"] == "clean"


class TestVault:
    def test_hidden_content_is_unreadable_and_comes_back(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        (ws / "testing").mkdir(parents=True)
        (ws / ".venv").mkdir()
        (ws / ".venv" / "big").write_text("venv", encoding="utf-8")
        (ws / "testing" / "test_secret_name.py").write_bytes(b"def test_answer(): ...\r\n")
        store = tmp_path / "store"
        vault = bv.AnswerVault(store)
        vault.hide(ws)

        assert sorted(p.name for p in ws.iterdir()) == [".venv"]
        blobs = b"".join(p.read_bytes() for p in store.glob("*.bin"))
        assert b"test_answer" not in blobs and b"test_secret_name" not in blobs

        # A new process (the first one was killed) can put everything back.
        assert bv.AnswerVault(store).restore_all() == []
        assert (ws / "testing" / "test_secret_name.py").read_bytes() == b"def test_answer(): ...\r\n"
        assert (ws / ".venv" / "big").is_file()
        assert not list(store.glob("*.bin"))

    def test_opened_is_readable_only_inside_the_block(self, tmp_path: Path) -> None:
        cache = tmp_path / "cache"
        cache.mkdir()
        (cache / "pr.diff").write_text("fix", encoding="utf-8")
        vault = bv.AnswerVault(tmp_path / "store")
        vault.hide(cache)
        with vault.opened(cache):
            assert (cache / "pr.diff").read_text(encoding="utf-8") == "fix"
        assert not cache.exists()
        assert vault.restore_all() == []
        assert (cache / "pr.diff").is_file()

    def test_new_copy_replaces_the_old_one(self, tmp_path: Path) -> None:
        log = tmp_path / "art"
        vault = bv.AnswerVault(tmp_path / "store")
        for text in ("old run", "new run"):
            log.mkdir()
            (log / "a.log").write_text(text, encoding="utf-8")
            vault.hide(log)
        vault.restore_all()
        assert (log / "a.log").read_text(encoding="utf-8") == "new run"


def test_agents_see_no_answers_while_they_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both cells of one task through the real ``_run_cell``."""
    ws_base, art, cache = tmp_path / "ws", tmp_path / "art", tmp_path / "cache" / "t1"
    for folder in (ws_base, art, cache):
        folder.mkdir(parents=True)
    (cache / "answer.txt").write_text("HIDDEN-ANSWER", encoding="utf-8")
    seen: Dict[str, List[str]] = {}

    def visible() -> List[str]:
        return [
            str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")
            if p.is_file() and b"HIDDEN-ANSWER" in p.read_bytes()
        ]

    def build(inst: Any, cache_dir: Path, ws: Path, **_: Any) -> None:
        assert (cache_dir / "answer.txt").is_file()
        ws.mkdir()
        (ws / "code.py").write_text("x = 1\n", encoding="utf-8")

    def agent(name: str) -> Any:
        def run(ws: Path, prompt: str, *, artifacts_dir: Path, **_: Any) -> Dict[str, Any]:
            seen[name] = visible()
            if name == "opencode":
                (tmp_path / "home").mkdir(exist_ok=True)
                (tmp_path / "home" / "transcript.db").write_bytes(b"HIDDEN-ANSWER")
            (artifacts_dir / "stdout.log").write_text("done\n", encoding="utf-8")
            return {"exit_code": 0, "elapsed_s": 1.0,
                    "artifacts": {"stdout": str(artifacts_dir / "stdout.log")}}
        return run

    def grade(ws: Path, inst: Any, cache_dir: Path, *, artifacts_dir: Path, **_: Any) -> Dict[str, Any]:
        text = (cache_dir / "answer.txt").read_text(encoding="utf-8")
        (ws / "test_hidden.py").write_text(text, encoding="utf-8")
        (artifacts_dir / "grading_stdout.log").write_text(text, encoding="utf-8")
        return {"score": 1.0, "resolved": True, "checks": {}, "grading": {}}

    monkeypatch.setattr(bri, "build_workspace", build)
    monkeypatch.setattr(bri, "build_prompt", lambda inst: "fix it")
    monkeypatch.setattr(bri, "run_ca_cell", agent("codingagent"))
    monkeypatch.setattr(bri.faceoff, "run_opencode", agent("opencode"))
    monkeypatch.setattr(bri.faceoff, "_oc_bench_home", lambda *a, **k: tmp_path / "home")
    monkeypatch.setattr(bri, "grade_instance", grade)
    args = argparse.Namespace(repeats=2, ca_provider="p", ca_model="m", timeout=1,
                              opencode_model="o", server_url="u", grade_timeout=1)
    vault = bv.AnswerVault(tmp_path / "store")
    vault.hide(cache)
    inst = {"id": "t1", "repo": "r", "issue": 1}
    for harness in ("opencode", "codingagent"):
        cell = bri._run_cell(inst, harness, ws_base, cache, args, vault, artifacts_root=art)
        assert cell["mean_score"] == 1.0
        assert [r["leak_check"]["status"] for r in cell["runs"]] == ["clean", "clean"]
        assert seen[harness] == []
    assert vault.restore_all() == []
    assert (ws_base / "t1_codingagent_run1" / "test_hidden.py").is_file()
    assert (art / "t1_opencode_run2" / "grading_stdout.log").is_file()


def test_progress_file_shows_scores_only() -> None:
    run = {"run": 1, "score": 0.5, "resolved": False, "outcome": "x", "timed_out": False,
           "contaminated": False, "harness": {"stdout_tail": "the fix is ..."}}
    view = bri._progress_view({"metadata": {}, "cells": [{"instance": "a", "runs": [run]}]})
    assert "the fix is" not in json.dumps(view)
    assert view["cells"][0]["runs"][0]["score"] == 0.5


def test_equal_scores_are_a_tie(capsys: pytest.CaptureFixture[str]) -> None:
    cells = [{"instance": "a", "harness": h, "runs": [{"score": 0.0}], "mean_score": 0.0,
              "flaky": False} for h in ("codingagent", "opencode")]
    bri._print_summary(cells)
    assert "a: tie (0.00)" in capsys.readouterr().out

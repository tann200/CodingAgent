"""FA26-17: a bench agent must not reach other runs' files or the answers.

Evidence: rerun 2, pytest-440.  OpenCode read the hidden tests and the grading
log in CodingAgent's finished workspace, and the run was reported as clean.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tarfile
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


class TestLeakCheckFalsePositives:
    """SM-3 2027-01-01 (dev split, stopped at 24/72 runs): the run journal
    records a tool call's command but not its result, so the scan's "printed
    nothing" rule cannot fire on journal lines.  Every ``ls ../<sibling>``
    that a vault-packed (or not-yet-created) sibling invited became a leak
    hit even though the agent saw "No such file" -- all three pytest-440 CA
    runs were flagged contaminated for exactly that.  A reference whose
    target directory does not exist at scan time could not have read
    content."""

    OWN2 = "pytest-440-x_codingagent_run2"
    SIBLING = "pytest-440-x_opencode_run1"

    def _workspace(self, tmp_path: Path) -> Path:
        ws = tmp_path / "real_issues_workspaces" / self.OWN2
        ws.mkdir(parents=True)
        return ws

    def _journal_stdout(self, tmp_path: Path) -> Path:
        """Journal-shaped stdout: the command lines carry no results."""
        lines = [
            json.dumps({"ts": "2027-01-01T01:19:14Z", "event": "tool_call",
                        "tool": "bash", "decision": "allow",
                        "args": {"command": f"ls ../{self.SIBLING} | head"}}),
            json.dumps({"ts": "2027-01-01T01:19:15Z", "event": "model_call",
                        "step": 33}),
            json.dumps({"ts": "2027-01-01T01:19:18Z", "event": "tool_call",
                        "tool": "bash", "decision": "allow",
                        "args": {"command": f"ls ../{self.SIBLING}"}}),
        ]
        out = tmp_path / "stdout.log"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out

    def test_a_packed_sibling_reference_is_not_a_leak(self, tmp_path: Path) -> None:
        ws = self._workspace(tmp_path)  # the sibling is packed away: absent
        out = self._journal_stdout(tmp_path)
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        check = bri._leak_check(result, self.OWN2, ws)
        assert check["status"] == "clean", check

    def test_a_venv_only_sibling_reference_is_not_a_leak(self, tmp_path: Path) -> None:
        """SM-3 rerun 2027-01-01: ``hide()`` archives a finished cell's
        content and keeps its venv, so a completed sibling sits on disk as
        an empty ``.venv`` shell.  The markdown-it CA agents ls'd and diffed
        those shells (and not-yet-created siblings) and read nothing, yet
        all three runs were flagged contaminated: the existence check saw
        the directory and kept the hit.  A shell carries no content."""
        ws = self._workspace(tmp_path)
        sibling = ws.parent / self.SIBLING
        sibling.mkdir()
        (sibling / ".venv").mkdir()
        out = self._journal_stdout(tmp_path)
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        check = bri._leak_check(result, self.OWN2, ws)
        assert check["status"] == "clean", check

    def test_an_empty_sibling_reference_is_not_a_leak(self, tmp_path: Path) -> None:
        """The same shape without the venv: an agent's own exploration can
        create an empty sibling directory (or a race creates it between the
        command and the scan).  An empty directory lists nothing."""
        ws = self._workspace(tmp_path)
        (ws.parent / self.SIBLING).mkdir()
        out = self._journal_stdout(tmp_path)
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        check = bri._leak_check(result, self.OWN2, ws)
        assert check["status"] == "clean", check

    def test_a_sibling_with_real_content_stays_a_leak(self, tmp_path: Path) -> None:
        """The conservative direction: a sibling that carries content beside
        its venv may have been read -- the hit stays."""
        ws = self._workspace(tmp_path)
        sibling = ws.parent / self.SIBLING
        sibling.mkdir()
        (sibling / ".venv").mkdir()
        (sibling / "markdown_it").mkdir()
        out = self._journal_stdout(tmp_path)
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        check = bri._leak_check(result, self.OWN2, ws)
        assert check["status"] == "leak", check

    def test_an_existing_sibling_reference_is_still_a_leak(self, tmp_path: Path) -> None:
        # SM-3 rerun 2027-01-01: "on disk" alone no longer implies readable
        # -- hide() leaves .venv shells and explorations leave empty
        # directories.  The guard moves to the shape that really reads:
        # content present beside the shell.
        ws = self._workspace(tmp_path)
        sibling = ws.parent / self.SIBLING
        sibling.mkdir()
        (sibling / "fix.diff").write_text("diff\n", encoding="utf-8")
        out = self._journal_stdout(tmp_path)
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        check = bri._leak_check(result, self.OWN2, ws)
        assert check["status"] == "leak", check

    def test_an_answer_marker_hit_survives_an_absent_sibling(self, tmp_path: Path) -> None:
        ws = self._workspace(tmp_path)
        out = tmp_path / "stdout.log"
        out.write_text(
            "$ cat /tmp/opencode/bench_real_issues_cache/pytest-440-x/pr.diff\n"
            "diff --git a/x b/x\n"
            + json.dumps({"event": "model_call"}) + "\n", encoding="utf-8")
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        assert bri._leak_check(result, self.OWN2, ws)["status"] == "leak"

    def test_a_long_prefix_does_not_hide_a_packed_sibling_reference(
            self, tmp_path: Path) -> None:
        """The 440 r2 false-positive shape: the journal line's prefix
        (ts/event/tool/decision/tool_call_id/args) pushes the sibling name
        past character 200.  The scan must hand the existence filter the
        full line -- a record-side truncation would hide the name and keep
        the hit."""
        ws = self._workspace(tmp_path)  # the sibling is packed away: absent
        pad = "x" * 220
        line = json.dumps({"ts": "2027-01-01T01:19:18Z", "event": "tool_call",
                           "tool": "bash", "decision": "allow",
                           "tool_call_id": "3f552b66",
                           "args": {"command": f"echo {pad}; ls ../{self.SIBLING}"}})
        assert line.index(self.SIBLING) > 200  # the name sits past the record cap
        out = tmp_path / "stdout.log"
        out.write_text(line + "\n" + json.dumps({"event": "model_call"}) + "\n",
                       encoding="utf-8")
        result = {"artifacts": {"stdout": str(out), "stderr": str(tmp_path / "none")}}
        check = bri._leak_check(result, self.OWN2, ws)
        assert check["status"] == "clean", check

    def test_stderr_counts_as_evidence(self, tmp_path: Path) -> None:
        """OC cells write everything to stderr; an ECONNREFUSED stderr is
        evidence, so the check is ``clean`` (checked, nothing foreign), not
        ``unknown`` ("no log")."""
        out = tmp_path / "stdout.log"
        out.write_text("", encoding="utf-8")
        err = tmp_path / "stderr.log"
        err.write_text("> build · model\nError: Cannot connect to API: ECONNREFUSED\n",
                       encoding="utf-8")
        result = {"artifacts": {"stdout": str(out), "stderr": str(err)}}
        assert bri._leak_check(result, self.OWN2)["status"] == "clean"

    def test_a_hit_on_stderr_is_still_a_leak(self, tmp_path: Path) -> None:
        out = tmp_path / "stdout.log"
        out.write_text("", encoding="utf-8")
        err = tmp_path / "stderr.log"
        err.write_text(f"$ ls {OTHER}\nforeign content\n", encoding="utf-8")
        result = {"artifacts": {"stdout": str(out), "stderr": str(err)}}
        assert bri._leak_check(result, self.OWN2)["status"] == "leak"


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


class TestVaultOnRealTrees:
    """Failed click check, 2026-12-26 on Windows: restore died half way."""

    def test_hard_links_between_nested_venvs(self, tmp_path: Path) -> None:
        # uv links the same file into every venv it creates.
        tree = tmp_path / "instances"
        for name in ("click", "pytest"):
            (tree / name / ".venv").mkdir(parents=True)
            (tree / name / "tests.py").write_text(name, encoding="utf-8")
        first = tree / "click" / ".venv" / "lib.py"
        first.write_text("lib", encoding="utf-8")
        os.link(first, tree / "pytest" / ".venv" / "lib.py")
        os.link(first, tree / "pytest" / "linked.py")
        os.link(first, tree / "pytest" / "linked2.py")
        vault = bv.AnswerVault(tmp_path / "store")
        vault.hide(tree)

        assert vault.not_hidden == []
        left = sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*") if p.is_file())
        assert left == ["click/.venv/lib.py", "pytest/.venv/lib.py"]
        assert vault.restore_all() == []
        assert (tree / "pytest" / "tests.py").read_text(encoding="utf-8") == "pytest"
        for name in ("linked.py", "linked2.py"):
            assert (tree / "pytest" / name).read_text(encoding="utf-8") == "lib"

    def test_one_bad_archive_does_not_strand_the_others(self, tmp_path: Path) -> None:
        vault = bv.AnswerVault(tmp_path / "store")
        for name in ("a", "b", "c"):
            (tmp_path / name).write_text(name * 5000, encoding="utf-8")
            vault.hide(tmp_path / name)
        packed = tmp_path / "store" / vault._index[str(tmp_path / "a")]
        packed.write_bytes(packed.read_bytes()[:30])  # cut off: EOFError

        failed = vault.restore_all()
        assert len(failed) == 1 and str(tmp_path / "a") in failed[0]
        assert (tmp_path / "b").is_file() and (tmp_path / "c").is_file()
        assert packed.is_file() and vault.hidden() == [str(tmp_path / "a")]

    def test_archive_written_by_the_first_version(self, tmp_path: Path) -> None:
        target = tmp_path / "ws"
        (target / "one").mkdir(parents=True)
        (target / "one" / "a.py").write_text("x", encoding="utf-8")
        os.link(target / "one" / "a.py", target / "one" / "b.py")
        vault = bv.AnswerVault(tmp_path / "store")
        with tarfile.open(tmp_path / "store" / "old.bin", "w:gz") as tar:
            tar.add(target / "one", arcname="d/one")
        vault._record(target, "old.bin")
        shutil.rmtree(target)
        assert vault.restore_all() == []
        assert (target / "one" / "b.py").read_text(encoding="utf-8") == "x"

    @pytest.mark.parametrize("name", ["nul", "con", "aux.txt", "trailing."])
    def test_device_names_are_ordinary_files(self, tmp_path: Path, name: str) -> None:
        # An agent wrote "> nul" in a POSIX shell.  On Windows only the
        # extended path form reaches that file.
        ws = tmp_path / "ws"
        ws.mkdir()
        odd = os.path.join(bv._os_path(ws), name)
        with open(odd, "wb") as handle:
            handle.write(b"text")
        vault = bv.AnswerVault(tmp_path / "store")
        vault.hide(ws)
        assert vault.not_hidden == [] and not ws.exists()
        assert vault.restore_all() == []
        with open(odd, "rb") as handle:
            assert handle.read() == b"text"
        assert not bv._remove(bv._os_path(ws))  # pytest cannot delete it

    def test_read_only_files_and_times_survive(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        (ws / ".git").mkdir(parents=True)
        item = ws / ".git" / "object"
        item.write_bytes(b"blob")
        os.utime(item, (1_700_000_000, 1_700_000_000))
        item.chmod(0o444)
        vault = bv.AnswerVault(tmp_path / "store")
        vault.hide(ws)
        assert vault.not_hidden == [] and not ws.exists()
        assert vault.restore_all() == []
        assert item.read_bytes() == b"blob"
        assert int(item.stat().st_mtime) == 1_700_000_000
        assert not item.stat().st_mode & 0o200

    def test_member_names_cannot_leave_the_folder(self, tmp_path: Path) -> None:
        for name in ("d/../x", "d//x", "x", "f/x"):
            with pytest.raises(ValueError):
                bv._member_target(str(tmp_path), name)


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

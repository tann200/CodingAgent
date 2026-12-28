"""FA26-65: findings of an outside review of the rules that keep or undo work.

Real rollback manager, verification node and finalize node; no model.
"""

import asyncio
import base64
import os
import subprocess
import threading
from types import SimpleNamespace

import pytest

from src.core.orchestration import unfinished as u
from src.core.orchestration.graph.build_output import without_build_output
from src.core.orchestration.graph.nodes.finalize_node import finalize_node
from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.orchestration.graph.validation_authority import get_or_create_debt_tracker
from src.core.orchestration.inference_loop_responses import _derive_run_status
from src.core.orchestration.orchestrator_helpers import commit_step_transaction_impl, rollback_step_transaction_impl
from src.core.orchestration.rollback_manager import RollbackManager
from src.core.security.static_scanner import scan_files_for_verification

SECRET = "ghp_" + "a1B2" * 9


@pytest.fixture(autouse=True)
def _default(monkeypatch, tmp_path):
    monkeypatch.delenv("CODINGAGENT_ON_FAILURE", raising=False)
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", tmp_path / "no-config.json")


class Run:
    def __init__(self, root, name="a.py", old=b"x = 1\n", new=b"x = 2\n", private=False, task="Update x."):
        root.mkdir(exist_ok=True)
        self.root, self.path, self.old = root, root / name, old
        if old is not None:
            self.path.write_bytes(old)
        manager = RollbackManager(str(root), private=private)
        self.orch = SimpleNamespace(
            working_dir=str(root), rollback_manager=manager, _step_snapshot_id=manager.capture_preimages([name], "step_1"),
            _current_task_id="run1", _session_modified_files={str(self.path)}, private=private,
        )
        self.orch.commit_step_transaction = lambda: commit_step_transaction_impl(self.orch)
        self.orch.rollback_step_transaction = lambda: rollback_step_transaction_impl(self.orch)
        self.path.write_bytes(new)
        self.state = {
            "working_dir": str(root), "task": task, "modified_files": [str(self.path)],
            "runtime": {"policy": {"verification_mode": "targeted", "recovery_limit": 2}}, "run": {"status": "failed", "outcome": "failed"},
        }

    def verify(self):
        self.state["run"].update(status="running", outcome="verify")
        self.state.update(asyncio.run(verification_node(self.state, {"orchestrator": self.orch})))
        return self.state["verification_result"]

    def finish(self):
        self.state.update(asyncio.run(finalize_node(self.state, {"orchestrator": self.orch})))
        return self.state["quality_report"]["settlement"]

    def status(self):
        return _derive_run_status(self.state)[0]

    @property
    def notes(self):
        return self.root / ".codingAgent" / "unfinished"

    def note_text(self):
        return "".join(path.read_text(encoding="utf-8") for path in self.notes.iterdir())


@pytest.mark.parametrize("task", ["Get all tests passing.", "Make the suite green.", "All passing tests, please."])
def test_a_request_for_passing_tests_accepts_no_old_failure(tmp_path, task):
    run = Run(tmp_path / "p", task=task)
    (run.root / "test_a.py").write_text("def test_broken():\n    assert 1 == 2\n")
    for _ in range(3):
        run.verify()
    assert run.finish() == "kept_unfinished" and run.status() == "failed"


def test_source_beside_a_cmake_cache_counts(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "CMakeCache.txt").touch()
    source, made = tmp_path / "src" / "module.py", tmp_path / "src" / "app.vcxproj"
    source.write_text("x = 1\n")
    made.write_text("<Project/>")
    assert without_build_output(str(tmp_path), [str(source), str(made)]) == [str(source)]


@pytest.mark.parametrize("gaps,status", [({"file_limit": 1}, "error"), ({"non_text": 1}, "incomplete"), ({"non_text": 1, "file_limit": 2}, "error")])
def test_files_that_were_never_looked_at_are_no_pass(gaps, status):
    results = {"security": {"status": "error", "checked_files": 500, "unverified": gaps}}
    u.set_aside_unchecked(results)
    assert results["security"]["status"] == status


def test_a_follow_up_that_checked_nothing_stays_open(tmp_path):
    run = Run(tmp_path / "p")
    assert run.finish() == "kept_unfinished"
    run.orch._current_task_id = "run2"
    task = u.task_of(run.root, "1")
    words = u.closing_words(run.orch, {"task": task, "verification_passed": True, "verification_result": {"status": "skipped_readonly"}}, True)
    assert "stays open" in words and u.task_of(run.root, "1")
    done, text = u.answer(run.root, "1 done")
    assert done is None and "is closed" in text and not u.task_of(run.root, "1")


@pytest.mark.parametrize("first,last,settled", [("x = 2\n", f"x = '{SECRET}'\n", "rolled_back"), (f"x = '{SECRET}'\n", "x = 3\n", "kept_unfinished")])
def test_the_files_as_they_are_now_are_scanned(tmp_path, first, last, settled):
    run = Run(tmp_path / "p", new=first.encode())
    (run.root / "test_a.py").write_text("def test_broken():\n    assert 1 == 2\n")
    run.verify()
    assert run.state["verification"]["settlement"] == "deferred"
    run.path.write_text(last)
    get_or_create_debt_tracker(run.orch).record_mutation()
    run.state["run"].update(status="failed", outcome="failed")
    assert run.finish() == settled


def test_an_old_finding_does_not_undo_a_run_that_stops_early(tmp_path):
    before = b"y = eval(value)\nx = 1\n"
    run = Run(tmp_path / "p", old=before, new=before.replace(b"x = 1", b"x = 2"))
    assert scan_files_for_verification(["a.py"], run.root)["status"] == "fail"
    assert run.finish() == "kept_unfinished"


def test_notes_hold_no_secrets(tmp_path):
    run = Run(tmp_path / "name", name=SECRET + ".txt", task=f"Use {SECRET}")
    assert run.finish() == "kept_unfinished" and SECRET not in run.note_text()
    raw = b"\0" + SECRET.encode()
    run = Run(tmp_path / "binary", name="old.dat", old=raw, new=b"updated")
    assert run.finish() == "kept_unfinished" and "Binary file old.dat changed" in run.note_text()
    assert base64.b64encode(raw).decode() not in run.note_text()
    run = Run(tmp_path / "words", new=b'db_password = "a quoted value with spaces"\nport = 5\n')
    assert run.finish() == "kept_unfinished"
    assert "quoted value" not in run.note_text() and "port = 5" in run.note_text()


def test_private_mode_writes_no_note(tmp_path, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    run = Run(tmp_path / "p", private=True)
    assert run.finish() == "kept_unfinished" and run.path.read_bytes() == b"x = 2\n"
    assert not run.notes.exists()
    assert "There is no note" in u.closing_words(run.orch, run.state, False)


def test_a_link_in_the_place_of_a_note_keeps_its_file(tmp_path):
    run = Run(tmp_path / "p")
    run.notes.mkdir(parents=True)
    other = run.root / "other.txt"
    other.write_text("mine")
    (run.notes / "1.patch").hardlink_to(other)
    assert run.finish() == "kept_unfinished" and other.read_text() == "mine"
    assert "+x = 2" in (run.notes / "1.patch").read_text()


def test_a_linked_folder_gets_no_note_and_the_work_stays(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    run = Run(tmp_path / "p")
    (run.root / ".codingAgent").mkdir(exist_ok=True)
    if os.name == "nt":  # a junction needs no special rights
        import _winapi

        _winapi.CreateJunction(str(outside), str(run.notes))
    else:
        run.notes.symlink_to(outside, target_is_directory=True)
    assert run.finish() == "kept_unfinished" and not list(outside.iterdir())


@pytest.mark.parametrize("entry", ['{"number":"meta"}', "{}", "[]", '{"number": 7}', "broken"])
def test_strange_notes_do_no_harm(tmp_path, entry):
    run = Run(tmp_path / "p")
    run.notes.mkdir(parents=True)
    for name in ("meta.json", "7.json"):
        (run.notes / name).write_text(entry)
    assert run.finish() == "kept_unfinished" and run.path.read_bytes() == b"x = 2\n"
    listed = [line.split()[0] for line in u.overview(run.root).splitlines() if line.strip()]
    assert u.task_of(run.root, "8") and "8" in listed and "7" not in listed


def test_a_cancel_while_the_note_is_made_undoes_the_work(tmp_path, monkeypatch):
    run = Run(tmp_path / "p")
    run.orch.cancel_event = threading.Event()
    run.state["run"]["recoveries"] = 2
    run.state["last_result"] = {"returncode": 1}
    changes = u._changes
    monkeypatch.setattr(u, "_changes", lambda *a: (changes(*a), run.orch.cancel_event.set())[0])
    run.verify()
    assert run.finish() == "rolled_back" and run.path.read_bytes() == run.old and not run.notes.exists()


def test_a_refused_commit_leaves_no_note(tmp_path):
    run = Run(tmp_path / "p")
    run.orch.commit_step_transaction = lambda: False
    assert run.finish() == "rolled_back" and run.path.read_bytes() == run.old and not run.notes.exists()


def test_new_line_endings_are_a_change(tmp_path):
    run = Run(tmp_path / "p", name="script.cmd", old=b"@echo off\necho ok\n", new=b"@echo off\r\necho ok\r\n")
    assert run.finish() == "kept_unfinished" and b"\r\n" in run.path.read_bytes()


def test_text_behind_the_first_bytes_of_a_sound_is_scanned(tmp_path):
    run = Run(tmp_path / "p", name="a.wav", old=None, new=b"RIFF\n" + SECRET.encode())
    assert run.verify()["security"]["status"] == "fail"


def test_git_of_the_project_is_never_started(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    fake = tmp_path / "git"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path}:.:" + __import__("os").environ["PATH"])
    from src.tools.windows_programs import trusted_program

    assert trusted_program("git") not in (str(fake), "git", "./git")


def test_a_missing_tool_is_named_and_costs_no_repair():
    results = {"go_vet": {"status": "error", "error": "missing_toolchain", "command": "go vet ./..."}}
    u.set_aside_unchecked(results)
    assert results["go_vet"]["status"] == "skipped" and results["go_vet"]["reason"] == "go is not installed"

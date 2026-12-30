"""What the review of S4 to S8 found (2026-12-30): the proof stays in the sandbox and in its copy, a private
run leaves nothing, the settings keep what the setup stored, and a change of the settings is never lost silently."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core import user_prefs as up
from src.core.quality import proof
from src.core.security.change_review import profiles, setup_questions, test_notes
from src.tools.file_lock import FileLock

ROOT = Path(__file__).resolve().parents[2]
links = pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")


@pytest.fixture
def prefs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(path))
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    return path


def _run_of(root: Path) -> Any:
    return SimpleNamespace(working_dir=str(root), _step_snapshot_id="s", _current_task_id="t")


def test_the_python_of_the_project_starts_in_the_sandbox_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    own = tmp_path / ".venv" / "bin" / "python"
    own.parent.mkdir(parents=True)
    own.write_text("")
    started: list[str] = []

    def sandboxed(cmd: list[str], cwd: Any, **_: Any) -> Any:
        started.append(cmd[0])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def outside(cmd: list[str], *_: Any, **__: Any) -> Any:
        raise AssertionError(f"started outside the sandbox: {cmd}")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", sandboxed)
    monkeypatch.setattr(proof.subprocess, "run", outside)
    assert (proof._python_runner(tmp_path, tmp_path) or [""])[0] == str(own)
    assert started == [str(own)]


def test_the_old_source_counts_also_within_the_same_second(tmp_path: Path) -> None:
    cached = tmp_path / "__pycache__" / "calc.cpython-311.pyc"
    cached.parent.mkdir()
    cached.write_bytes(b"of the new source")
    proof._restore(tmp_path, proof.Target([("calc.py", "a - b\n")], [], []))
    assert not cached.exists()


@links
def test_the_proof_does_not_write_through_a_link(tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text("new\n")
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "lib.py").symlink_to(outside)
    (copy / "folder").symlink_to(tmp_path, target_is_directory=True)
    for name in ("lib.py", "folder/outside.py"):
        with pytest.raises(proof._DidNotRun):
            proof._restore(copy, proof.Target([(name, "old\n")], [], []))
    assert outside.read_text() == "new\n"


def test_a_private_run_leaves_no_test_notes_and_no_project(prefs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "p"
    project.mkdir()
    (project / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(test_notes, "files_of_the_run", lambda _run: [("a.py", None)])
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    assert test_notes.write_test_notes(_run_of(project), task="a secret plan") is None
    assert profiles.detect_and_store(project)["first_open"] is True
    assert not (project / ".codingAgent").exists() and not prefs.exists()


@links
def test_the_notes_do_not_follow_a_link_of_the_project(prefs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, outside = tmp_path / "p", tmp_path / "outside"
    (project / ".codingAgent").mkdir(parents=True)
    outside.mkdir()
    (project / "a.py").write_text("x = 1\n")
    (project / ".codingAgent" / "test-notes").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(test_notes, "files_of_the_run", lambda _run: [("a.py", None)])
    assert test_notes.write_test_notes(_run_of(project), task="x") is None
    assert not list(outside.iterdir())


def test_the_settings_keep_what_the_setup_stored(prefs: Path, tmp_path: Path) -> None:
    project = tmp_path / "shop"
    project.mkdir()
    setup_questions.apply_setup_answers(project, {"what": "A website or web app", "data": "Payments", "who": "The public"})
    profiles.change_project_security(project, {"profile": "game", "off": False})
    entry = profiles.project_entry(project)
    assert (entry["setup"], entry["audience"], entry["profile"]) == ("done", "the public", "game")
    assert set(profiles._stored_profile_ids(entry)) == {"web-page", "game"}
    assert "payment" in entry["required"]
    profiles.change_project_security(project, {"required": []})
    assert profiles.effective_required(project) == profiles._effective_required_entry({"profile": "game", "profiles": entry["profiles"]})


def test_a_choice_that_cannot_be_stored_is_not_called_saved(prefs: Path, tmp_path: Path) -> None:
    prefs.write_text("{broken")
    with pytest.raises(OSError):
        profiles.change_project_security(tmp_path, {"off": True})
    assert prefs.read_text() == "{broken"


def test_a_change_that_is_not_saved_is_said_in_the_window(prefs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []
    monkeypatch.setattr(up, "on_notice", said.append)
    prefs.write_text("{broken")
    up.update_prefs(lambda data: {**data, "choice": 1})
    assert len(said) == 1 and "not saved" in said[0] and str(prefs) in said[0]


def _held(path: Path) -> tuple[threading.Thread, threading.Event]:
    taken, let_go = threading.Event(), threading.Event()

    def work() -> None:
        with FileLock(Path(f"{path}.lock"), timeout=10):
            taken.set()
            let_go.wait(20)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    assert taken.wait(10)
    return thread, let_go


def test_the_window_does_not_stand_still_and_the_last_choice_wins(prefs: Path) -> None:
    prefs.write_text("{}")
    holder, let_go = _held(prefs)

    async def window() -> float:
        started = time.monotonic()
        up.update_prefs(lambda data: {**data, "choice": "first"})
        return time.monotonic() - started

    assert asyncio.run(window()) < 2.0
    let_go.set()
    up.update_prefs(lambda data: {**data, "choice": "second"})
    holder.join(10)
    end = time.monotonic() + 15
    while up._waiting and time.monotonic() < end:
        time.sleep(0.05)
    assert json.loads(prefs.read_text())["choice"] == "second"


def test_a_change_made_just_before_the_end_is_saved(prefs: Path) -> None:
    prefs.write_text("{}")
    holder, let_go = _held(prefs)
    code = (
        "import src.core.user_prefs as up\n"
        "up._PREFS_LOCK_TIMEOUT_SECONDS = 0.2\nup._PREFS_LOCK_BACKGROUND_ATTEMPTS = 100\n"
        "up.update_prefs(lambda data: {**data, 'choice': 'last'})\nprint('main ends', flush=True)\n"
    )
    child = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    assert child.stdout is not None and "main ends" in child.stdout.readline()
    let_go.set()
    holder.join(10)
    assert child.wait(30) == 0
    assert json.loads(prefs.read_text())["choice"] == "last"

"""FE30-7 and FE30-8: a killed run is noticed, and runs of the command line are found again."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.cli.headless_runner import load_last_user_task
from src.cli.headless_session import save_run
from src.core.orchestration.rollback_manager import RollbackManager
from src.core.orchestration.stopped_runs import note_step, noted_while_running, take_up_stopped_runs
from src.core.orchestration.unfinished import answer

_KILLED = """
import os, sys
from types import SimpleNamespace
from pathlib import Path
from src.core.orchestration.rollback_manager import RollbackManager
from src.core.orchestration.stopped_runs import note_step, noted_while_running
root = Path(sys.argv[1])
manager = RollbackManager(str(root))
with noted_while_running(SimpleNamespace(working_dir=str(root)), []):
    pass
orch = SimpleNamespace(working_dir=str(root), rollback_manager=manager)
with noted_while_running(orch, [{"role": "user", "content": "make f return 2"}]):
    if sys.argv[2] == "work":
        step = manager.capture_preimages(["a.py", "new.py"], step_id="step_1")
        note_step(orch, step)
        (root / "a.py").write_text("HALF")
        (root / "new.py").write_text("x")
    os._exit(9)
"""


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    folder = tmp_path / "p"
    folder.mkdir()
    (folder / "a.py").write_text("def f(): return 1\n")
    return folder


def _kill(project: Path, how: str) -> None:
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])}
    assert subprocess.run([sys.executable, "-c", _KILLED, str(project), how], env=env, timeout=60).returncode == 9


def test_the_next_start_tells_what_a_killed_run_left(project):
    _kill(project, "work")
    words = take_up_stopped_runs(project)
    assert "a.py, new.py" in words and "/unfinished 1" in words
    task, _text = answer(project, "1")
    assert "make f return 2" in task and "stopped in the middle" in task
    assert "-def f(): return 1" in (project / ".codingAgent/unfinished/1.patch").read_text()
    assert take_up_stopped_runs(project) == "", "told once"


def test_a_killed_run_that_changed_nothing_is_forgotten(project):
    _kill(project, "read")
    assert take_up_stopped_runs(project) == ""
    assert not list((project / ".codingAgent/running").glob("*"))


def test_a_run_that_still_works_is_left_alone(project):
    manager = RollbackManager(str(project))
    orch = SimpleNamespace(working_dir=str(project), rollback_manager=manager)
    with noted_while_running(orch, [{"role": "user", "content": "x"}]):
        note_step(orch, manager.capture_preimages(["a.py"], step_id="step_1"))
        (project / "a.py").write_text("half")
        assert take_up_stopped_runs(project) == ""
        note = next((project / ".codingAgent/running").glob("*.json"))
        note.write_text(json.dumps({**json.loads(note.read_text()), "pid": os.getppid()}))
        assert take_up_stopped_runs(project) == "", "another process that lives"
    assert not list((project / ".codingAgent/running").glob("*"))


@pytest.mark.parametrize("text", ["{ half", "[]", '{"pid": "x", "step": "../../etc"}', '{"pid": 0, "step": 5}'])
def test_a_damaged_note_does_not_stop_the_start(project, text):
    (project / ".codingAgent/running").mkdir(parents=True)
    (project / ".codingAgent/running/1-a.json").write_text(text)
    assert take_up_stopped_runs(project) == ""


def test_the_last_task_of_this_project_is_found(project, tmp_path):
    save_run(str(project), [{"role": "user", "content": "mine"}], {"assistant_message": "done"}, {"turns": 2})
    other = tmp_path / "other"
    other.mkdir()
    save_run(str(other), [{"role": "user", "content": "of the other project"}], {}, {})
    assert load_last_user_task(str(project)) == "mine"
    (tmp_path / "third").mkdir()
    assert load_last_user_task(str(tmp_path / "third")) == ""

"""TUI-34: the files of a prompt come back byte for byte; what somebody else changed is not touched."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration import turn_undo
from src.core.orchestration.orchestrator import Orchestrator
from src.core.orchestration.orchestrator_helpers import begin_step_transaction_impl
from src.core.orchestration.rollback_manager import RollbackManager
from src.core.orchestration.turn_undo import begin_turn, finish_turn, put_back


def _orch(root: Path) -> SimpleNamespace:
    orch = SimpleNamespace(working_dir=str(root), rollback_manager=RollbackManager(str(root)), _session_modified_files=set(), private=False)
    orch.commit = lambda: Orchestrator.commit_step_transaction(orch)
    return orch


def _run(orch, change, *names: str, folders: tuple[str, ...] = ()):
    """One step: copies first, then the change, then it is kept."""
    begin_step_transaction_impl(orch)
    if folders:
        orch.rollback_manager.capture_preimages(list(folders), orch._step_snapshot_id, create_directories=True)
    orch.rollback_manager.capture_preimages(list(names), orch._step_snapshot_id)
    change()
    assert orch.commit() is True


def _tree(root: Path) -> dict[str, bytes | None]:
    return {
        path.relative_to(root).as_posix(): None if path.is_dir() else path.read_bytes()
        for path in root.rglob("*") if ".codingAgent" not in path.parts and ".agent-context" not in path.parts
    }


@pytest.fixture
def root(tmp_path):
    (tmp_path / "a.py").write_bytes(b"one\r\ntwo \xc3\xbc\n")
    (tmp_path / "b.bin").write_bytes(b"\x00\xff\r\n")
    (tmp_path / "gone.txt").write_bytes(b"to delete")
    return tmp_path


def test_undo_and_redo_are_equal_byte_for_byte(root):
    orch = _orch(root)
    RollbackManager(str(root))
    before = _tree(root)

    def change():
        (root / "a.py").write_bytes(b"three\r\n")
        (root / "b.bin").write_bytes(b"\x00\x01")
        (root / "gone.txt").unlink()
        (root / "new/deep").mkdir(parents=True)
        (root / "new/deep/c.py").write_bytes(b"c\n")
        (root / "made").mkdir()

    begin_turn(orch)
    _run(orch, change, "a.py", "b.bin", "gone.txt", "new/deep/c.py", folders=("made",))
    after = _tree(root)
    turn = finish_turn(orch)
    result = put_back(turn)
    assert result.done == ["a.py", "b.bin", "gone.txt", "new/deep/c.py"] and not result.left and not result.failed
    assert _tree(root) == before
    assert put_back(turn, again=True).done == result.done and _tree(root) == after
    assert put_back(turn).done == result.done and _tree(root) == before


def test_what_somebody_else_changed_stays(root):
    orch = _orch(root)
    begin_turn(orch)

    def change():
        (root / "a.py").write_text("agent")
        (root / "gone.txt").write_text("agent")
        (root / "new").mkdir()
        (root / "new/c.py").write_text("agent")

    _run(orch, change, "a.py", "gone.txt", "new/c.py")
    (root / "a.py").write_text("by hand")
    (root / "new/mine.txt").write_text("mine")
    turn = finish_turn(orch)
    result = put_back(turn)
    assert result.left == ["a.py"] and (root / "a.py").read_text() == "by hand"
    assert (root / "gone.txt").read_text() == "to delete" and not (root / "new/c.py").exists()
    assert (root / "new/mine.txt").read_text() == "mine"
    (root / "gone.txt").write_text("by hand too")
    again = put_back(turn, again=True)
    assert again.left == ["a.py", "gone.txt"] and (root / "gone.txt").read_text() == "by hand too"
    assert (root / "new/c.py").read_text() == "agent"


def test_two_steps_of_one_prompt_go_back_to_the_first_state(root):
    orch = _orch(root)
    begin_turn(orch)
    _run(orch, lambda: (root / "a.py").write_text("1"), "a.py")
    _run(orch, lambda: (root / "a.py").write_text("2"), "a.py")
    before = b"one\r\ntwo \xc3\xbc\n"
    turn = finish_turn(orch)
    assert put_back(turn).done == ["a.py"] and (root / "a.py").read_bytes() == before
    assert finish_turn(orch) is None, "the next prompt starts with nothing"


def test_a_file_of_a_command_is_named_and_an_older_one_is_not(root):
    orch = _orch(root)
    orch._session_modified_files.update({str(root / "b.bin")})
    begin_turn(orch)
    _run(orch, lambda: (root / "a.py").write_text("agent"), "a.py")
    (root / "gone.txt").write_text("sed did it")
    orch._session_modified_files.update({str(root / "a.py"), str(root / "gone.txt")})
    turn = finish_turn(orch)
    assert turn.outside == ["gone.txt"] and list(turn.files) == ["a.py"]


def test_an_undone_run_and_a_huge_one_have_no_files(root, monkeypatch):
    orch = _orch(root)
    begin_turn(orch)
    begin_step_transaction_impl(orch)
    orch.rollback_manager.capture_preimages(["a.py"], orch._step_snapshot_id)
    (root / "a.py").write_text("x")
    orch._session_modified_files.add(str(root / "a.py"))
    assert Orchestrator.rollback_step_transaction(orch)["ok"]
    turn = finish_turn(orch)
    assert not turn.files and not turn.lost and not turn.outside
    monkeypatch.setattr(turn_undo, "MOST_CHARS", 10)
    begin_turn(orch)
    _run(orch, lambda: (root / "a.py").write_text("y" * 20), "a.py")
    turn = finish_turn(orch)
    assert turn.lost and not turn.files


@pytest.mark.skipif(sys.platform == "win32", reason="needs a link and rights")
def test_no_link_is_followed_and_the_rights_come_back(root, tmp_path_factory):
    away = tmp_path_factory.mktemp("away") / "secret.txt"
    away.write_text("agent")
    os.chmod(root / "gone.txt", 0o755)
    orch = _orch(root)
    begin_turn(orch)

    def change():
        (root / "a.py").write_text("agent")
        (root / "gone.txt").unlink()

    _run(orch, change, "a.py", "gone.txt")
    (root / "a.py").unlink()
    (root / "a.py").symlink_to(away)
    result = put_back(finish_turn(orch))
    assert result.left == ["a.py"] and away.read_text() == "agent"
    assert (root / "gone.txt").stat().st_mode & 0o777 == 0o755

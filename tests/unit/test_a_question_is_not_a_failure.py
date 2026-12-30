"""A run that answers a question with the help of a command, and changes nothing, went well.

Found on 2026-12-30 after the audit: ``ls`` opened a snapshot, no check was needed, and so the
guard at the end called each such run "failed" and "undone".
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.core.orchestration.rollback_manager import RollbackManager
from src.core.orchestration.this_run import left_everything_as_it_was

_WELL = {"run": {"status": "completed", "outcome": "complete"}, "modified_files": [], "errors": []}


@pytest.fixture
def orch(tmp_path):
    (tmp_path / "a.py").write_bytes(b"one\r\n")
    (tmp_path / "b.bin").write_bytes(b"\xff\x00\x01")
    manager = RollbackManager(str(tmp_path), private=True)
    return SimpleNamespace(rollback_manager=manager, commit_step_transaction=lambda: True)


def test_no_file_was_touched(orch):
    assert left_everything_as_it_was(orch, _WELL, "step_1")


def test_a_file_that_was_opened_for_a_change_but_is_the_same(orch):
    step = orch.rollback_manager.capture_preimages(["a.py", "b.bin", "new.py"], step_id="step_1")
    assert left_everything_as_it_was(orch, _WELL, step)


@pytest.mark.parametrize("name, content", [("a.py", b"two\r\n"), ("a.py", b"one\n"), ("b.bin", b"\xff"), ("new.py", b"")])
def test_a_changed_or_new_file_has_to_be_checked(orch, tmp_path, name, content):
    step = orch.rollback_manager.capture_preimages(["a.py", "b.bin", "new.py"], step_id="step_1")
    (tmp_path / name).write_bytes(content)
    assert not left_everything_as_it_was(orch, _WELL, step)


@pytest.mark.parametrize("more", [
    {"run": {"status": "failed"}}, {"verification_passed": False}, {"modified_files": ["a.py"]}, {"errors": ["x"]}, {"run": None},
])
def test_a_run_that_did_not_end_well_is_judged_as_before(orch, more):
    assert not left_everything_as_it_was(orch, {**_WELL, **more}, "step_1")

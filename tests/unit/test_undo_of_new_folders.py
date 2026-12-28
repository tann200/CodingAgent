"""FA26-73: work in a new folder can be undone, and what is not of the run stays."""

import pytest

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.orchestration.rollback_manager import RollbackManager


def _step(root, *names):
    manager = RollbackManager(str(root))
    snapshot = manager.capture_preimages(list(names), "step_1")
    return manager, snapshot


@pytest.mark.parametrize("names", [("new", "new/sub", "new/sub/a.py"), ("new/sub/a.py", "new/sub", "new")])
def test_a_new_folder_with_its_files_is_undone(tmp_path, names):
    (tmp_path / "old.py").write_text("before")
    manager, snapshot = _step(tmp_path, "old.py", *names)
    (tmp_path / "new/sub/__pycache__").mkdir(parents=True)
    (tmp_path / "new/sub/__pycache__/a.cpython-313.pyc").write_bytes(b"\0")
    (tmp_path / "new/sub/a.py").write_text("x")
    (tmp_path / "old.py").write_text("after")
    assert manager.record_post_mutation_state(snapshot)
    assert manager.rollback(snapshot)["ok"]
    assert not (tmp_path / "new").exists() and (tmp_path / "old.py").read_text() == "before"


def test_a_file_of_the_user_stays_and_the_rest_is_undone(tmp_path):
    (tmp_path / "old.py").write_text("before")
    manager, snapshot = _step(tmp_path, "old.py", "new", "new/a.py")
    (tmp_path / "new").mkdir()
    (tmp_path / "new/a.py").write_text("x")
    (tmp_path / "old.py").write_text("after")
    assert manager.record_post_mutation_state(snapshot)
    (tmp_path / "new/mine.txt").write_text("mine")
    result = manager.rollback(snapshot)
    assert not result["ok"]
    assert (tmp_path / "old.py").read_text() == "before" and not (tmp_path / "new/a.py").exists()
    assert (tmp_path / "new/mine.txt").read_text() == "mine"


def test_a_call_without_arguments_is_kept():
    call = {"function": {"name": "list_dir", "arguments": ""}}
    assert OpenAICompatibleAdapter(default_model="x").extract_tool_calls({"tool_calls": [call]}) == [{"name": "list_dir", "args": {}}]

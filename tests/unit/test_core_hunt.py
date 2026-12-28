"""Offline regressions for file transactions, verification, context and responses."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration.rollback_manager import RollbackManager


@pytest.mark.parametrize("private", [False, True])
def test_later_work_survives_undo(tmp_path, private):
    manager = RollbackManager(str(tmp_path), private=private)
    folder = tmp_path / "folder"
    folder.mkdir()
    p = folder / "note.txt"
    p.write_bytes(b"before")
    sid = manager.snapshot_files(["folder"])
    p.write_bytes(b"agent")
    assert manager.record_post_mutation_state(sid)
    assert manager.preview_rollback(sid, paths=["folder/note.txt"])["file_count"] == 1
    p.write_bytes(b"user")
    assert not manager.rollback(sid)["ok"]
    if not private:
        assert manager.cleanup_old_snapshots(0) == 1
        assert not manager.rollback(sid)["ok"]
    assert p.read_bytes() == b"user"


def test_undo_directory_and_literal_marker(tmp_path):
    m = RollbackManager(str(tmp_path))
    d = tmp_path / "new"
    sid = m.snapshot_files(["new"])
    d.mkdir()
    assert m.record_post_mutation_state(sid)
    p = d / "user.txt"
    p.write_bytes(b"__DIRECTORY__")
    assert not m.rollback(sid)["ok"]
    sid = m.capture_preimages(["new/user.txt"])
    p.unlink()
    assert RollbackManager(str(tmp_path)).rollback(sid)["ok"]
    assert p.read_bytes() == b"__DIRECTORY__"


def test_replacement_needs_new_read(tmp_path):
    from src.core.orchestration.pipeline.read_before_write import _check_read_before_write
    p = tmp_path / "test.md"
    p.write_bytes(b"one")
    o = SimpleNamespace(working_dir=tmp_path, _session_modified_files={str(p.resolve())},
                        _session_read_files=set())
    def check():
        return _check_read_before_write(o, "write_file", {"path": p.name}, {"write_file"})
    assert check() is None
    q = tmp_path / "replacement"
    q.write_bytes(b"two")
    q.replace(p)
    assert check()["ok"] is False


def test_diff_rows_and_newline():
    from src.tools._file_io import _generate_write_diff
    diff, added, removed = _generate_write_diff(Path("x"), "a\n--old\n", "a\n++new\n")
    assert diff.splitlines()[-3:] == [" a", "---old", "+++new"]
    assert (added, removed) == (1, 1)
    assert "No newline" in _generate_write_diff(Path("x"), "a\n", "a")[0]


def test_large_read_boundaries(tmp_path):
    from src.tools._file_io import read_file
    p = tmp_path / "big.txt"
    p.write_bytes(b"x\n" * 200000 + b"last\n")
    result = read_file(p.name, workdir=tmp_path, start_line=200001)
    assert result["content"] == "last\n"
    p.write_bytes(b"x\n" * 199999 + "a€".encode())
    assert read_file(p.name, workdir=tmp_path, end_line=1)["content"] == "x\n"
    assert read_file(p.name, workdir=tmp_path)["status"] == "ok"


def test_write_existing_targets(tmp_path):
    from src.tools._file_io import read_file, write_file
    d = tmp_path / "docs"
    d.mkdir()
    read_file(d.name, workdir=tmp_path)
    assert write_file(d.name, "x", workdir=tmp_path)["status"] == "error"
    assert not list(d.iterdir())
    p = tmp_path / "empty.txt"
    p.touch()
    read_file(p.name, workdir=tmp_path)
    assert write_file(p.name, "x", workdir=tmp_path)["is_new_file"] is False


def test_case_rename(tmp_path):
    from src.tools._file_io import read_file, rename_file
    (tmp_path / "notes.txt").touch()
    read_file("notes.txt", workdir=tmp_path)
    assert rename_file("notes.txt", "Notes.txt", workdir=tmp_path)["status"] == "ok"
    assert "Notes.txt" in [p.name for p in tmp_path.iterdir()]


@pytest.mark.asyncio
async def test_verify_all_files_and_failed_rename(tmp_path):
    from src.core.orchestration.graph.nodes.verification_node import verification_node
    state = dict(working_dir=str(tmp_path), runtime={"policy": {}}, next_action="continue")
    for name, text in [("bad.py", "def unfinished("), ("good.py", "x=1")]:
        (tmp_path / name).write_text(text)
    result = await verification_node(dict(state, modified_files=["bad.py", "good.py"],
                                          last_result={"path": str(tmp_path / "good.py")}), {})
    assert result["verification_result"]["syntax"]["status"] == "fail"
    assert not result.get("_verified_file_hashes")
    result = await verification_node(dict(state, last_tool_name="rename_file",
                                          last_result={"status": "error"}), {})
    assert not result["verification_passed"]


@pytest.mark.asyncio
async def test_explicit_verification(tmp_path):
    from src.core.orchestration.graph.nodes.verification_node import verification_node
    result = await verification_node(dict(working_dir=str(tmp_path), model_tier="small",
                                          runtime={"policy": {"verification_mode": "targeted"}},
                                          current_plan=[{"description": "Run tests"}]), {})
    assert result["verification"]["required"]


@pytest.mark.asyncio
async def test_final_settlement():
    from src.core.orchestration.graph.nodes.finalize_node import finalize_node
    o = SimpleNamespace(_step_snapshot_id="step1", commit_step_transaction=lambda: False)
    result = await finalize_node(dict(orchestrator=o, verification_passed=True), {})
    assert result["run"]["outcome"] == "failed"
    result = await finalize_node(dict(verification={"settlement": "rollback_failed"},
                                      settlement_snapshot_id="step1",
                                      settlement_residual_files=["notes.txt"]), {})
    assert result["settlement_residual_files"] == ["notes.txt"]
    assert result["run"]["outcome"] == "failed"


def test_relative_context_cache_and_budget(tmp_path, monkeypatch):
    from src.core.context.context_builder import ContextBuilder
    for name in ("one", "two"):
        d = tmp_path / name
        d.mkdir()
        monkeypatch.chdir(d)
        p = Path("TODO.md")
        p.write_text(name)
        os.utime(p, (1700000000, 1700000000))
        ContextBuilder.invalidate_path(str(p))
        assert ContextBuilder._read_text_cached(p) == name
    builder = ContextBuilder(working_dir=str(tmp_path), token_estimator=len)
    msgs = builder.build_prompt("operational", [], "do this\n" * 10000, [], [],
                                max_tokens=4096, include_prior_context=False)
    assert sum(len(m["content"]) for m in msgs) <= 4096


def test_adapter_offline(monkeypatch):
    from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
    a = OpenAICompatibleAdapter(default_model="fixture")
    assert not a.generate([], stream=True)["ok"]
    a.base_url = "https://fixture.invalid/v1"
    reply = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {} )
    monkeypatch.setattr(a, "_execute_with_retry", lambda *args, **kwargs: reply)
    assert not a.generate([])["ok"]
    call = {"name": "list_dir", "arguments": {}}
    reply.json = lambda: {"choices": [{"message": {"function_call": call}}]}
    response = a.generate([])
    assert response["choices"][0]["finish_reason"] is None
    assert a.extract_tool_calls(response) == [{"name": "list_dir", "args": {}}]
    for bad in [{"function": "broken"}, dict(call, arguments='{"path":')]:
        assert a.extract_tool_calls({"tool_calls": [bad]}) == []

"""D2: only what the agent has seen counts as known.

A file may only be overwritten when the model has read it or written it.
The hole tried on ``cd313c7``::

    never read                                    -> refused, right
    a command changed it, never seen by the model -> write_file allowed, wrong

A formatter, a generator or ``git checkout`` touches a file and the next
``write_file`` replaced work nobody had looked at.  The fix: a new
``_session_authored_files`` set holds only what a **successful file tool**
wrote; ``session_written`` and ``known_in_session`` read it, and
``_session_modified_files`` keeps every changed file for the checks, the
receipt and ``/undo`` as before.

The two messages when the turns ran out (item 5): "Turn budget exhausted"
comes first and the last error of a tool after it — an old tool error no
longer hides the exhaustion.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any


def _orch_stub(
    tmp_path: Path,
    *,
    read: Any = (),
    written: Any = (),
    authored: Any = None,
) -> SimpleNamespace:
    """A minimal orchestrator.  ``authored=None``: the attribute is absent
    (an old session state, a stub); otherwise it is the set the pipeline
    keeps for files its own file tools wrote."""
    ns = SimpleNamespace(
        working_dir=str(tmp_path),
        _session_read_files=set(read),
        _session_modified_files=set(written),
    )
    if authored is not None:
        ns._session_authored_files = set(authored)
    return ns


def _pipeline_guard(orch: Any, name: str, args: dict) -> Any:
    from src.core.orchestration.orchestrator import WRITE_TOOLS_REQUIRING_READ
    from src.core.orchestration.pipeline.read_before_write import (
        _check_read_before_write,
    )

    return _check_read_before_write(orch, name, args, WRITE_TOOLS_REQUIRING_READ)


def _patch_infra(monkeypatch: Any) -> None:
    """Minimal offline Orchestrator setup (pattern from test_session_write_read_before_write)."""
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator._ensure_provider_manager_initialized_sync",
        lambda: None,
    )
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator.Orchestrator._background_model_check",
        lambda self: None,
    )
    try:
        monkeypatch.setattr(
            "src.core.memory.distiller.generate_session_title",
            lambda msg: "Test Session",
        )
    except AttributeError:
        pass
    try:
        import src.core.orchestration.graph.builder as _builder

        monkeypatch.setattr(_builder, "_COMPILED_GRAPH", None)
    except AttributeError:
        pass


def _make_orch(tmp_path: Path, monkeypatch: Any) -> Any:
    from src.core.inference.adapters.mock_adapter import MockAdapter
    from src.core.orchestration.orchestrator import Orchestrator

    _patch_infra(monkeypatch)
    return Orchestrator(
        adapter=MockAdapter(responses=[], strict=False),
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
    )


def _bash_change(orch: Any, tmp_path: Path, mutate) -> None:
    """A command changes a file: the state before, the change, the record."""
    from src.core.orchestration.graph.nodes.frontier_dispatch import (
        capture_workspace_file_state,
        record_bash_mutations,
    )

    before = capture_workspace_file_state(str(tmp_path))
    mutate()
    record_bash_mutations(orch, str(tmp_path), before, "black .")


# ---------------------------------------------------------------------------
# The hole of the ticket: a command changed the file, the model never saw it
# ---------------------------------------------------------------------------


def test_a_file_never_read_is_refused(tmp_path: Path) -> None:
    """The first line of the ticket, and right today: refused."""
    target = tmp_path / "scratch.py"
    target.write_text("x = 1\n", encoding="utf-8")
    result = _pipeline_guard(_orch_stub(tmp_path), "write_file", {"path": "scratch.py"})
    assert result is not None and result.get("ok") is False
    assert "must read" in str(result.get("error"))


def test_a_command_that_changed_a_file_is_not_authorship(tmp_path: Path) -> None:
    """The second line of the ticket: a command changed the file and the
    model never saw it — ``write_file`` must be refused, not allowed."""
    target = tmp_path / "gen.py"
    target.write_text("x = 1\n", encoding="utf-8")
    orch = _orch_stub(
        tmp_path,
        written={str(target.resolve())},  # the command's change is in the modified set
        authored=set(),  # no file tool of the session wrote it
    )
    result = _pipeline_guard(orch, "write_file", {"path": "gen.py"})
    assert result is not None, "a command's change is not knowledge"
    assert result.get("ok") is False
    # The file was never known, so the message asks for a read, not a re-read.
    error = str(result.get("error"))
    assert "must read" in error and "again" not in error


def test_a_real_session_command_change_refuses_the_write(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The same hole through a real orchestrator: a formatter-like command
    changes a file nobody read; the next write_file is refused and the file
    keeps its bytes."""
    target = tmp_path / "gen.py"
    target.write_text("x = 1\n", encoding="utf-8")
    orch = _make_orch(tmp_path, monkeypatch)
    try:
        _bash_change(orch, tmp_path, lambda: target.write_text("x = 2\n", encoding="utf-8"))
        assert str(target.resolve()) in orch._session_modified_files
        result = orch.execute_tool(
            {"name": "write_file", "arguments": {"path": "gen.py", "content": "x = 3\n"}}
        )
        assert target.read_text(encoding="utf-8") == "x = 2\n", "the write must not land"
        blob = str(result.get("error") or result)
        assert "must read" in blob, blob
    finally:
        orch.close()


def test_an_orchestrator_without_the_new_set_keeps_the_old_behaviour(
    tmp_path: Path,
) -> None:
    """An old session state (no ``_session_authored_files`` attribute at
    all) keeps the behaviour it had: the modified set counts."""
    target = tmp_path / "scratch.py"
    target.write_text("x = 1\n", encoding="utf-8")
    orch = _orch_stub(tmp_path, written={str(target.resolve())})  # no authored set
    assert _pipeline_guard(orch, "write_file", {"path": "scratch.py"}) is None


# ---------------------------------------------------------------------------
# Real-user inputs
# ---------------------------------------------------------------------------


def test_create_then_edit_without_a_read_works(tmp_path: Path, monkeypatch: Any) -> None:
    """Create, then edit by exact text — no read in between (the faceoff
    evidence of 2026-12-26 must not regress)."""
    orch = _make_orch(tmp_path, monkeypatch)
    try:
        created = orch.execute_tool(
            {
                "name": "write_file",
                "arguments": {"path": "scratch.py", "content": "x = 1\n"},
            }
        )
        assert (tmp_path / "scratch.py").exists(), f"create failed: {created}"
        edited = orch.execute_tool(
            {
                "name": "edit_file",
                "arguments": {
                    "path": "scratch.py",
                    "old_string": "x = 1",
                    "new_string": "x = 2",
                },
            }
        )
        blob = str(edited.get("error") or "")
        assert "must read" not in blob, blob
        assert (tmp_path / "scratch.py").read_text(encoding="utf-8") == "x = 2\n"
    finally:
        orch.close()


def test_a_formatted_file_refuses_a_whole_write_but_an_exact_edit_goes(
    tmp_path: Path,
) -> None:
    """A file the model wrote, then the project formatter changed: refused
    for the whole file, allowed for an edit by exact text — as today."""
    target = tmp_path / "fmt.py"
    target.write_text("x = 1\n", encoding="utf-8")
    resolved = str(target.resolve())
    orch = _orch_stub(tmp_path, written={resolved}, authored={resolved})
    # What post_hooks records for the session's own write: the version at
    # the moment the session produced the bytes.
    from src.tools.guardrails import remember_file_version

    remember_file_version(orch, resolved, written=True)
    # The formatter rewrites the file behind the session's back.
    target.write_text("x  =  1  # reformatted\n", encoding="utf-8")

    whole = _pipeline_guard(orch, "write_file", {"path": "fmt.py"})
    assert whole is not None and whole.get("ok") is False
    assert "again" in str(whole.get("error"))  # it changed after you wrote it

    edit = _pipeline_guard(
        orch,
        "edit_file",
        {"path": "fmt.py", "old_string": "x  =  1  # reformatted", "new_string": "x = 1"},
    )
    assert edit is None, "an exact-text edit compares the text with the file as it is"


def test_an_outside_change_after_a_read_needs_a_read_again(tmp_path: Path) -> None:
    """A file the session read, then a command changed: the write is
    refused and says so ("again"), until a fresh read."""
    target = tmp_path / "seen.py"
    target.write_text("x = 1\n", encoding="utf-8")
    resolved = str(target.resolve())
    orch = _orch_stub(tmp_path, read={resolved}, authored={resolved})
    # What the read path records: the version at the moment of the read.
    from src.tools.guardrails import remember_file_version

    remember_file_version(orch, resolved)
    target.write_text("x = 99\n", encoding="utf-8")
    result = _pipeline_guard(orch, "write_file", {"path": "seen.py"})
    assert result is not None and result.get("ok") is False
    assert "again" in str(result.get("error"))


def test_a_folder_whose_files_a_command_touched_is_not_all_known(
    tmp_path: Path,
) -> None:
    """A deleted folder goes by the same rule: a command's touch is not
    authorship, so ``_all_known`` is false and the delete is refused."""
    folder = tmp_path / "tree"
    folder.mkdir()
    (folder / "a.py").write_text("x = 1\n", encoding="utf-8")
    (folder / "b.py").write_text("y = 2\n", encoding="utf-8")
    resolved = str(folder.resolve())
    orch = _orch_stub(
        tmp_path,
        written={str((folder / "a.py").resolve()), str((folder / "b.py").resolve())},
        authored=set(),
    )
    result = _pipeline_guard(orch, "delete_file", {"path": "tree"})
    assert result is not None and result.get("ok") is False
    assert folder.exists(), "the folder must survive a refused delete"


def test_a_restored_session_without_the_new_set_knows_only_what_was_read(
    tmp_path: Path,
) -> None:
    """The trap: a restored session without the new set — known is only
    what was read."""
    from src.core.orchestration.task_lifecycle import restore_continue_state_impl

    read_file = tmp_path / "read_me.py"
    other = tmp_path / "other.py"
    read_file.write_text("a = 1\n", encoding="utf-8")
    other.write_text("b = 1\n", encoding="utf-8")
    orch = SimpleNamespace(
        working_dir=str(tmp_path),
        _session_read_files=set(),
        _session_modified_files=set(),
        _session_authored_files=set(),
    )
    restore_continue_state_impl(
        orch,
        {"session_read_files": [str(read_file.resolve())]},  # no authored key
    )
    assert _pipeline_guard(orch, "write_file", {"path": "read_me.py"}) is None
    refused = _pipeline_guard(orch, "write_file", {"path": "other.py"})
    assert refused is not None and refused.get("ok") is False


def test_a_restored_session_with_the_new_set_keeps_it(tmp_path: Path) -> None:
    """The same restore, with the new set in the state: it comes back."""
    from src.core.orchestration.task_lifecycle import restore_continue_state_impl

    made = tmp_path / "made.py"
    made.write_text("a = 1\n", encoding="utf-8")
    orch = SimpleNamespace(
        working_dir=str(tmp_path),
        _session_read_files=set(),
        _session_modified_files=set(),
        _session_authored_files=set(),
    )
    restore_continue_state_impl(
        orch,
        {"session_authored_files": [str(made.resolve())]},
    )
    assert _pipeline_guard(orch, "write_file", {"path": "made.py"}) is None


def test_guardrails_read_the_authored_set(tmp_path: Path) -> None:
    """``known_in_session`` and ``check_read_before_write`` read the
    authored set, not the modified one."""
    from src.tools import guardrails

    target = tmp_path / "gen.py"
    target.write_text("x = 1\n", encoding="utf-8")
    resolved = str(target.resolve())
    orch = _orch_stub(tmp_path, written={resolved}, authored=set())

    assert guardrails.known_in_session(orch, resolved) is False

    token = guardrails._ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        result = guardrails.check_read_before_write(resolved)
    finally:
        guardrails._ACTIVE_ORCHESTRATOR_VAR.reset(token)
    assert result.get("requires_read_first") is True

    orch._session_authored_files.add(resolved)
    assert guardrails.known_in_session(orch, resolved) is True


# ---------------------------------------------------------------------------
# Item 5: the two messages when the turns ran out
# ---------------------------------------------------------------------------


def _finalize(**over: Any) -> dict:
    from src.core.orchestration.graph.nodes.frontier_exit import finalize_frontier_exit

    kw: dict = dict(
        state={},
        orchestrator=None,
        history=[],
        tool_call_count=3,
        last_result=None,
        last_tool_name=None,
        errors=[],
        turns_taken=1,
        inline_verifications=None,
        replan_required=None,
    )
    kw.update(over)
    return finalize_frontier_exit(**kw)


def test_turn_budget_exhaustion_comes_first_and_the_tool_error_after() -> None:
    """An old error of a tool no longer hides the exhaustion: the budget
    message comes first, the tool's error after it."""
    result = _finalize(
        turn_budget_exhausted=True,
        last_result={"ok": False, "error": "specific tool failure"},
    )
    error = str(result["last_result"]["error"])
    assert error.startswith("Turn budget exhausted before task completion.")
    assert "specific tool failure" in error
    assert error.index("Turn budget exhausted") < error.index("specific tool failure")

    result_tool = _finalize(
        budget_exhausted=True,
        last_result={"ok": False, "error": "last tool failed"},
    )
    error_tool = str(result_tool["last_result"]["error"])
    assert error_tool.startswith("Tool budget exhausted before task completion.")
    assert "last tool failed" in error_tool


def test_turn_budget_exhaustion_alone_is_unchanged() -> None:
    """Without an earlier tool error, the message stands alone (the pinned
    behaviour of test_frontier_exit.py)."""
    result = _finalize(turn_budget_exhausted=True)
    assert result["last_result"] == {
        "ok": False,
        "error": "Turn budget exhausted before task completion.",
    }


# ---------------------------------------------------------------------------
# The lifetime of the knowledge set (a regression the full run found)
# ---------------------------------------------------------------------------


def test_write_knowledge_outlives_one_message(tmp_path: Path, monkeypatch: Any) -> None:
    """The TUI-20 journey at the pipeline level.

    Message 1: a file tool writes notes.txt — the pipeline records it as an
    authored write.  Message 3 of the same conversation: notes.txt is
    written again.  The per-run reset (``run_agent_once_impl``, F16) clears
    the read set, but the knowledge of a write lives as long as the task —
    the lifetime of ``_session_modified_files``, the set it replaced — and
    not of the read set: the rewrite must not be refused, while a file the
    project changed between the two messages is still refused for the
    whole-file write.
    """
    import threading
    from unittest.mock import MagicMock

    from src.core.orchestration.inference_loop import run_agent_once_impl
    from src.tools.guardrails import remember_file_version

    target = tmp_path / "notes.txt"
    target.write_text("one", encoding="utf-8")
    orch = _make_orch(tmp_path, monkeypatch)
    resolved = str(target.resolve())

    # Message 1 — what post_hooks.py records for a successful write:
    # the path in the modified set, and the version + authorship credit.
    orch._session_modified_files.add(resolved)
    remember_file_version(orch, resolved, written=True)
    assert resolved in orch._session_authored_files

    # Message 3 begins — the real per-run reset inside run_agent_once_impl
    # (cancelled immediately; the reset happens before the cancelled return).
    cancel = MagicMock()
    cancel.is_set.return_value = True
    run_agent_once_impl(
        orch,
        "operational",
        [{"role": "user", "content": "add two"}],
        {},
        cancel_event=cancel,
    )

    # The read set is cleared (F16, as before); the knowledge of a write
    # survives — it lives per task, like the modified set it replaced:
    assert orch._session_read_files == set()
    assert resolved in orch._session_modified_files
    assert resolved in orch._session_authored_files, (
        "the per-run reset cleared the knowledge set: a file written in one "
        "message is unknown in the next message of the same task"
    )

    # The pipeline does not refuse the rewrite:
    refusal = _pipeline_guard(orch, "write_file", {"path": "notes.txt", "content": "one and two"})
    assert refusal is None, refusal

    # The trap still holds: a file the project changed between the two
    # messages is refused for the whole-file write — the model must read it.
    target.write_text("one and two, reformatted by the project", encoding="utf-8")
    refusal = _pipeline_guard(orch, "write_file", {"path": "notes.txt", "content": "x"})
    assert refusal is not None and "must read" in str(refusal.get("error"))

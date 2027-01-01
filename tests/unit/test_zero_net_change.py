"""SM-3 — one "you changed nothing" nudge before accepting a completion.

The rerun of 2027-01-01 (4497 r3): the agent applied a fix to
structures.py, ran the target test, reverted the fix, ran the broader
suite, and completed with no source change.  The MUTATING completion
contract checks set membership — "some file was modified" — so a full
revert still passes: every touched path stays in
``_session_modified_files``.  Nothing checked that the workspace actually
differs from its starting state.

The change log proves the difference: every recorded write carries a
pre-write fingerprint (``digest_before``), and a path the session created
records ``""``.  These tests replay the rerun's shapes through the real
change-log machinery (begin_change/record_change) and the real completion
entry point (handle_no_tool_completion).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import pytest

from src.core.orchestration.change_log import begin_change, record_change
from src.core.orchestration.graph.nodes.frontier_completion import (
    handle_no_tool_completion,
)

ORIGINAL = "def wrap_text(text, width):\n    return text\n"
MODIFIED = "def wrap_text(text, width):\n    return text[:width]\n"


class _FakeOrchestrator:
    def __init__(self, workdir: Path) -> None:
        self.working_dir = str(workdir)
        self._session_modified_files: set = set()
        self._incomplete_nudge_retries = 0
        self.event_bus = None
        self.plan_mode = None


def _write(tmp_path: Path, orch: _FakeOrchestrator, rel: str, content: str,
           tool: str = "write_file") -> None:
    """One real write through the change-log machinery.

    ``begin_change`` captures the pre-write fingerprint, ``record_change``
    journals the reconciled entry — exactly what the pipeline does.
    """
    args = {"path": rel}
    begin_change(orch, tool, args, orch.working_dir)
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    record_change(orch, tool, args, orch.working_dir)


def _delete(tmp_path: Path, orch: _FakeOrchestrator, rel: str) -> None:
    args = {"path": rel}
    begin_change(orch, "delete_file", args, orch.working_dir)
    (tmp_path / rel).unlink()
    record_change(orch, "delete_file", args, orch.working_dir)


def _orch_with_reverted_fix(tmp_path: Path) -> _FakeOrchestrator:
    """The 4497-r3 shape: create the file, fix it, revert it.

    After this the workspace is back to its original content, the change
    log holds two MODIFIED entries, and the path is in the session set.
    """
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "widget.py").write_text(ORIGINAL, encoding="utf-8")
    orch = _FakeOrchestrator(tmp_path)
    _write(tmp_path, orch, "src/widget.py", MODIFIED)   # apply the fix
    _write(tmp_path, orch, "src/widget.py", ORIGINAL)   # revert it
    orch._session_modified_files.add(str(tmp_path / "src" / "widget.py"))
    return orch


def _finish(tmp_path: Path, orch: _FakeOrchestrator, *,
            task: str = "Fix the wrap bug in widget.py",
            content: str = "Done. The wrap bug is fixed.",
            extra_modified: Optional[list] = None) -> Dict[str, Any]:
    modified = sorted(orch._session_modified_files)
    if extra_modified:
        modified += extra_modified
    return handle_no_tool_completion(
        task=task,
        content_text=content,
        turns_taken=9,
        tool_call_count=8,
        state={"modified_files": modified},
        orchestrator=orch,
        last_result={"ok": True},
        last_tool_name="edit_file_atomic",
        mutating_tool_calls_count=1,
        turns_remaining=10,
        history=[],
    )


# ---------------------------------------------------------------------------
# The rerun's shapes
# ---------------------------------------------------------------------------


def test_a_full_revert_is_nudged_once_then_accepted(tmp_path: Path) -> None:
    """4497 r3: fix, revert, complete — the nudge asks, the second
    declaration is accepted (the nudge never fails the run)."""
    orch = _orch_with_reverted_fix(tmp_path)

    first = _finish(tmp_path, orch)
    assert first["ok"] is False
    assert first["error_code"] == "zero_net_change_sent"
    assert first["_completion_detected"] is False
    assert "no net change" in first["error"]

    second = _finish(tmp_path, orch)
    assert second["ok"] is True
    assert second["_completion_detected"] is True


def test_the_message_names_the_reverted_file(tmp_path: Path) -> None:
    orch = _orch_with_reverted_fix(tmp_path)
    verdict = _finish(tmp_path, orch)
    assert "widget.py" in verdict["error"]


def test_a_created_then_deleted_scratch_with_a_reverted_source_is_nudged(
    tmp_path: Path,
) -> None:
    """The exact 4497 shape: the scratch test file was created and deleted
    again, and the source fix was reverted — nothing is left behind."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "structures.py").write_text(ORIGINAL, encoding="utf-8")
    orch = _FakeOrchestrator(tmp_path)
    _write(tmp_path, orch, "src/structures.py", MODIFIED)
    _write(tmp_path, orch, "src/structures.py", ORIGINAL)
    _write(tmp_path, orch, "t4497.py", "def test_it():\n    pass\n")
    _delete(tmp_path, orch, "t4497.py")
    orch._session_modified_files.add(str(tmp_path / "src" / "structures.py"))
    orch._session_modified_files.add(str(tmp_path / "t4497.py"))

    verdict = _finish(tmp_path, orch, task="Fix the crash in structures.py")
    assert verdict["ok"] is False
    assert verdict["error_code"] == "zero_net_change_sent"


# ---------------------------------------------------------------------------
# The conservative direction: a real change is never second-guessed
# ---------------------------------------------------------------------------


def test_a_real_change_is_accepted_without_a_nudge(tmp_path: Path) -> None:
    orch = _orch_with_reverted_fix(tmp_path)
    # The agent keeps its fix: the file no longer matches its first digest.
    _write(tmp_path, orch, "src/widget.py", MODIFIED)

    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "zero_net_change_sent"


def test_a_deletion_counts_as_a_change(tmp_path: Path) -> None:
    """An agent that deletes a file left the workspace changed: no nudge."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "old.py").write_text(ORIGINAL, encoding="utf-8")
    orch = _FakeOrchestrator(tmp_path)
    _delete(tmp_path, orch, "src/old.py")
    orch._session_modified_files.add(str(tmp_path / "src" / "old.py"))

    verdict = _finish(tmp_path, orch, task="Delete the obsolete old.py")
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "zero_net_change_sent"


def test_a_path_without_a_recorded_baseline_is_not_nudged(tmp_path: Path) -> None:
    """A bash-only change (or an identical-content write) leaves a session
    path with no change-log entry: the net change cannot be proven, so the
    nudge stays silent."""
    orch = _orch_with_reverted_fix(tmp_path)
    (tmp_path / "helper.py").write_text(ORIGINAL, encoding="utf-8")
    extra = str(tmp_path / "helper.py")  # in the session set, not in the log

    verdict = _finish(tmp_path, orch, extra_modified=[extra])
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "zero_net_change_sent"


def test_an_empty_change_log_is_not_nudged(tmp_path: Path) -> None:
    """No journal (private mode, crash, or a foreign tool): unprovable."""
    orch = _FakeOrchestrator(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "widget.py").write_text(ORIGINAL, encoding="utf-8")
    orch._session_modified_files.add(str(tmp_path / "src" / "widget.py"))

    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "zero_net_change_sent"


def test_a_read_only_task_is_never_nudged(tmp_path: Path) -> None:
    orch = _orch_with_reverted_fix(tmp_path)
    verdict = _finish(
        tmp_path, orch,
        task="Explain how wrap_text works in widget.py",
        content="wrap_text returns the text.",
    )
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "zero_net_change_sent"


def test_the_nudge_does_not_fire_when_finish_check_would_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two checks are independent: with the SM-6 experiment off, the
    zero-net-change nudge still works (it is not an experiment)."""
    monkeypatch.delenv("CODINGAGENT_FINISH_CHECK", raising=False)
    orch = _orch_with_reverted_fix(tmp_path)
    verdict = _finish(tmp_path, orch)
    assert verdict["error_code"] == "zero_net_change_sent"

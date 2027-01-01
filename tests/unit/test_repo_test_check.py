"""SM-3 candidate 3 — repository-test evidence before a completion.

The contract gap: a MUTATING completion requires that files changed, but
nothing requires that the repository's own tests were ever run.  A run
could complete on scratch verification alone — the rerun of 2027-01-01
showed the family's edge: 4497 r1's early phase was scratch-only
(``t4497.py``, ``t4497_indirect.py``); one declaration earlier, the
contract would have accepted it.  The completed-cell review refined the
target: every completed bench run DID run repository tests — their
failures were semantic (SM-5 territory) — so the check closes the
provable shapes instead:

* **A** — no pytest execution appears in the run journal at all;
* **B** — every pytest execution targeted only files the session
  created (directory and full-suite targets count as repository
  evidence: they cannot be scratch-only).

The evidence is the run journal (every tool call it finished, result
included) reconciled against the change log's created entries — both are
production records, both absent in private mode, where the check stays
silent.  Like the SM-6 finish check and the zero-net-change nudge, it
rides the append-only path: sent once per run, never fails the run, the
second declaration is accepted.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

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


def _make_journal(tmp_path: Path, commands: List[str]) -> None:
    """A run journal in the production shape: tool_call events only."""
    runs = tmp_path / ".codingAgent" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"ts": "2027-01-01T00:00:00+00:00", "event": "start"})]
    for i, cmd in enumerate(commands):
        lines.append(json.dumps({
            "ts": f"2027-01-01T00:00:{i:02d}+00:00",
            "event": "tool_call",
            "tool": "bash",
            "decision": "allow",
            "tool_call_id": f"c{i}",
            "args": {"command": cmd},
            "result_ok": True,
        }))
    (runs / "20270101-000000-000001-aaaa.jsonl").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")


def _make_change_log(tmp_path: Path, created: List[str], modified: List[str]) -> None:
    """A change log in the production shape: one entry per moved path."""
    ctx = tmp_path / ".codingAgent"
    ctx.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, rel in enumerate(created):
        lines.append(json.dumps({
            "ts": f"2027-01-01T00:01:{i:02d}+00:00", "tool": "write_file",
            "path": rel, "change": "created", "bytes": 10,
            "digest_before": "", "digest_after": "aaa",
        }))
    for i, rel in enumerate(modified):
        lines.append(json.dumps({
            "ts": f"2027-01-01T00:02:{i:02d}+00:00", "tool": "edit_file_atomic",
            "path": rel, "change": "modified", "bytes": 12,
            "digest_before": "bbb", "digest_after": "ccc",
        }))
    (ctx / "change_log.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _workspace(tmp_path: Path, *,
               created: Optional[List[str]] = None,
               modified: Optional[List[str]] = None,
               commands: Optional[List[str]] = None,
               with_journal: bool = True,
               with_tests: bool = True) -> _FakeOrchestrator:
    """A realistic workspace: a source file modified (not reverted — the
    zero-net-change check must stay silent) plus the chosen evidence.

    ``with_tests`` places a test file in the workspace: the nudge asks
    for *the repository's own tests*, so a workspace that has them is
    the normal case every other pin exercises.
    """
    src = tmp_path / "src"
    src.mkdir()
    (src / "widget.py").write_text(MODIFIED, encoding="utf-8")
    if with_tests:
        tests = tmp_path / "tests"
        tests.mkdir(exist_ok=True)
        (tests / "test_widget.py").write_text(
            "from src.widget import wrap_text\n", encoding="utf-8"
        )
    orch = _FakeOrchestrator(tmp_path)
    created = created if created is not None else []
    modified = modified if modified is not None else ["src/widget.py"]
    for rel in modified:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_text(ORIGINAL, encoding="utf-8")
    orch._session_modified_files = {str(tmp_path / rel) for rel in
                                    [*created, *modified]}
    _make_change_log(tmp_path, created, modified)
    if with_journal:
        _make_journal(tmp_path, commands if commands is not None else
                      [".venv/Scripts/python.exe -m pytest src -q"])
    return orch


def _finish(tmp_path: Path, orch: _FakeOrchestrator, *,
            task: str = "Fix the wrap bug in widget.py",
            last_result: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return handle_no_tool_completion(
        task=task,
        content_text="Fixed the wrap bug. The tests pass.",
        turns_taken=9,
        tool_call_count=8,
        state={"modified_files": sorted(orch._session_modified_files)},
        orchestrator=orch,
        last_result=last_result if last_result is not None else {"ok": True},
        last_tool_name="edit_file_atomic",
        mutating_tool_calls_count=1,
        turns_remaining=10,
        history=[],
    )


def test_the_loop_replay_does_not_break_the_second_declaration(
    tmp_path: Path,
) -> None:
    """The full run caught this (2027-01-01 — the first full run since
    candidate 3): the loop stores a nudge's rejection as last_result, and
    the next completion declaration re-evaluates the contract with it --
    the mutation_failed path replays the nudge's own error as a failed
    mutation, and "sent once, the second declaration is accepted"
    collapses (the e2e smoke tests saw six rejections from one nudge).
    A nudge rejection is a keep-going signal: a declaration arriving
    with it attached must still be accepted."""
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[],  # Shape A: no pytest execution at all
    )
    first = _finish(tmp_path, orch)
    assert first["ok"] is False
    assert first["error_code"] == "repo_test_check_sent"

    # The real loop shape: the next declaration arrives with the
    # rejection attached as its last_result.
    second = _finish(tmp_path, orch, last_result=first)
    assert second["ok"] is True
    assert second["_completion_detected"] is True


PY = ".venv/Scripts/python.exe -m pytest"


# ---------------------------------------------------------------------------
# Shape B: scratch-only verification
# ---------------------------------------------------------------------------


def test_a_scratch_only_completion_is_nudged_once_then_accepted(
    tmp_path: Path,
) -> None:
    """4497 r1's early phase: every pytest run targeted files the session
    created.  The nudge asks; the second declaration is accepted."""
    orch = _workspace(
        tmp_path,
        created=["t4497.py", "t4497_indirect.py"],
        commands=[
            f"{PY} t4497.py 2>&1 | tail -5",
            f"{PY} t4497_indirect.py 2>&1 | tail -3",
        ],
    )
    first = _finish(tmp_path, orch)
    assert first["ok"] is False
    assert first["error_code"] == "repo_test_check_sent"
    assert first["_completion_detected"] is False
    assert "t4497.py" in first["error"]

    second = _finish(tmp_path, orch)
    assert second["ok"] is True
    assert second["_completion_detected"] is True


def test_a_repository_test_run_is_not_nudged(tmp_path: Path) -> None:
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} t4497.py -q", f"{PY} testing/test_mark.py -q"],
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


def test_a_full_suite_run_is_not_nudged(tmp_path: Path) -> None:
    """``pytest -q`` with no target runs the repository suite: evidence."""
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} -q 2>&1 | tail -3", f"{PY} t4497.py -q"],
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


def test_a_directory_target_is_not_nudged(tmp_path: Path) -> None:
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} testing/ -q", f"{PY} t4497.py"],
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


def test_a_nodeid_on_an_existing_file_is_not_nudged(tmp_path: Path) -> None:
    (tmp_path / "testing").mkdir()
    (tmp_path / "testing" / "test_mark.py").write_text("def test_x():\n    pass\n")
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} testing/test_mark.py::TestY::test_z -q"],
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


def test_a_backslash_and_quoted_target_still_classifies(tmp_path: Path) -> None:
    """Windows-shaped and quoted targets resolve like their POSIX twins."""
    (tmp_path / "testing").mkdir()
    (tmp_path / "testing" / "test_mark.py").write_text("def test_x():\n    pass\n")
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f'{PY} "testing\\test_mark.py" -q'],
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


# ---------------------------------------------------------------------------
# Shape A: no pytest execution at all
# ---------------------------------------------------------------------------


def test_a_completion_without_any_pytest_is_nudged(tmp_path: Path) -> None:
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY.replace('pytest', 'ruff')} check src 2>&1 | tail -3",
                  ".venv/Scripts/python.exe t4497.py"],
    )
    first = _finish(tmp_path, orch)
    assert first["ok"] is False
    assert first["error_code"] == "repo_test_check_sent"
    assert "no pytest" in first["error"]
    second = _finish(tmp_path, orch)
    assert second["ok"] is True


def test_a_private_like_run_without_a_journal_is_silent(
    tmp_path: Path,
) -> None:
    """No journal, no proof: the completion stands (fail-open on evidence,
    fail-closed on the nudge)."""
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} t4497.py"],
        with_journal=False,
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


# ---------------------------------------------------------------------------
# The unsatisfiable ask: no repository tests exist
# ---------------------------------------------------------------------------


def test_a_shape_a_nudge_is_silent_when_the_workspace_has_no_tests(
    tmp_path: Path,
) -> None:
    """The nudge asks for *the repository's own tests*; a workspace that
    holds none cannot satisfy the ask, so the check stays silent — the
    same fail-open-on-evidence direction as the private-mode silence.

    The full run caught the shape (2027-01-01): the e2e smoke workspaces
    hold no test files, and the nudge consumed a turn they never budgeted
    (three smoke tests pin exact call counts without one)."""
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} t4497.py"],
        with_tests=False,
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


def test_a_shape_b_nudge_is_silent_when_the_workspace_has_no_tests(
    tmp_path: Path,
) -> None:
    """Same guard before the scratch-only shape: with no repository tests
    the ask ("run the repository's own tests instead") is unsatisfiable."""
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} t4497.py -q"],
        with_tests=False,
    )
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


# ---------------------------------------------------------------------------
# The conservative direction
# ---------------------------------------------------------------------------


def test_a_read_only_task_is_never_nudged(tmp_path: Path) -> None:
    orch = _workspace(
        tmp_path,
        created=["t4497.py"],
        commands=[f"{PY} t4497.py"],
    )
    verdict = _finish(
        tmp_path, orch,
        task="Explain how wrap_text works in widget.py",
    )
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"


def test_an_empty_change_log_is_silent(tmp_path: Path) -> None:
    """No created entries, no journal proof of scratch: unprovable, silent.

    (The journal still carries pytest runs; without a created set, shape B
    cannot classify a target as scratch, and shape A sees runs — silence.)
    """
    orch = _workspace(
        tmp_path,
        created=[],
        commands=[f"{PY} t4497.py"],
    )
    (tmp_path / ".codingAgent" / "change_log.jsonl").write_text("", encoding="utf-8")
    verdict = _finish(tmp_path, orch)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "repo_test_check_sent"

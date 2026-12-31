"""test_run_journal.py — FA26-21: every run traceable, stopped runs included.

The card's requirement, in one line: after any run — also a stopped one —
answer "what did it do, why, and what came of it?" without guessing.

These tests pin the card's five scenarios (kill a run halfway, a refused
command, a changed file leading back to its tool call, a secret that never
reaches the file, a private run that writes nothing) and the seven traps
(fail-closed redaction, hashes not contents, private silence, journal
errors reported once, the last-50-runs rule, exclusion from verification
and rollback, and no second source of truth).
"""

from __future__ import annotations

import contextlib
import json
import logging
import subprocess
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration import run_journal as rj

_REAL_GIT_REVISION = rj._git_revision


class _FakeOrch:
    """The smallest orchestrator the journal and the change log accept."""

    def __init__(self, workdir: Path, *, private: bool = False) -> None:
        self.working_dir = str(workdir)
        self.private = private
        self._current_task_id = "task-1"
        self.event_bus = SimpleNamespace(publish_typed=lambda event: None)


class _FakeClock:
    """A lifecycle clock carrying one finished model call."""

    def __init__(self, duration_ms: float = 1234.5) -> None:
        self.model_calls = [{"turn": 1, "duration_ms": duration_ms}]


class _RecordHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


class _MiniCaplog:
    """The subset of pytest's ``caplog`` this file uses.  The canonical
    test run disables the logging plugin (``-p no:logging``), so the real
    ``caplog`` fixture does not exist there (same pattern as
    ``test_prefs_read_survival.py``)."""

    def __init__(self, logger_name: str) -> None:
        self.records: list[logging.LogRecord] = []
        self._handler = _RecordHandler()
        self._handler.records = self.records
        self._log = logging.getLogger(logger_name)
        self._previous_level = self._log.level
        self._log.addHandler(self._handler)
        self._log.setLevel(logging.WARNING)

    @contextlib.contextmanager
    def at_level(self, level: int, logger: str) -> Iterator[None]:
        log = logging.getLogger(logger)
        previous = log.level
        log.setLevel(level)
        try:
            yield
        finally:
            log.setLevel(previous)

    def close(self) -> None:
        self._log.removeHandler(self._handler)
        self._log.setLevel(self._previous_level)


@pytest.fixture
def caplog() -> Iterator[_MiniCaplog]:
    capture = _MiniCaplog("src.core.orchestration.run_journal")
    try:
        yield capture
    finally:
        capture.close()


@pytest.fixture(autouse=True)
def _clean_journal_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts with no active run and no reported journal error."""
    rj._ACTIVE_RUNS.clear()
    rj._RUN_ENDED.clear()
    monkeypatch.setattr(rj, "_REPORTED", False)
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    # git rev-parse per begin_run is needless subprocess weight in unit tests;
    # one dedicated test restores the real helper below.
    monkeypatch.setattr(rj, "_git_revision", lambda wd: None)


def _journal_file(workdir: Path, run_id: str) -> Path:
    return rj.runs_dir(workdir) / f"{run_id}.jsonl"


def _raw_text(workdir: Path, run_id: str) -> str:
    return _journal_file(workdir, run_id).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# The card's five scenarios
# ---------------------------------------------------------------------------


def test_killing_a_run_halfway_leaves_every_finished_step_readable(
    tmp_path: Path,
) -> None:
    """Scenario 1: the process dies after the third step; the journal on
    disk keeps every finished step, and the missing ``end`` event is
    itself the evidence that the run was stopped."""
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="fix the failing test", model="prov/mod")
    assert run_id

    rj.record_model_call(
        orch,
        turn=1,
        response={
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 5,
                "prompt_tokens_details": {"cached_tokens": 40},
            }
        },
    )
    rj.record_tool_call(
        orch, tool="read_file", args={"path": "a.py"}, decision="allow",
        result_ok=True, tool_call_id="call-1",
    )
    rj.record_file_change(
        orch,
        {"path": "a.py", "change": "modified", "digest_before": "d1",
         "digest_after": "d2", "tool": "write_file"},
        tool_call_id="call-1",
    )
    rj.record_verification(
        orch,
        {"tool": "pytest", "status": "passed", "checked": ["a.py"],
         "failures": []},
    )
    # ... and here the run is killed: no end_run, no settlement.

    entries = rj.read_journal(tmp_path)
    assert [e["event"] for e in entries] == [
        "start", "model_call", "tool_call", "file_change", "verification",
    ]
    assert entries[-1]["event"] != "end"

    # Every finished step is readable from the file itself — each event
    # was appended and flushed at once, so nothing is buffered away.
    raw = _raw_text(tmp_path, run_id)
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    assert len(lines) == 5
    assert all(isinstance(json.loads(ln), dict) for ln in lines)


def test_a_refused_command_shows_its_reason(tmp_path: Path) -> None:
    """Scenario 2: a command the pipeline refused must carry the refusal
    reason into the journal, through the real ``_refused`` wiring."""
    from src.core.orchestration.tool_execution_pipeline import _refused

    orch = _FakeOrch(tmp_path)
    rj.begin_run(orch, task="edit the file")
    answer = {"ok": False, "error": "scratch.py was never read — read it first"}
    result = _refused(orch, "write_file", "call-9", answer, {"path": "scratch.py"})
    assert result is answer  # the refusal is passed through unchanged

    events = rj.read_journal(tmp_path)
    tool_events = [e for e in events if e["event"] == "tool_call"]
    assert len(tool_events) == 1
    event = tool_events[0]
    assert event["tool"] == "write_file"
    assert event["decision"] == "refused"
    assert event["result_ok"] is False
    assert "never read" in event["reason"]
    assert event["tool_call_id"] == "call-9"


def test_a_changed_file_leads_back_to_its_tool_call(tmp_path: Path) -> None:
    """Scenario 3: through the real change log — a file change carries the
    hashes before and after (never the contents) and the id of the tool
    call that made it, which resolves to a recorded tool_call event."""
    from src.core.orchestration.change_log import (
        begin_change,
        record_change,
        set_change_context,
    )

    orch = _FakeOrch(tmp_path)
    set_change_context(
        orch,
        {
            "task": "add a helper module",
            "current_step": 1,
            "current_plan": [{"description": "write util.py"}],
            "affected_files": ["util.py"],
        },
    )
    run_id = rj.begin_run(orch, task="add a helper module")
    rj.record_tool_call(
        orch, tool="write_file", args={"path": "util.py"}, decision="allow",
        result_ok=True, tool_call_id="call-7",
    )
    begin_change(orch, "write_file", {"path": "util.py"}, tmp_path)
    (tmp_path / "util.py").write_text("UNIQUE_CONTENT_MARKER = 42\n", newline="")
    entry = record_change(
        orch, "write_file", {"path": "util.py"}, tmp_path, tool_call_id="call-7"
    )
    assert entry is not None and entry["change"] == "created"

    events = rj.read_journal(tmp_path, run_id)
    changes = [e for e in events if e["event"] == "file_change"]
    assert len(changes) == 1
    change = changes[0]
    assert change["path"] == "util.py"
    assert change["tool"] == "write_file"
    assert change["tool_call_id"] == "call-7"
    # The link resolves: a tool_call event with the same id exists.
    calls = [e for e in events if e["event"] == "tool_call"]
    assert [c["tool_call_id"] for c in calls] == ["call-7"]
    # Hashes and sizes, never contents (trap 2).
    assert change["digest_after"] and change["digest_before"] == ""
    assert "bytes" not in change
    raw = _raw_text(tmp_path, run_id)
    assert "UNIQUE_CONTENT_MARKER" not in raw


def test_a_secret_never_reaches_the_file(tmp_path: Path) -> None:
    """Scenario 4: secrets in tool arguments, reasons and the user request
    itself are redacted before the journal line is written."""
    secret = "sk-" + "a1B2c3D4e5F6g7H8i9J0"  # matches the sk- pattern
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task=f"deploy with key {secret}", model="p/m")
    rj.record_tool_call(
        orch,
        tool="bash",
        args={"command": f"export TOKEN={secret}"},
        decision="allow",
        result_ok=True,
        tool_call_id="call-1",
        error=f"auth failed for {secret}",
    )
    rj.record_event(orch, "note", detail=f"used {secret}")

    raw = _raw_text(tmp_path, run_id)
    assert secret not in raw
    assert "[REDACTED]" in raw
    # The event itself survived redaction.
    events = rj.read_journal(tmp_path, run_id)
    assert [e["event"] for e in events] == ["start", "tool_call", "note"]


def test_a_private_run_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Scenario 5: ``--private`` (``orch.private`` or CODINGAGENT_PRIVATE)
    leaves no journal on disk at all."""
    orch = _FakeOrch(tmp_path, private=True)
    assert rj.begin_run(orch, task="secret task") is None
    assert rj.record_event(orch, "tool_call", tool="bash") is False
    assert rj.record_tool_call(orch, tool="bash", decision="allow") is False
    assert rj.end_run(orch, "done") is False
    assert rj.read_journal(tmp_path) == []
    # No journal line anywhere: the context directory itself may exist
    # (resolving it creates it), but it holds no run journal.
    assert not list((tmp_path / ".codingAgent").rglob("*.jsonl"))

    # The environment form of the same rule.
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    env_orch = _FakeOrch(tmp_path)
    assert rj.begin_run(env_orch, task="secret task") is None
    assert rj.read_journal(tmp_path) == []
    assert not list((tmp_path / ".codingAgent").rglob("*.jsonl"))


# ---------------------------------------------------------------------------
# Trap 1: redaction fails closed — tool and time only
# ---------------------------------------------------------------------------


def test_redaction_failure_writes_only_the_tool_and_the_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _explode(data: object, *args: object, **kwargs: object) -> object:
        raise RuntimeError("redaction exploded")

    monkeypatch.setattr("src.core.security.redaction.redact_data", _explode)
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    assert run_id  # the run continues even though redaction is broken
    rj.record_tool_call(
        orch, tool="bash", args={"command": "ls"}, decision="allow",
        reason="a reason that must not survive", result_ok=True,
    )

    events = rj.read_journal(tmp_path, run_id)
    tool_events = [e for e in events if e["event"] == "tool_call"]
    assert len(tool_events) == 1
    event = tool_events[0]
    assert event["tool"] == "bash"
    assert event["ts"]
    assert event["redaction_failed"] is True
    assert "args" not in event
    assert "reason" not in event
    assert "error" not in event


# ---------------------------------------------------------------------------
# Trap 2: hashes and sizes, not contents; long outputs cut and marked
# ---------------------------------------------------------------------------


def test_long_outputs_are_cut_and_the_cut_is_marked(tmp_path: Path) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    rj.record_event(orch, "tool_call", tool="bash", output="x" * 5000)

    events = rj.read_journal(tmp_path, run_id)
    event = events[-1]
    assert event["truncated"] is True
    assert len(event["output"]) <= rj._MAX_FIELD_CHARS + len("\u2026[cut]")
    assert event["output"].endswith("\u2026[cut]")


def test_deeply_nested_values_are_cut_too(tmp_path: Path) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    deep = {"l1": {"l2": {"l3": {"l4": {"l5": {"l6": "z" * 300}}}}}}
    rj.record_event(orch, "probe", tool="bash", data=deep)

    event = rj.read_journal(tmp_path, run_id)[-1]
    leaf = event["data"]["l1"]["l2"]["l3"]["l4"]["l5"]
    assert isinstance(leaf, str)  # beyond the depth limit: a cut string
    assert len(leaf) <= 200 + len("\u2026[cut]")
    assert "l6" in leaf
    assert event["truncated"] is True


def test_file_change_entries_carry_hashes_not_contents(tmp_path: Path) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    rj.record_file_change(
        orch,
        {
            "path": "a.py",
            "change": "modified",
            "digest_before": "abc123",
            "digest_after": "def456",
            "tool": "edit_file",
            "bytes": 12,
        },
        tool_call_id="call-1",
    )
    event = rj.read_journal(tmp_path, run_id)[-1]
    assert event["digest_before"] == "abc123"
    assert event["digest_after"] == "def456"
    assert event["path"] == "a.py"
    assert event["tool_call_id"] == "call-1"


# ---------------------------------------------------------------------------
# Trap 4: a journal error never stops or fails a run — reported once
# ---------------------------------------------------------------------------


def test_a_journal_error_never_fails_a_run_and_is_reported_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: _MiniCaplog
) -> None:
    def _explode(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(rj, "_append_line", _explode)
    orch = _FakeOrch(tmp_path)
    with caplog.at_level(
        logging.WARNING, logger="src.core.orchestration.run_journal"
    ):
        assert rj.begin_run(orch, task="t") is None  # the run continues
        assert rj.record_event(orch, "tool_call", tool="x") is False
        assert rj.record_event(orch, "tool_call", tool="y") is False
        assert rj.end_run(orch, "done") is False

    warnings = [
        r for r in caplog.records
        if r.name == "src.core.orchestration.run_journal"
    ]
    assert len(warnings) == 1
    assert "reported once" in warnings[0].getMessage()


# ---------------------------------------------------------------------------
# Trap 5: keep the last 50 runs; never delete the current one
# ---------------------------------------------------------------------------


def test_pruning_keeps_the_last_fifty_and_never_the_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rj, "MAX_KEPT_RUNS", 3)
    base = rj.runs_dir(tmp_path)
    assert base is not None
    base.mkdir(parents=True, exist_ok=True)
    names = [f"2020010{i}-000000-x{i}.jsonl" for i in range(6)]
    for name in names:
        (base / name).write_text("{}\n", encoding="utf-8")

    # The current run is the second-oldest: it must survive the prune.
    # (``current`` is a run id, without the journal suffix.)
    rj._prune_old_runs(base, current=names[1][: -len(".jsonl")])
    remaining = sorted(p.name for p in base.glob("*.jsonl"))
    assert names[1] in remaining
    assert names[0] not in remaining
    assert names[2] not in remaining
    assert len(remaining) == 4  # 6 - 2 prunable, current protected


def test_begin_run_prunes_to_the_last_fifty_runs(tmp_path: Path) -> None:
    base = rj.runs_dir(tmp_path)
    assert base is not None
    base.mkdir(parents=True, exist_ok=True)
    for i in range(55):
        (base / f"20200101-000000-{i:04d}.jsonl").write_text("{}\n", encoding="utf-8")

    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    assert run_id
    remaining = rj.list_runs(tmp_path)
    assert len(remaining) == rj.MAX_KEPT_RUNS
    assert run_id in remaining  # the current run is never deleted
    assert "20200101-000000-0000.jsonl"[:-6] not in remaining
    assert "20200101-000000-0005" not in remaining
    assert "20200101-000000-0006" in remaining


# ---------------------------------------------------------------------------
# Trap 6: the runs directory is excluded from verification and rollback
# ---------------------------------------------------------------------------


def test_the_runs_directory_is_excluded_from_rollback_snapshots(
    tmp_path: Path,
) -> None:
    from src.core.orchestration.rollback_manager import RollbackManager

    assert ".codingAgent" in RollbackManager._SKIP_SNAPSHOT_DIRS

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    runs = tmp_path / ".codingAgent" / "runs"
    runs.mkdir(parents=True)
    (runs / "20260101-000000-ab12cd.jsonl").write_text("{}\n", encoding="utf-8")

    manager = RollbackManager(str(tmp_path))
    snaps = manager._snapshot_directory_children(tmp_path)
    snapshotted = {s.path.replace("\\", "/") for s in snaps}
    assert "a.py" in snapshotted
    assert "b.py" in snapshotted
    assert not any(p.startswith(".codingAgent") for p in snapshotted)


def test_the_journal_is_not_a_second_source_of_truth(tmp_path: Path) -> None:
    """Trap 7: the journal is a separate trail — writing events does not
    touch the change log, and the change log keeps working beside it."""
    from src.core.orchestration.change_log import (
        begin_change,
        journal_path,
        read_change_log,
        record_change,
        set_change_context,
    )

    orch = _FakeOrch(tmp_path)
    set_change_context(
        orch,
        {"task": "t", "current_step": 1, "current_plan": [], "affected_files": []},
    )
    run_id = rj.begin_run(orch, task="t")
    rj.record_event(orch, "tool_call", tool="bash", decision="allow")
    assert journal_path(tmp_path) is not None
    assert not journal_path(tmp_path).exists()  # journal writes touch nothing

    begin_change(orch, "write_file", {"path": "n.py"}, tmp_path)
    (tmp_path / "n.py").write_text("x = 1\n", newline="")
    entry = record_change(orch, "write_file", {"path": "n.py"}, tmp_path)
    assert entry is not None
    assert len(read_change_log(tmp_path)) == 1  # the change log still works
    # And the journal recorded the same change beside it.
    changes = [
        e for e in rj.read_journal(tmp_path, run_id) if e["event"] == "file_change"
    ]
    assert len(changes) == 1


# ---------------------------------------------------------------------------
# The event table: start, model call, rollback, end
# ---------------------------------------------------------------------------


def test_start_event_carries_the_request_model_and_settings(
    tmp_path: Path,
) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(
        orch, task="refactor the parser", model="prov/mod",
        settings={"role": "operational", "temperature": 0.2},
    )
    start = rj.read_journal(tmp_path, run_id)[0]
    assert start["event"] == "start"
    assert start["task"] == "refactor the parser"
    assert start["model"] == "prov/mod"
    assert start["settings"]["role"] == "operational"
    assert start["ts"]


def test_start_event_records_the_git_revision_when_there_is_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rj, "_git_revision", _REAL_GIT_REVISION)
    git = ["git", "-C", str(tmp_path)]
    subprocess.run(git + ["init", "-q"], check=True, capture_output=True)
    (tmp_path / "seed.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(git + ["add", "."], check=True, capture_output=True)
    subprocess.run(
        git + ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "seed"],
        check=True,
        capture_output=True,
    )
    revision = subprocess.run(
        git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()

    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    start = rj.read_journal(tmp_path, run_id)[0]
    assert start["git_revision"] == revision


def test_model_call_event_carries_step_time_and_tokens(
    tmp_path: Path,
) -> None:
    orch = _FakeOrch(tmp_path)
    orch._lifecycle_clock = _FakeClock(duration_ms=1234.5)
    run_id = rj.begin_run(orch, task="t")
    response = {
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 7,
            "prompt_tokens_details": {"cached_tokens": 40},
        }
    }
    assert rj.record_model_call(orch, turn=1, response=response, model="p/m")
    assert rj.record_model_call(orch, turn=2, response=response)

    events = [e for e in rj.read_journal(tmp_path, run_id) if e["event"] == "model_call"]
    assert len(events) == 2
    first, second = events
    assert first["step"] == 1 and second["step"] == 2  # step numbers
    assert first["turn"] == 1 and second["turn"] == 2
    assert first["duration_ms"] == 1234.5  # time taken, from the clock
    assert first["tokens_read"] == 100  # read ...
    assert first["tokens_reused"] == 40  # ... reused ...
    assert first["tokens_written"] == 7  # ... and written
    assert second.get("duration_ms") is None  # no clock entry for turn 2


def test_tool_call_links_its_model_call(tmp_path: Path) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    rj.record_model_call(orch, turn=1, response={})
    rj.record_tool_call(
        orch, tool="bash", args={"command": "ls"}, decision="allow",
        result_ok=True, tool_call_id="call-1",
    )
    tool_event = [
        e for e in rj.read_journal(tmp_path, run_id) if e["event"] == "tool_call"
    ][0]
    assert tool_event["model_step"] == 1  # the step of its model call
    assert tool_event.get("duration_ms") is None  # none was recorded


def test_rollback_event_records_files_and_reason(tmp_path: Path) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    assert rj.record_rollback(
        orch, files=["a.py", "b.py"], snapshot_id="snap-1",
        ok=False, error="path escapes workspace", reason="step settlement",
    )
    event = rj.read_journal(tmp_path, run_id)[-1]
    assert event["event"] == "rollback_or_commit"
    assert event["kind"] == "rollback"
    assert event["files"] == ["a.py", "b.py"]
    assert event["ok"] is False
    assert "escapes" in event["error"]
    assert event["reason"] == "step settlement"


def test_rollback_through_the_manager_is_journalled(tmp_path: Path) -> None:
    """The ``rollback_or_commit`` event fires on the real path: a step-
    settlement rollback restores the file, and the journal records which
    files were restored and why."""
    from src.core.orchestration.rollback_manager import create_rollback_manager

    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    manager = create_rollback_manager(str(tmp_path))
    manager.snapshot_files([str(tmp_path / "a.py")])
    (tmp_path / "a.py").write_text("x = 2\n", encoding="utf-8")
    result = manager.rollback(reason="step_settlement")
    assert result["ok"] is True
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "x = 1\n"

    events = [
        e for e in rj.read_journal(tmp_path, run_id)
        if e["event"] == "rollback_or_commit"
    ]
    assert len(events) == 1
    assert events[0]["reason"] == "step_settlement"
    assert events[0]["ok"] is True
    assert any("a.py" in str(f) for f in events[0]["files"])


def test_end_run_writes_once_and_a_stopped_run_gets_no_end(
    tmp_path: Path,
) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    assert rj.end_run(orch, "completed", reason="all checks passed")
    assert rj.end_run(orch, "completed") is False  # once only
    events = [e for e in rj.read_journal(tmp_path, run_id) if e["event"] == "end"]
    assert len(events) == 1
    assert events[0]["outcome"] == "completed"
    assert events[0]["reason"] == "all checks passed"

    # No active run: end is a no-op, not an error.
    assert rj.end_run(_FakeOrch(tmp_path), "completed") is False


# ---------------------------------------------------------------------------
# Reading: the CLI's helpers and corrupt input
# ---------------------------------------------------------------------------


def test_read_journal_skips_corrupt_lines_and_missing_runs(
    tmp_path: Path,
) -> None:
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="t")
    rj.record_event(orch, "note", detail="ok")
    path = _journal_file(tmp_path, run_id)
    lines = path.read_text(encoding="utf-8").splitlines()
    lines.insert(1, "{not json at all")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    entries = rj.read_journal(tmp_path, run_id)
    assert [e["event"] for e in entries] == ["start", "note"]
    assert rj.read_journal(tmp_path, "no-such-run") == []
    assert rj.read_journal(tmp_path / "empty-workdir") == []


def test_latest_run_id_and_list_runs(tmp_path: Path) -> None:
    assert rj.latest_run_id(tmp_path) is None
    assert rj.list_runs(tmp_path) == []

    orch = _FakeOrch(tmp_path)
    first = rj.begin_run(orch, task="one")
    second = rj.begin_run(orch, task="two")
    assert rj.latest_run_id(tmp_path) == second
    assert rj.list_runs(tmp_path) == sorted([first, second])
    assert rj.read_journal(tmp_path)[0]["task"] == "two"  # default: newest


# ---------------------------------------------------------------------------
# Wiring through the real pipeline (the changed-area checks)
# ---------------------------------------------------------------------------


def test_execute_tool_refusal_reaches_the_journal(tmp_path: Path) -> None:
    """The read-before-write guard refuses a write to an unread file; the
    refusal reason must land in the journal through ``execute_tool``."""
    from src.core.orchestration.tool_execution_pipeline import execute_tool_impl

    orch = _FakeOrch(tmp_path)
    orch._session_read_files = set()
    orch._session_modified_files = set()
    (tmp_path / "scratch.py").write_text("x = 1\n", encoding="utf-8")
    run_id = rj.begin_run(orch, task="write scratch.py")

    result = execute_tool_impl(
        orch, {"name": "write_file", "arguments": {"path": "scratch.py"}}
    )
    assert result.get("ok") is False
    refusals = [
        e for e in rj.read_journal(tmp_path, run_id)
        if e.get("decision") == "refused"
    ]
    assert len(refusals) == 1
    assert "must read" in refusals[0].get("reason", "")


def test_a_cancelled_tool_call_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool call in flight when the run is cancelled must appear in the
    journal as cancelled — the evidence of what was happening when the
    run stopped."""
    from unittest.mock import MagicMock, patch

    from src.core.orchestration import tool_execution_pipeline as tep

    orch = _FakeOrch(tmp_path)
    orch.tool_registry = MagicMock()
    orch.tool_registry.get = MagicMock(
        return_value={
            "fn": lambda **kw: {"ok": True},
            "side_effects": [],
            "description": "test",
        }
    )
    orch._get_tool_timeout = MagicMock(return_value=30)
    orch._normalize_args = MagicMock(return_value={})
    orch._normalize_tool_result = lambda r: r if isinstance(r, dict) else {"result": r}
    orch._append_execution_trace = MagicMock()
    orch._sync_session_state = MagicMock()
    orch.cost_tracker = MagicMock()
    orch.session_store = MagicMock()
    orch.rollback_manager = MagicMock()
    orch._step_snapshot_id = None
    orch._current_snapshot_id = None
    orch.plan_mode = None
    orch._plan_mode_approved = None
    orch.current_role = None
    orch.explore_mode = False
    orch._tool_executor = None
    orch._usage_buffer = {}
    orch._dry_run = False
    orch._dry_run_log = []

    run_id = rj.begin_run(orch, task="t")
    monkeypatch.setattr(tep, "is_current_tool_cancelled", lambda: True)
    with (
        patch.object(tep, "get_tool_contract", return_value=None),
        patch.object(tep, "PERMISSION_REQUIRED_TOOLS", set()),
        patch.object(tep, "WRITE_TOOLS_REQUIRING_READ", set()),
    ):
        result = tep.execute_tool_impl(orch, {"name": "my_tool", "arguments": {}})

    assert result.get("cancelled") is True
    events = [
        e for e in rj.read_journal(tmp_path, run_id) if e["event"] == "tool_call"
    ]
    assert len(events) == 1
    assert events[0]["error"] == "cancelled before dispatch"
    assert events[0]["result_ok"] is False


def test_run_inline_check_records_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The in-loop verification of a successful write is journalled with
    its result and what blocked (the card's verification event)."""
    from src.core.orchestration.graph.nodes.in_loop_verification import (
        run_inline_check,
    )

    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="write a module")
    target = tmp_path / "mod.py"
    target.write_text("def f():\n    pass\n", encoding="utf-8")

    record = run_inline_check(
        "write_file",
        {"path": "mod.py"},
        {"status": "ok", "ok": True},
        str(tmp_path),
        None,
        orchestrator=orch,
    )
    if record is not None:  # a syntax check ran
        events = [
            e for e in rj.read_journal(tmp_path, run_id)
            if e["event"] == "verification"
        ]
        assert len(events) == 1
        assert events[0]["status"] in ("passed", "failed")

    # Without an orchestrator: the check still runs, the journal stays quiet.
    other = tmp_path / "other"
    other.mkdir()
    (other / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")
    quiet = _FakeOrch(other)
    quiet_run = rj.begin_run(quiet, task="t2")
    run_inline_check(
        "write_file", {"path": "mod.py"}, {"status": "ok"}, str(other), None
    )
    assert [e["event"] for e in rj.read_journal(other, quiet_run)] == ["start"]


def test_record_model_call_survives_a_broken_response() -> None:
    """A response without a usage block must not break the journal."""
    orch = _FakeOrch(Path("."))
    orch.working_dir = ""  # no journal possible; the call must still be safe
    assert rj.record_model_call(orch, turn=1, response=None) is False
    assert rj.record_model_call(orch, turn=1, response={"usage": "garbage"}) is False


# ---------------------------------------------------------------------------
# Part B: `codingagent trace [RUN]`
# ---------------------------------------------------------------------------


def _step_events(out: str) -> list:
    """The event column of every step line, in order."""
    return [
        line[21:39].strip()
        for line in out.splitlines()
        if line.startswith("2")  # timestamped step lines start with the year
    ]


def _journal_with(tmp_path: Path) -> str:
    """A small finished run: start, an allowed call, a change, end."""
    orch = _FakeOrch(tmp_path)
    run_id = rj.begin_run(orch, task="work")
    rj.record_tool_call(
        orch, tool="read_file", args={"path": "b.py"}, decision="allow",
        result_ok=True, tool_call_id="c1",
    )
    rj.record_file_change(
        orch,
        {"path": "a.py", "change": "modified", "digest_before": "d1",
         "digest_after": "d2", "tool": "write_file"},
        tool_call_id="c1",
    )
    rj.end_run(orch, "completed", reason="all good")
    return run_id


def test_trace_prints_the_steps_in_order(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from src.cli.arg_parser import parse_args
    from src.cli.trace_cmd import run_trace

    run_id = _journal_with(tmp_path)
    args = parse_args(["trace", "--workdir", str(tmp_path)])
    assert run_trace(args) == 0

    out = capsys.readouterr().out
    assert _step_events(out) == ["start", "tool_call", "file_change", "end"]
    assert run_id in out
    assert "a.py" in out and "b.py" in out
    assert "completed" in out


def test_trace_file_filter_shows_only_what_touched_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from src.cli.arg_parser import parse_args
    from src.cli.trace_cmd import run_trace

    _journal_with(tmp_path)
    args = parse_args(["trace", "--file", "a.py", "--workdir", str(tmp_path)])
    assert run_trace(args) == 0

    out = capsys.readouterr().out
    assert _step_events(out) == ["file_change"]
    assert "b.py" not in out


def test_trace_failed_filter_shows_only_what_failed_or_was_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from src.cli.arg_parser import parse_args
    from src.cli.trace_cmd import run_trace

    orch = _FakeOrch(tmp_path)
    rj.begin_run(orch, task="work")
    rj.record_tool_call(
        orch, tool="read_file", args={"path": "ok.py"}, decision="allow",
        result_ok=True, tool_call_id="c1",
    )
    rj.record_tool_call(
        orch, tool="write_file", args={"path": "bad.py"}, decision="refused",
        reason="never read it", result_ok=False, tool_call_id="c2",
    )
    rj.record_verification(
        orch,
        {"tool": "pytest", "status": "failed", "checked": ["bad.py"],
         "failures": ["test_x"]},
    )
    rj.end_run(orch, "completed", reason="done")

    args = parse_args(["trace", "--failed", "--workdir", str(tmp_path)])
    assert run_trace(args) == 0

    out = capsys.readouterr().out
    assert _step_events(out) == ["tool_call", "verification"]
    assert "never read it" in out
    assert "ok.py" not in out


def test_trace_json_is_for_scripts(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    import json

    from src.cli.arg_parser import parse_args
    from src.cli.trace_cmd import run_trace

    run_id = _journal_with(tmp_path)
    args = parse_args(["trace", "--json", "--workdir", str(tmp_path)])
    assert run_trace(args) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["run"] == run_id
    assert payload["stopped"] is False
    assert [e["event"] for e in payload["entries"]] == [
        "start", "tool_call", "file_change", "end",
    ]


def test_trace_marks_a_stopped_run(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from src.cli.arg_parser import parse_args
    from src.cli.trace_cmd import run_trace

    orch = _FakeOrch(tmp_path)
    rj.begin_run(orch, task="work")
    rj.record_tool_call(
        orch, tool="bash", args={"command": "ls"}, decision="allow",
        result_ok=True, tool_call_id="c1",
    )
    # The run is killed here: no end event.

    args = parse_args(["trace", "--workdir", str(tmp_path)])
    assert run_trace(args) == 0
    out = capsys.readouterr().out
    assert "(stopped: no end event)" in out


def test_trace_without_a_journal_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from src.cli.arg_parser import parse_args
    from src.cli.trace_cmd import run_trace

    args = parse_args(["trace", "--workdir", str(tmp_path)])
    assert run_trace(args) == 1
    assert "No runs recorded" in capsys.readouterr().err

    run_id = _journal_with(tmp_path)
    args = parse_args(["trace", "20200101-000000-zz9999", "--workdir", str(tmp_path)])
    assert run_trace(args) == 1
    err = capsys.readouterr().err
    assert "No journal for run" in err
    assert run_id in err  # the hint lists the runs that do exist

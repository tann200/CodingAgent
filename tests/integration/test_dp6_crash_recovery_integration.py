"""DP-6a integration tests: crash/restart durability across edit, check, commit, rollback,
failed rollback recovery, stale evidence rejection, and private mode.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.memory.sqlite_session_store import SqliteSessionStore
from src.core.orchestration.durable_step_state import (
    inspect_session_recovery,
    persist_step_mutation,
    persist_verification_evidence,
)
from src.core.orchestration.graph.nodes.finalize_node import finalize_node
from src.core.orchestration.graph.validation_authority import get_or_create_debt_tracker
from src.core.orchestration.orchestrator import Orchestrator
from tests.integration.mocks.deterministic_adapter import DeterministicAdapter

SECRET = "sk-9876543210zyxwvutsrqponmlkjihgfe"


def _make_orch(tmp_path: Path, session_id: str, *, private: bool = False) -> Orchestrator:
    adapter = DeterministicAdapter(scenarios={})
    orch = Orchestrator(
        adapter=adapter,
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
        private=private,
    )
    orch.session_id = session_id
    return orch


def test_crash_before_edit_leaves_open_disposition(tmp_path: Path) -> None:
    orch = _make_orch(tmp_path, "crash-before-edit")
    try:
        step_id = orch.begin_step_transaction()
        assert step_id
    finally:
        # Simulate abrupt process exit without editing or settling
        orch.close()

    reopened = SqliteSessionStore(workdir=str(tmp_path))
    try:
        rec = inspect_session_recovery(reopened, "crash-before-edit", tmp_path)
        assert rec["has_unsettled_work"] is True
        assert rec["requires_manual_recovery"] is False
        assert len(rec["unresolved_steps"]) == 1
        assert rec["unresolved_steps"][0]["step_id"] == step_id
        assert rec["unresolved_steps"][0]["status"] == "open"
        assert rec["unresolved_steps"][0]["modified_files"] == []
        assert rec["valid_evidence"] == []
        assert rec["valid_receipt"] is None
    finally:
        reopened.close()


def test_crash_after_edit_before_check_records_revision_and_rejects_missing_evidence(
    tmp_path: Path,
) -> None:
    target = tmp_path / "app.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")

    orch = _make_orch(tmp_path, "crash-after-edit")
    try:
        step_id = orch.begin_step_transaction()
        assert orch.execute_tool({"name": "read_file", "arguments": {"path": "app.py"}})["ok"]
        res = orch.execute_tool(
            {
                "name": "edit_file_atomic",
                "arguments": {
                    "path": "app.py",
                    "old_string": "VALUE = 1",
                    "new_string": "VALUE = 2",
                },
            }
        )
        assert res["ok"] is True
        debt = get_or_create_debt_tracker(orch)
        debt.record_mutation()
        orch._session_modified_files.add("app.py")
        persist_step_mutation(
            orch, tool_name="edit_file_atomic", paths=["app.py"], revision=debt.revision
        )
    finally:
        # Crash before verification or settlement
        orch.close()

    reopened = SqliteSessionStore(workdir=str(tmp_path))
    try:
        rec = inspect_session_recovery(reopened, "crash-after-edit", tmp_path)
        assert rec["has_unsettled_work"] is True
        assert rec["latest_revision"] == 1
        assert rec["unresolved_steps"][0]["step_id"] == step_id
        assert rec["unresolved_steps"][0]["status"] == "edited"
        assert rec["unresolved_steps"][0]["modified_files"] == ["app.py"]
        assert rec["valid_evidence"] == []
        assert rec["valid_receipt"] is None
        revisions = reopened.list_action_revisions("crash-after-edit", step_id=step_id)
        assert len(revisions) == 1
        assert revisions[0]["action_type"] == "mutation"
        assert revisions[0]["tool_name"] == "edit_file_atomic"
    finally:
        reopened.close()


def test_crash_after_check_before_commit_keeps_unsettled_and_rejects_stale_evidence_after_disk_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # AU-13/SEC23-H1: evidence persistence only counts sandbox_enforced claims on a
    # host that actually enforces FS/network isolation; simulate an enforcing host so
    # this test keeps exercising the crash-recovery/staleness behavior it was written for.
    import src.tools.sandbox as sandbox_mod

    monkeypatch.setattr(sandbox_mod, "sandbox_enforces_fs_and_network", lambda: True)

    target = tmp_path / "calc.py"
    target.write_text("X = 1\n", encoding="utf-8")

    orch = _make_orch(tmp_path, "crash-after-check")
    try:
        step_id = orch.begin_step_transaction()
        assert orch.execute_tool({"name": "read_file", "arguments": {"path": "calc.py"}})["ok"]
        assert orch.execute_tool(
            {
                "name": "edit_file_atomic",
                "arguments": {"path": "calc.py", "old_string": "X = 1", "new_string": "X = 2"},
            }
        )["ok"]
        debt = get_or_create_debt_tracker(orch)
        debt.record_mutation()
        orch._session_modified_files.add("calc.py")
        persist_step_mutation(
            orch, tool_name="edit_file_atomic", paths=["calc.py"], revision=debt.revision
        )
        persist_verification_evidence(
            orch,
            {"session_id": "crash-after-check", "working_dir": str(tmp_path), "modified_files": ["calc.py"]},
            results={
                "tests": {
                    "status": "ok",
                    "ok": True,
                    "returncode": 0,
                    "sandbox_enforced": True,
                    "command": "pytest -q",
                }
            },
            verification_passed=True,
            settlement="verified",
        )
    finally:
        # Crash right after check passed, before commit_step_transaction runs
        orch.close()

    reopened = SqliteSessionStore(workdir=str(tmp_path))
    try:
        # Immediately after restart (unchanged disk): snapshot is still unsettled ('verified'),
        # and evidence matches current disk fingerprint.
        rec = inspect_session_recovery(reopened, "crash-after-check", tmp_path)
        assert rec["has_unsettled_work"] is True
        assert rec["unresolved_steps"][0]["step_id"] == step_id
        assert rec["unresolved_steps"][0]["status"] == "verified"
        assert len(rec["valid_evidence"]) == 1
        assert rec["valid_evidence"][0]["check_name"] == "tests"

        # Now an external edit modifies calc.py on disk -> prior check evidence MUST be rejected as stale!
        target.write_text("X = 999\n", encoding="utf-8")
        rec_after_edit = inspect_session_recovery(reopened, "crash-after-check", tmp_path)
        assert rec_after_edit["valid_evidence"] == []
        assert rec_after_edit["valid_receipt"] is None
    finally:
        reopened.close()


@pytest.mark.asyncio
async def test_commit_and_rollback_and_failed_rollback_survive_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODINGAGENT_ON_FAILURE", "undo")  # the strict mode; "keep" is the default (FA26-63)
    # 1. Clean commit through finalize_node
    f1 = tmp_path / "committed.py"
    f1.write_text("A = 1\n", encoding="utf-8")
    orch_c = _make_orch(tmp_path, "sess-commit")
    try:
        step_c = orch_c.begin_step_transaction()
        assert orch_c.execute_tool({"name": "read_file", "arguments": {"path": "committed.py"}})["ok"]
        assert orch_c.execute_tool(
            {
                "name": "edit_file_atomic",
                "arguments": {"path": "committed.py", "old_string": "A = 1", "new_string": "A = 2"},
            }
        )["ok"]
        out = await finalize_node(
            {
                "session_id": "sess-commit",
                "working_dir": str(tmp_path),
                "modified_files": ["committed.py"],
                "verification_passed": True,
                "run": {"status": "completed", "outcome": "complete"},
            },
            {"configurable": {"orchestrator": orch_c}},
        )
        assert out["quality_report"]["settlement"] == "commit_requested"
    finally:
        orch_c.close()

    reopened = SqliteSessionStore(workdir=str(tmp_path))
    try:
        rec = inspect_session_recovery(reopened, "sess-commit", tmp_path)
        assert rec["has_unsettled_work"] is False
        assert reopened.get_step_disposition(step_c)["status"] == "committed"
    finally:
        reopened.close()

    # 2. Clean rollback through finalize_node
    f2 = tmp_path / "rolled.py"
    f2.write_text("B = 1\n", encoding="utf-8")
    orch_r = _make_orch(tmp_path, "sess-rollback")
    try:
        step_r = orch_r.begin_step_transaction()
        assert orch_r.execute_tool({"name": "read_file", "arguments": {"path": "rolled.py"}})["ok"]
        assert orch_r.execute_tool(
            {
                "name": "edit_file_atomic",
                "arguments": {"path": "rolled.py", "old_string": "B = 1", "new_string": "B = 2"},
            }
        )["ok"]
        out = await finalize_node(
            {
                "session_id": "sess-rollback",
                "working_dir": str(tmp_path),
                "modified_files": ["rolled.py"],
                "verification_passed": False,
                "run": {"status": "failed", "outcome": "failed"},
            },
            {"configurable": {"orchestrator": orch_r}},
        )
        assert out["quality_report"]["settlement"] == "rolled_back"
        assert f2.read_text(encoding="utf-8") == "B = 1\n"
    finally:
        orch_r.close()

    reopened2 = SqliteSessionStore(workdir=str(tmp_path))
    try:
        rec2 = inspect_session_recovery(reopened2, "sess-rollback", tmp_path)
        assert rec2["has_unsettled_work"] is False
        assert rec2["requires_manual_recovery"] is False
        assert reopened2.get_step_disposition(step_r)["status"] == "rolled_back"
    finally:
        reopened2.close()

    # 3. Failed rollback retains open snapshot, redacted residuals, and error across restart
    f3 = tmp_path / "residual.py"
    f3.write_text("C = 1\n", encoding="utf-8")
    orch_f = _make_orch(tmp_path, "sess-rb-fail")
    try:
        step_f = orch_f.begin_step_transaction()
        assert orch_f.execute_tool({"name": "read_file", "arguments": {"path": "residual.py"}})["ok"]
        assert orch_f.execute_tool(
            {
                "name": "edit_file_atomic",
                "arguments": {"path": "residual.py", "old_string": "C = 1", "new_string": "C = 2"},
            }
        )["ok"]
        monkeypatch.setattr(
            orch_f.rollback_manager,
            "rollback",
            lambda _sid: {"ok": False, "failed_files": ["residual.py", f"dir/{SECRET}.txt"]},
        )
        out = await finalize_node(
            {
                "session_id": "sess-rb-fail",
                "working_dir": str(tmp_path),
                "modified_files": ["residual.py"],
                "verification_passed": False,
                "run": {"status": "cancelled", "outcome": "cancelled"},
            },
            {"configurable": {"orchestrator": orch_f}},
        )
        assert out["quality_report"]["settlement"] == "rollback_failed"
        assert out["run"]["status"] == "failed"
    finally:
        orch_f.close()

    reopened3 = SqliteSessionStore(workdir=str(tmp_path))
    try:
        rec3 = inspect_session_recovery(reopened3, "sess-rb-fail", tmp_path)
        assert rec3["has_unsettled_work"] is True
        assert rec3["requires_manual_recovery"] is True
        assert len(rec3["failed_recoveries"]) == 1
        failed = rec3["failed_recoveries"][0]
        assert failed["step_id"] == step_f
        assert failed["snapshot_id"] == step_f
        assert failed["status"] == "rollback_failed"
        assert "residual.py" in failed["residual_files"]
        assert SECRET not in str(failed)
        assert reopened3.get_errors("sess-rb-fail")
    finally:
        reopened3.close()


@pytest.mark.asyncio
async def test_private_mode_orchestrator_creates_no_sqlite_or_context_disk_record(
    tmp_path: Path,
) -> None:
    target = tmp_path / "priv.py"
    target.write_text("P = 1\n", encoding="utf-8")

    orch = _make_orch(tmp_path, "sess-private", private=True)
    try:
        step_id = orch.begin_step_transaction()
        assert orch.execute_tool({"name": "read_file", "arguments": {"path": "priv.py"}})["ok"]
        assert orch.execute_tool(
            {
                "name": "edit_file_atomic",
                "arguments": {"path": "priv.py", "old_string": "P = 1", "new_string": "P = 2"},
            }
        )["ok"]
        debt = get_or_create_debt_tracker(orch)
        debt.record_mutation()
        orch._session_modified_files.add("priv.py")
        persist_step_mutation(orch, tool_name="edit_file_atomic", paths=["priv.py"], revision=debt.revision)
        out = await finalize_node(
            {
                "session_id": "sess-private",
                "working_dir": str(tmp_path),
                "modified_files": ["priv.py"],
                "verification_passed": True,
                "run": {"status": "completed", "outcome": "complete"},
            },
            {"configurable": {"orchestrator": orch}},
        )
        assert out["quality_report"]["settlement"] == "commit_requested"
        # In-memory store tracked the committed disposition
        assert orch.session_store.get_step_disposition(step_id)["status"] == "committed"
    finally:
        orch.close()

    # No SQLite database, snapshot dir, timings, or execution trace created on disk
    assert not list(tmp_path.rglob("*.db"))
    assert not list(tmp_path.rglob("*.sqlite*"))
    assert not (tmp_path / ".codingAgent" / "snapshots").exists()
    assert not (tmp_path / ".codingAgent" / "timings.json").exists()
    assert not (tmp_path / ".codingAgent" / "execution_trace.json").exists()


@pytest.mark.parametrize("fail_rollback", [False, True])
@pytest.mark.asyncio
async def test_run_agent_once_verifier_crash_persists_settlement_and_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_rollback: bool
) -> None:
    from src.core.orchestration.graph.builder import get_compiled_graph_for_orchestrator

    target = tmp_path / "service.py"
    target.write_text("RATE = 1\n", encoding="utf-8")
    adapter = DeterministicAdapter(
        scenarios={
            "edit": [
                "```yaml\nname: read_file\narguments:\n  path: service.py\n```",
                "```yaml\nname: edit_file_atomic\narguments:\n  path: service.py\n"
                "  old_string: RATE = 1\n  new_string: RATE = 2\n```",
                "Updated RATE.",
            ]
        }
    )
    adapter.set_scenario("edit")

    async def scripted(messages, model=None, provider=None, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    async def crash_verify(state, config):
        raise RuntimeError("simulated crash during verify")

    monkeypatch.setattr("src.core.orchestration.graph.nodes.frontier_loop_node.call_model", scripted)
    monkeypatch.setattr("src.core.inference.llm_manager.call_model", scripted)

    sid = f"dp6-e2e-{'rb-fail' if fail_rollback else 'rb-ok'}"
    orch = Orchestrator(
        adapter=adapter, working_dir=str(tmp_path), allow_external_working_dir=True
    )
    orch.session_id = sid
    runner = get_compiled_graph_for_orchestrator(orch)
    monkeypatch.setitem(runner._node_fns, "verify", crash_verify)
    if fail_rollback:
        monkeypatch.setattr(
            orch.rollback_manager,
            "rollback",
            lambda _snap: {"ok": False, "failed_files": ["service.py"]},
        )
    try:
        res = orch.run_agent_once(
            None, [{"role": "user", "content": "Change RATE to 2 in service.py"}], {}
        )
        assert res["status"] == "failed"
    finally:
        orch.close()

    reopened = SqliteSessionStore(workdir=str(tmp_path))
    try:
        rec = inspect_session_recovery(reopened, sid, tmp_path)
        assert rec["latest_revision"] >= 1
        latest_receipt = reopened.get_latest_receipt(sid)
        assert latest_receipt is not None
        if fail_rollback:
            assert rec["requires_manual_recovery"] is True
            assert rec["failed_recoveries"][0]["residual_files"] == ["service.py"]
            assert latest_receipt["receipt"]["outcome"] == "recovery-required"
            assert reopened.get_errors(sid)
        else:
            assert rec["has_unsettled_work"] is False
            assert rec["requires_manual_recovery"] is False
            assert latest_receipt["receipt"]["outcome"] == "blocked"
    finally:
        reopened.close()

"""DP-6 cross-process crash child: performs work up to one crash boundary, then
dies via os._exit(137) with no cleanup, so the parent test can verify SQLite
WAL recovery, stale-receipt rejection, residual state, and private-mode
silence in a genuinely separate OS process. Not collected by pytest.
"""

# ruff: noqa: E402

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import src.tools.sandbox as sandbox_mod
from src.core.orchestration.durable_step_state import (
    persist_step_mutation,
    persist_verification_evidence,
)
from src.core.orchestration.graph.nodes.finalize_node import finalize_node
from src.core.orchestration.graph.validation_authority import get_or_create_debt_tracker
from src.core.orchestration.orchestrator import Orchestrator
from tests.integration.mocks.deterministic_adapter import DeterministicAdapter

SECRET = "sk-9876543210zyxwvutsrqponmlkjihgfe"


def _make_orch(workdir: str, session_id: str, *, private: bool) -> Orchestrator:
    orch = Orchestrator(
        adapter=DeterministicAdapter(scenarios={}),
        working_dir=workdir,
        allow_external_working_dir=True,
        private=private,
    )
    orch.session_id = session_id
    return orch


def _seed(orch: Orchestrator, filename: str, content: str) -> None:
    (Path(orch.working_dir) / filename).write_text(content + "\n", encoding="utf-8")


def _edit(orch: Orchestrator, filename: str, old: str, new: str) -> None:
    assert orch.execute_tool({"name": "read_file", "arguments": {"path": filename}})["ok"]
    res = orch.execute_tool(
        {
            "name": "edit_file_atomic",
            "arguments": {"path": filename, "old_string": old, "new_string": new},
        }
    )
    assert res["ok"] is True
    debt = get_or_create_debt_tracker(orch)
    debt.record_mutation()
    orch._session_modified_files.add(filename)
    persist_step_mutation(
        orch, tool_name="edit_file_atomic", paths=[filename], revision=debt.revision
    )


def _before_edit(orch: Orchestrator, session_id: str, workdir: str) -> None:
    step_id = orch.begin_step_transaction()
    print(f"step_id={step_id}", flush=True)


def _after_edit(orch: Orchestrator, session_id: str, workdir: str) -> None:
    _seed(orch, "app.py", "VALUE = 1")
    step_id = orch.begin_step_transaction()
    _edit(orch, "app.py", "VALUE = 1", "VALUE = 2")
    print(f"step_id={step_id}", flush=True)


def _after_check(orch: Orchestrator, session_id: str, workdir: str) -> None:
    _seed(orch, "calc.py", "X = 1")
    step_id = orch.begin_step_transaction()
    _edit(orch, "calc.py", "X = 1", "X = 2")
    # AU-13/SEC23-H1: evidence persistence only counts sandbox_enforced claims on a
    # host that actually enforces FS/network isolation; simulate an enforcing host for
    # this child's persist call so crash-recovery behavior is unchanged.
    with mock.patch.object(sandbox_mod, "sandbox_enforces_fs_and_network", lambda: True):
        persist_verification_evidence(
            orch,
            {"session_id": session_id, "working_dir": workdir, "modified_files": ["calc.py"]},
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
    print(f"step_id={step_id}", flush=True)


def _finalize(
    orch: Orchestrator,
    session_id: str,
    workdir: str,
    filename: str,
    verification_passed: bool,
    run: dict,
) -> dict:
    return asyncio.run(
        finalize_node(
            {
                "session_id": session_id,
                "working_dir": workdir,
                "modified_files": [filename],
                "verification_passed": verification_passed,
                "run": run,
            },
            {"configurable": {"orchestrator": orch}},
        )
    )


def _commit(orch: Orchestrator, session_id: str, workdir: str) -> None:
    _seed(orch, "committed.py", "A = 1")
    step_id = orch.begin_step_transaction()
    _edit(orch, "committed.py", "A = 1", "A = 2")
    out = _finalize(
        orch,
        session_id,
        workdir,
        "committed.py",
        True,
        {"status": "completed", "outcome": "complete"},
    )
    assert out["quality_report"]["settlement"] == "commit_requested"
    print(f"step_id={step_id}", flush=True)


def _rollback(orch: Orchestrator, session_id: str, workdir: str) -> None:
    _seed(orch, "rolled.py", "B = 1")
    step_id = orch.begin_step_transaction()
    _edit(orch, "rolled.py", "B = 1", "B = 2")
    out = _finalize(
        orch,
        session_id,
        workdir,
        "rolled.py",
        False,
        {"status": "failed", "outcome": "failed"},
    )
    assert out["quality_report"]["settlement"] == "rolled_back"
    print(f"step_id={step_id}", flush=True)


def _rollback_failed(orch: Orchestrator, session_id: str, workdir: str) -> None:
    _seed(orch, "residual.py", "C = 1")
    step_id = orch.begin_step_transaction()
    _edit(orch, "residual.py", "C = 1", "C = 2")
    # FA26-21: the chokepoint passes a ``reason`` keyword; accept it.
    orch.rollback_manager.rollback = lambda _sid, **_kw: {
        "ok": False,
        "failed_files": ["residual.py", f"dir/{SECRET}.txt"],
    }
    out = _finalize(
        orch,
        session_id,
        workdir,
        "residual.py",
        False,
        {"status": "cancelled", "outcome": "cancelled"},
    )
    assert out["quality_report"]["settlement"] == "rollback_failed"
    assert out["run"]["status"] == "failed"
    print(f"step_id={step_id}", flush=True)


def _private(orch: Orchestrator, session_id: str, workdir: str) -> None:
    _seed(orch, "priv.py", "P = 1")
    step_id = orch.begin_step_transaction()
    _edit(orch, "priv.py", "P = 1", "P = 2")
    out = _finalize(
        orch,
        session_id,
        workdir,
        "priv.py",
        True,
        {"status": "completed", "outcome": "complete"},
    )
    assert out["quality_report"]["settlement"] == "commit_requested"
    assert orch.session_store.get_step_disposition(step_id)["status"] == "committed"
    print(f"step_id={step_id}", flush=True)


BOUNDARIES = {
    "before_edit": _before_edit,
    "after_edit": _after_edit,
    "after_check": _after_check,
    "commit": _commit,
    "rollback": _rollback,
    "rollback_failed": _rollback_failed,
    "private": _private,
}


def main() -> None:
    boundary = sys.argv[1]
    workdir = sys.argv[2]
    session_id = sys.argv[3]
    private = len(sys.argv) > 4 and sys.argv[4] == "private"
    orch = _make_orch(workdir, session_id, private=private)
    BOUNDARIES[boundary](orch, session_id, workdir)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(137)


if __name__ == "__main__":
    main()

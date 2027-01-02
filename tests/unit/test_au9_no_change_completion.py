"""AU-9 — no-change completion classification (F-1, E2E 2026-12-23).

The F-1 replay: a ticket whose acceptance criteria are already met by
existing artifacts.  The model reads the artifacts, runs the verify
commands, checks the step (``manage_todo``) and declares done with zero
file changes.  On the 2026-12-22 tree that run settled
``status=failed`` / receipt ``outcome=blocked`` / ``settlement=rolled_back``:
the contract rejected the already-satisfied declaration
(``unverified_mutation_missing`` — the last tool call was a shell command,
so the O-C4 evidence check failed), the nudges ran out, the exit settled
failed, and finalize rolled back the open snapshot — while the driver's
artifact-based judgment correctly marked the ticket done.  The child's
rc/receipt misreported.

The card: a no-change run that verified existing artifacts settles
``completed`` with evidence — the classification is fixed upstream (the
contract accepts, the exit and the receipt then report honestly), and
fail-closed is never weakened: a deliverable that was never created still
rejects, a text-only answer still rejects, unpaid debt still blocks, and
the driver's artifact-based judgment stays regardless.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from src.core.orchestration.graph.completion_contract import (
    evaluate_completion_contract,
)
from src.core.orchestration.graph.nodes.frontier_completion import (
    handle_no_tool_completion,
)
from src.core.orchestration.graph.nodes.frontier_exit import finalize_frontier_exit
from src.core.orchestration.inference_loop_responses import _derive_run_status
from src.core.orchestration.task_receipt import build_task_receipt, classify_terminal_outcome

#: A realistic ticket-loop prompt (the driver's build_ticket_prompt shape):
#: the description names the deliverables with creation verbs, the criteria
#: and the verification commands follow, and the rules mandate the step check.
TICKET_TASK = "\n".join(
    line
    for line in [
        "[TICKET-LOOP] Unattended run — one ticket, no user available.",
        "GOAL: a stdlib-only fib CLI with pytest coverage.",
        "",
        "TICKET T-002 (step 2 of 3, attempt 2 of 3):",
        "  Create fib.py implementing fib(n) iteratively; add test_fib.py with pytest coverage.",
        "Acceptance criteria (all must hold before you mark done):",
        "  - python -m pytest -q passes",
        "  - python fib.py 10 prints 0 1 1 2 3 5 8 13 21 34",
        "Verification commands (pre-approved exact match — run these to prove completion):",
        "  - `python -m pytest -q`",
        "Deliverables: fib.py, test_fib.py",
        "",
        "Rules:",
        "- Stay inside the working directory; never widen approvals or sandboxing.",
        "- Mark this step done with manage_todo(action=\"check\", step_id=1) only",
        "  after every verification command succeeded.",
        "- End with a short note for the next run: what changed, and the names and decisions",
        "  it has to know.",
    ]
    if line != ""
)

ALREADY_DONE = (
    "Already done: fib.py and test_fib.py exist, and both verification "
    "commands pass against them."
)


class _FakeOrchestrator:
    def __init__(self, workdir: Path) -> None:
        self.working_dir = str(workdir)
        self._session_modified_files: set = set()
        self._incomplete_nudge_retries = 0
        self.event_bus = None
        self.plan_mode = None


def _workspace_with_artifacts(tmp_path: Path) -> _FakeOrchestrator:
    """The F-1 workspace: the deliverables already exist, nothing changes."""
    (tmp_path / "fib.py").write_text(
        "def fib(n):\n    a, b = 0, 1\n    for _ in range(n):\n        a, b = b, a + b\n    return a\n",
        encoding="utf-8",
    )
    (tmp_path / "test_fib.py").write_text(
        "from fib import fib\n\n\ndef test_fib():\n    assert fib(10) == 55\n",
        encoding="utf-8",
    )
    return _FakeOrchestrator(tmp_path)


_UNSET = object()


def _contract(
    tmp_path: Path,
    *,
    task: str = TICKET_TASK,
    content: str = ALREADY_DONE,
    tool_calls: int = 6,
    last_result: Optional[Dict[str, Any]] = None,
    last_tool: Optional[str] = "bash",
    mutating: int = 1,
    modified: Optional[list] = None,
    working_dir: Any = _UNSET,
    debt: Optional[list] = None,
):
    return evaluate_completion_contract(
        task=task,
        content_text=content,
        tool_calls_count=tool_calls,
        modified_files=modified if modified is not None else [],
        last_result=last_result if last_result is not None else {"ok": True, "returncode": 0},
        last_tool_name=last_tool,
        mutating_tool_calls_count=mutating,
        working_dir=str(tmp_path) if working_dir is _UNSET else working_dir,
        unpaid_validation_debt=debt,
    )


# ---------------------------------------------------------------------------
# The contract accepts the already-satisfied declaration (the F-1 red)
# ---------------------------------------------------------------------------


def test_an_already_satisfied_declaration_is_accepted_with_evidence(tmp_path: Path) -> None:
    """The F-1 shape: zero changes, the last tool call was a shell command
    (the verification ran after the step check), the deliverables exist."""
    _workspace_with_artifacts(tmp_path)
    verdict = _contract(tmp_path)
    assert verdict.is_complete is True
    assert verdict.evidence is not None
    assert verdict.evidence.get("already_satisfied_by_existing_artifacts") == [
        "fib.py",
        "test_fib.py",
    ]


def test_the_step_check_shape_records_the_existing_artifacts_too(tmp_path: Path) -> None:
    """The other natural order (verification first, the step check last)
    already passed the O-C4 evidence check; it must carry the same
    evidence — a zero-change settlement says why it settled."""
    _workspace_with_artifacts(tmp_path)
    verdict = _contract(
        tmp_path,
        last_result={"ok": True},
        last_tool="manage_todo",
    )
    assert verdict.is_complete is True
    assert verdict.evidence is not None
    assert verdict.evidence.get("already_satisfied_by_existing_artifacts") == [
        "fib.py",
        "test_fib.py",
    ]


# ---------------------------------------------------------------------------
# The entry point: the declaration settles, and the evidence rides with it
# ---------------------------------------------------------------------------


def test_the_entry_point_accepts_the_already_done_declaration(tmp_path: Path) -> None:
    orch = _workspace_with_artifacts(tmp_path)
    result = handle_no_tool_completion(
        task=TICKET_TASK,
        content_text=ALREADY_DONE,
        turns_taken=6,
        tool_call_count=6,
        state={"modified_files": []},
        orchestrator=orch,
        last_result={"ok": True, "returncode": 0},
        last_tool_name="bash",
        mutating_tool_calls_count=1,
        turns_remaining=10,
        history=[],
    )
    assert result["ok"] is True
    assert result["_completion_detected"] is True
    evidence = result.get("completion_evidence") or {}
    assert evidence.get("already_satisfied_by_existing_artifacts") == [
        "fib.py",
        "test_fib.py",
    ]


# ---------------------------------------------------------------------------
# Fail-closed: what still rejects (the never-weakened half)
# ---------------------------------------------------------------------------


def test_a_missing_deliverable_is_still_rejected(tmp_path: Path) -> None:
    """test_fib.py was never created: the already-done claim cannot stand,
    and the rejection still names the missing file."""
    _workspace_with_artifacts(tmp_path)
    (tmp_path / "test_fib.py").unlink()
    verdict = _contract(tmp_path)
    assert verdict.is_complete is False
    assert verdict.error_code == "unverified_mutation_missing"
    assert "test_fib.py" in (verdict.failure_reason or "")


def test_a_task_without_named_deliverables_is_still_rejected(tmp_path: Path) -> None:
    """No named file to point at: the zero-change claim has no evidence."""
    verdict = _contract(
        tmp_path,
        task="edit calc.py to fix the add function",
        content="Already done: the add function is correct.",
    )
    assert verdict.is_complete is False
    assert verdict.error_code == "unverified_mutation_missing"


def test_no_working_dir_is_still_rejected(tmp_path: Path) -> None:
    """Without a workspace the existence claim cannot be checked."""
    verdict = _contract(tmp_path, working_dir=None)
    assert verdict.is_complete is False
    assert verdict.error_code == "unverified_mutation_missing"


def test_a_text_only_answer_is_still_rejected(tmp_path: Path) -> None:
    _workspace_with_artifacts(tmp_path)
    verdict = _contract(tmp_path, tool_calls=0, last_result=None, last_tool=None, mutating=0)
    assert verdict.is_complete is False
    assert verdict.error_code == "unverified_text_only_completion"


def test_unpaid_debt_still_blocks_an_already_satisfied_run(tmp_path: Path) -> None:
    """The acceptance falls through the remaining checks — an unpaid
    red->green debt still rejects the completion."""
    _workspace_with_artifacts(tmp_path)
    verdict = _contract(tmp_path, debt=["python -m pytest -q"])
    assert verdict.is_complete is False
    assert verdict.error_code == "unpaid_red_green_validation_debt"


# ---------------------------------------------------------------------------
# The honest settlement: exit, status and receipt (the card's acceptance)
# ---------------------------------------------------------------------------


def _accepted_verdict(tmp_path: Path) -> Dict[str, Any]:
    orch = _workspace_with_artifacts(tmp_path)
    return handle_no_tool_completion(
        task=TICKET_TASK,
        content_text=ALREADY_DONE,
        turns_taken=6,
        tool_call_count=6,
        state={"modified_files": []},
        orchestrator=orch,
        last_result={"ok": True, "returncode": 0},
        last_tool_name="bash",
        mutating_tool_calls_count=1,
        turns_remaining=10,
        history=[],
    )


def test_the_exit_classifies_it_completed(tmp_path: Path) -> None:
    accepted = _accepted_verdict(tmp_path)
    result = finalize_frontier_exit(
        state={"modified_files": [], "errors": []},
        orchestrator=None,
        history=[],
        tool_call_count=6,
        last_result=accepted,
        last_tool_name="bash",
        errors=[],
        turns_taken=4,
        inline_verifications=None,
        replan_required=None,
    )
    assert result["run"]["status"] == "completed"
    assert result["run"]["outcome"] == "complete"
    status, error_text, _, _ = _derive_run_status(result)
    assert status == "completed"
    assert error_text is None


def test_the_receipt_reports_success_with_the_existing_artifacts(tmp_path: Path) -> None:
    accepted = _accepted_verdict(tmp_path)
    result = {
        "ok": True,
        "status": "completed",
        "last_result": accepted,
    }
    final_state = {
        "run": {"status": "completed", "outcome": "complete"},
        "modified_files": [],
        "errors": [],
        "last_result": accepted,
    }
    assert classify_terminal_outcome(result, final_state=final_state) == "success"
    receipt = build_task_receipt(result=result, final_state=final_state)
    assert receipt["outcome"] == "success"
    checks = [item.get("check") for item in receipt.get("evidence") or []]
    assert "existing_artifacts" in checks
    details = next(
        item["details"] for item in receipt["evidence"] if item["check"] == "existing_artifacts"
    )
    assert "fib.py" in details

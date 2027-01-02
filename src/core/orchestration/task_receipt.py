"""Monotonic task-lifecycle clocks, terminal receipt, and wait-reduction helpers (Deliverable 4).

Provides:
- :class:`TaskLifecycleClock`: in-memory monotonic ``time.perf_counter()``
  timings for model calls, last edit, verification, settlement, result flush,
  and shutdown. Never writes files to disk (safe for ``--private`` runs).
- :func:`classify_terminal_outcome`: single fail-closed classifier shared by
  CLI and Textual runs returning ``"success" | "blocked" | "cancelled" | "recovery-required"``.
- :func:`build_task_receipt`: bounded, secret-redacted terminal receipt with
  files, exact checks on final revision, tests not run, settlement, expandable
  evidence, monotonic timings, a ``run_seq`` guard against stale late events,
  (S4) the test notes of a run with changed source, and (S7) a line when the
  user turned the security review off for the project.
- :func:`format_lifecycle_status_line`: single status line (phase, elapsed,
  last progress, action) usable without color.
- :func:`await_with_cancel`: races an in-flight LLM coroutine against
  ``cancel_event`` and timeout so stalled providers remain immediately
  cancellable by keyboard.
- :func:`can_fast_exit_after_verified_pass`: detects when a mutating task has
  already passed verification on its final revision with zero unpaid debt so
  the frontier loop skips an unnecessary summary-only model turn.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Dict, List, Literal, Mapping, Optional

from src.core.orchestration.graph.untried_conditions import is_own_note
from src.core.security.redaction import redact_secrets

TerminalOutcome = Literal["success", "blocked", "cancelled", "recovery-required", "bug-found"]

_CANCEL_FLAGS = ("cancelled", "canceled", "aborted", "interrupted")
_CANCEL_STATUSES = frozenset(_CANCEL_FLAGS)
_SUCCESS_STATUSES = frozenset({"complete", "completed", "ok", "success"})
_VERIFICATION_TOOL_NAMES = frozenset(
    {
        "run_tests",
        "run_js_tests",
        "run_cargo_test",
        "run_go_test",
    }
)


class TaskCancelledError(asyncio.CancelledError):
    """Raised when ``cancel_event`` fires while waiting on a stalled provider."""


async def await_with_cancel(
    coro: Awaitable[Any],
    *,
    timeout: Optional[float],  # noqa: ASYNC109 -- keyword-only per-call timeout is this module's contract
    cancel_event: Any = None,
    poll_interval: float = 0.025,
) -> Any:
    """Await *coro* with timeout while interrupting promptly on *cancel_event*.

    If *cancel_event* is already set or becomes set while *coro* is stalled,
    cancels the underlying task immediately and raises :class:`TaskCancelledError`.
    """

    def _is_cancelled() -> bool:
        try:
            return bool(
                cancel_event is not None
                and hasattr(cancel_event, "is_set")
                and cancel_event.is_set() is True
            )
        except Exception:
            return False

    if _is_cancelled():
        # Close unawaited coroutine cleanly to avoid RuntimeWarning.
        close_fn = getattr(coro, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass
        raise TaskCancelledError("Cancelled before model call")

    if cancel_event is None or not hasattr(cancel_event, "is_set"):
        return await asyncio.wait_for(coro, timeout=timeout)

    call_task = asyncio.ensure_future(coro)

    async def _watch_cancel() -> None:
        while not _is_cancelled():  # noqa: ASYNC110 -- cancel_event is a cross-thread threading.Event we do not own; an asyncio.Event bridge would require setter-side changes and break duck-typed test doubles
            await asyncio.sleep(poll_interval)

    cancel_task = asyncio.create_task(_watch_cancel())
    try:
        done, pending = await asyncio.wait(
            {call_task, cancel_task},
            timeout=timeout,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if not done:
            call_task.cancel()
            cancel_task.cancel()
            try:
                await call_task
            except BaseException:
                pass
            raise asyncio.TimeoutError()
        if cancel_task in done and call_task not in done:
            call_task.cancel()
            try:
                await call_task
            except BaseException:
                pass
            raise TaskCancelledError("Cancelled during model call")
        cancel_task.cancel()
        try:
            await cancel_task
        except BaseException:
            pass
        return call_task.result()
    finally:
        for t in (call_task, cancel_task):
            if not t.done():
                t.cancel()


async def run_timed_model_call(
    coro: Awaitable[Any],
    *,
    orchestrator: Any,
    turn: int,
    timeout: Optional[float],  # noqa: ASYNC109 -- keyword-only per-call timeout is this module's contract
) -> Any:
    """Await a model call with monotonic clock instrumentation and cancellation."""
    raw_clock = getattr(orchestrator, "_lifecycle_clock", None) if orchestrator is not None else None
    clock = raw_clock if isinstance(raw_clock, TaskLifecycleClock) else None
    if clock is not None:
        clock.mark_model_call_start(turn)
    try:
        return await await_with_cancel(
            coro,
            timeout=timeout,
            cancel_event=getattr(orchestrator, "cancel_event", None) if orchestrator is not None else None,
        )
    finally:
        if clock is not None:
            clock.mark_model_call_end(turn)


@dataclass
class TaskLifecycleClock:
    """In-memory monotonic phase clock for one agent run (zero disk I/O)."""

    task_id: str = ""
    run_seq: int = 0
    started_at: float = field(default_factory=time.perf_counter)
    phase: str = "starting"
    last_progress: str = "starting"
    model_calls: List[Dict[str, float]] = field(default_factory=list)
    _model_call_start: Optional[float] = None
    last_edit_at: Optional[float] = None
    verification_start: Optional[float] = None
    verification_end: Optional[float] = None
    settlement_start: Optional[float] = None
    settlement_end: Optional[float] = None
    result_flush_start: Optional[float] = None
    result_flush_end: Optional[float] = None
    shutdown_start: Optional[float] = None
    shutdown_end: Optional[float] = None

    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self.started_at) * 1000.0, 2)

    def set_phase(self, phase: str, last_progress: Optional[str] = None) -> None:
        self.phase = phase
        if last_progress:
            self.last_progress = redact_secrets(str(last_progress))[:120]

    def mark_model_call_start(self, turn: int) -> None:
        self._model_call_start = time.perf_counter()
        self.set_phase("model_call", f"turn {turn} model call")

    def mark_model_call_end(self, turn: int) -> None:
        now = time.perf_counter()
        start = self._model_call_start if self._model_call_start is not None else now
        self._model_call_start = None
        self.model_calls.append(
            {
                "turn": float(turn),
                "start_ms": round((start - self.started_at) * 1000.0, 2),
                "end_ms": round((now - self.started_at) * 1000.0, 2),
                "duration_ms": round((now - start) * 1000.0, 2),
            }
        )

    def mark_edit(self, path: str = "") -> None:
        self.last_edit_at = time.perf_counter()
        label = f"edited {path}" if path else "edited file"
        self.set_phase("tool", label)

    def mark_verification_start(self) -> None:
        self.verification_start = time.perf_counter()
        self.set_phase("verifying", "running verification checks")

    def mark_verification_end(self, passed: Optional[bool] = None) -> None:
        self.verification_end = time.perf_counter()
        if passed is True:
            self.last_progress = "verification passed"
        elif passed is False:
            self.last_progress = "verification failed"

    def mark_settlement_start(self) -> None:
        self.settlement_start = time.perf_counter()
        self.set_phase("settling", "settling workspace changes")

    def mark_settlement_end(self, settlement: str = "") -> None:
        self.settlement_end = time.perf_counter()
        if settlement:
            self.last_progress = f"settlement: {settlement}"

    def mark_result_flush_start(self) -> None:
        self.result_flush_start = time.perf_counter()

    def mark_result_flush_end(self) -> None:
        self.result_flush_end = time.perf_counter()

    def mark_shutdown_start(self) -> None:
        self.shutdown_start = time.perf_counter()

    def mark_shutdown_end(self) -> None:
        self.shutdown_end = time.perf_counter()

    def to_timings_dict(self) -> Dict[str, Any]:
        now = time.perf_counter()
        end_ref = self.shutdown_end or self.result_flush_end or now

        def _dur(start: Optional[float], end: Optional[float]) -> Optional[float]:
            if start is None or end is None:
                return None
            return round(max(0.0, (end - start) * 1000.0), 2)

        model_total_ms = round(
            sum(c.get("duration_ms", 0.0) for c in self.model_calls), 2
        )
        last_edit_offset_ms = (
            round((self.last_edit_at - self.started_at) * 1000.0, 2)
            if self.last_edit_at is not None
            else None
        )
        flush_ref = self.result_flush_end or self.shutdown_end or now
        last_edit_to_flush_ms = (
            round(max(0.0, (flush_ref - self.last_edit_at) * 1000.0), 2)
            if self.last_edit_at is not None
            else None
        )
        return {
            "total_ms": round(max(0.0, (end_ref - self.started_at) * 1000.0), 2),
            "model_call_count": len(self.model_calls),
            "model_calls_ms": model_total_ms,
            "model_calls": list(self.model_calls),
            "last_edit_offset_ms": last_edit_offset_ms,
            "last_edit_to_flush_ms": last_edit_to_flush_ms,
            "verification_ms": _dur(self.verification_start, self.verification_end),
            "settlement_ms": _dur(self.settlement_start, self.settlement_end),
            "result_flush_ms": _dur(self.result_flush_start, self.result_flush_end),
            "shutdown_ms": _dur(self.shutdown_start, self.shutdown_end),
        }


def _verified_bug_report(result: Mapping[str, Any], state: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    """The verified bug report of this run (Q4), or None.

    The settlement records it after the claim check: a test that existed
    before the run or follows from the task fails with the unchanged product.
    A marker without a number and a file path is no report.
    """
    for source in (state, result):
        raw = source.get("bug_report")
        if isinstance(raw, Mapping) and isinstance(raw.get("number"), int) and str(raw.get("path") or "").strip():
            return raw
    return None


def action_hint_for_phase(phase: str, outcome: str = "") -> str:
    """Return one concise operator action hint for the live status line."""
    if outcome == "recovery-required":
        return "Inspect residual files before continuing"
    if outcome == "cancelled":
        return "Cancelled — ready"
    if outcome == "blocked":
        return "Review receipt and retry"
    if outcome == "bug-found":
        return "Repair the reported bug"
    if outcome == "success":
        return "Ready"
    norm = (phase or "").strip().lower()
    if norm == "awaiting_approval":
        return "Allow or Deny (Esc to cancel)"
    if norm in ("model_call", "thinking", "tool", "verifying", "starting"):
        return "Esc to cancel"
    if norm == "settling":
        return "Finishing settlement…"
    return "Ready"


def format_lifecycle_status_line(
    *,
    phase: str,
    elapsed_ms: float = 0.0,
    last_progress: str = "",
    action: str = "",
) -> str:
    """Render one concise, plain-text lifecycle status line (no reliance on color)."""
    secs = max(0.0, float(elapsed_ms) / 1000.0)
    act = action or action_hint_for_phase(phase)
    prog = redact_secrets(str(last_progress or "—"))[:80]
    return f"Phase: {phase or 'idle'} | {secs:.1f}s | Last: {prog} | Action: {act}"


def classify_terminal_outcome(
    result: Mapping[str, Any],
    *,
    quality_report: Optional[Mapping[str, Any]] = None,
    final_state: Optional[Mapping[str, Any]] = None,
) -> TerminalOutcome:
    """Classify a run result into ``success|blocked|cancelled|recovery-required|bug-found``.

    Fail-closed invariants:
    - Rollback failure or residual files -> ``"recovery-required"`` (never success).
    - Cancellation flag/status -> ``"cancelled"`` (unless rollback failed).
    - Stale tests, unpaid validation debt, missing required checks on modified
      files, unconfirmed settlement, or explicit failure -> ``"blocked"``.
    - A verified bug report (Q4) -> ``"bug-found"``: a result, not a failure.
      It excuses the red test that proves the bug and nothing else.
    """
    if not isinstance(result, Mapping):
        return "blocked"

    raw_qr = (
        quality_report
        if isinstance(quality_report, Mapping)
        else result.get("quality_report")
    )
    qr: Mapping[str, Any] = raw_qr if isinstance(raw_qr, Mapping) else {}
    state: Mapping[str, Any] = final_state if isinstance(final_state, Mapping) else {}

    errors = list(result.get("errors") or state.get("errors") or [])
    err_str = str(result.get("error") or "")
    settlement = str(
        qr.get("settlement")
        or (state.get("verification") or {}).get("settlement")
        or ""
    ).strip()
    residual = list(
        state.get("settlement_residual_files")
        or (
            (qr.get("residual_files") or {}).get("paths")
            if isinstance(qr.get("residual_files"), Mapping)
            else []
        )
        or []
    )

    # 1. Rollback failure ALWAYS demands explicit recovery — never success or plain cancel.
    if (
        settlement == "rollback_failed"
        or "settlement_rollback_failed" in errors
        or "settlement_rollback_failed" in err_str
        or bool(residual)
    ):
        return "recovery-required"

    # 2. Explicit cancellation
    status = str(result.get("status") or "").strip().lower()
    run_status = str((state.get("run") or {}).get("status") or "").strip().lower()
    run_outcome = str((state.get("run") or {}).get("outcome") or "").strip().lower()
    if (
        any(result.get(flag) for flag in _CANCEL_FLAGS)
        or status in _CANCEL_STATUSES
        or run_status in _CANCEL_STATUSES
        or run_outcome in _CANCEL_STATUSES
        or (
            isinstance(state.get("verification_result"), Mapping)
            and state["verification_result"].get("cancelled") is True
        )
    ):
        return "cancelled"

    # 3. Explicit failures / errors / blocked states
    if result.get("ok") is False or bool(err_str) or bool(errors):
        return "blocked"
    # A verified bug report is a result, not a failure (Q4): the red test
    # that proves the bug no longer blocks the run.  It excuses that red
    # family only — the explicit failures above, the unconfirmed settlement,
    # the stale tests and the missing checks below still do.
    bug = _verified_bug_report(result, state)
    if bug is None:
        if status and status not in _SUCCESS_STATUSES:
            return "blocked"
        if run_status and run_status not in _SUCCESS_STATUSES:
            return "blocked"

    # 4. Verification / stale-test / missing-check / unconfirmed-settlement fail-closed checks
    if bug is None and state.get("verification_passed") is False:
        return "blocked"
    if settlement in ("rollback_unconfirmed", "commit_unconfirmed", "deferred"):
        return "blocked"

    ver_cov = str(qr.get("verification") or "").strip().lower()
    debt = str(qr.get("validation_debt") or "").strip().lower()
    mod_count = int(qr.get("modified_file_count") or 0)
    if not mod_count:
        mod_files = state.get("modified_files") or result.get("modified_files") or []
        if isinstance(mod_files, (list, tuple, set)):
            mod_count = len(mod_files)
    raw_checks = qr.get("checks")
    checks_map: Mapping[str, Any] = raw_checks if isinstance(raw_checks, Mapping) else {}

    if bug is None:
        if debt in ("outstanding", "unavailable"):
            return "blocked"
        if ver_cov in ("failed", "interrupted"):
            return "blocked"
        if any(str(v).lower() in ("failed", "error") for v in checks_map.values()):
            return "blocked"

    # Stale tests check: if explicit revision tracking shows proven_revision < edit_revision
    edit_rev = state.get("edit_revision")
    verified_rev = state.get("verified_revision")
    if (
        isinstance(edit_rev, int)
        and edit_rev > 0
        and (not isinstance(verified_rev, int) or verified_rev < edit_rev)
    ):
        return "blocked"

    # Missing checks on modified files when verification is enabled
    use_verification = state.get("use_verification", True)
    if mod_count > 0 and use_verification is not False:
        if ver_cov == "not_run":
            return "blocked"
        if ver_cov == "partial":
            check_vals = [str(v).lower() for v in checks_map.values()]
            if not (
                any(v == "passed" for v in check_vals)
                and all(v in ("passed", "skipped") for v in check_vals)
            ):
                return "blocked"
        if qr and not checks_map and ver_cov not in ("skipped", "disabled", "passed"):
            return "blocked"

    if bug is not None:
        return "bug-found"
    if status in _SUCCESS_STATUSES or (not status and result.get("ok") is True):
        return "success"
    return "blocked"


def build_task_receipt(
    *,
    result: Mapping[str, Any],
    final_state: Optional[Mapping[str, Any]] = None,
    clock: Optional[TaskLifecycleClock] = None,
    task_id: str = "",
    run_seq: int = 0,
    orchestrator: Optional[Any] = None,
) -> Dict[str, Any]:
    """Assemble the single authoritative terminal receipt for CLI and TUI.

    With an *orchestrator*, a run with changed source also gets its test notes
    (S4): the file is written under ``.codingAgent/test-notes/`` and a short
    part of it rides in the receipt under ``test_notes``.
    """
    state: Mapping[str, Any] = final_state if isinstance(final_state, Mapping) else {}
    raw_qr = result.get("quality_report") if isinstance(result.get("quality_report"), Mapping) else state.get("quality_report")
    qr: Mapping[str, Any] = raw_qr if isinstance(raw_qr, Mapping) else {}
    outcome = classify_terminal_outcome(result, quality_report=qr, final_state=state)

    raw_files: set[str] = set()
    for src_key in ("modified_files", "_session_modified_files"):
        vals = state.get(src_key) or result.get(src_key) or []
        if isinstance(vals, (list, tuple, set)):
            for p in vals:
                if isinstance(p, str) and p.strip() and not is_own_note(p):
                    raw_files.add(redact_secrets(p)[:300])
    files = sorted(raw_files)

    raw_checks = qr.get("checks")
    checks_map: Mapping[str, Any] = raw_checks if isinstance(raw_checks, Mapping) else {}
    checks_passed = sorted(
        k for k, v in checks_map.items() if str(v).lower() == "passed"
    )
    checks_failed = sorted(
        k for k, v in checks_map.items() if str(v).lower() in ("failed", "error")
    )
    tests_not_run = sorted(
        k for k, v in checks_map.items() if str(v).lower() in ("skipped", "unknown")
    )
    if files and not checks_passed and not checks_failed and "tests" not in tests_not_run:
        if state.get("use_verification", True) is not False and str(qr.get("verification") or "") != "passed":
            tests_not_run.append("tests")

    settlement = str(
        qr.get("settlement")
        or (state.get("verification") or {}).get("settlement")
        or "no_open_snapshot"
    )
    residual_files: List[str] = []
    if settlement == "rollback_failed":
        raw_res_entry = qr.get("residual_files")
        raw_res = state.get("settlement_residual_files") or (
            raw_res_entry.get("paths")
            if isinstance(raw_res_entry, Mapping)
            else []
        )
        if isinstance(raw_res, (list, tuple, set)):
            residual_files = [redact_secrets(str(p))[:300] for p in list(raw_res)[:20]]

    # Build bounded, secret-redacted expandable evidence items
    evidence: List[Dict[str, Any]] = []
    raw_ver_block = state.get("verification")
    ver_block: Mapping[str, Any] = raw_ver_block if isinstance(raw_ver_block, Mapping) else {}
    for item in (ver_block.get("evidence") or [])[:15]:
        if isinstance(item, Mapping):
            evidence.append(
                {
                    "check": str(item.get("check") or ""),
                    "status": str(item.get("status") or ""),
                    "details": redact_secrets(str(item.get("details") or ""))[:400],
                }
            )
    if not evidence and checks_map:
        for k, v in sorted(checks_map.items()):
            evidence.append({"check": str(k), "status": str(v), "details": ""})

    # AU-9 (F-1): a no-change run that settled completed carries the
    # contract's evidence — the artifacts that already satisfied the
    # task.  The receipt says so instead of reading like an empty success.
    if outcome == "success" and not evidence:
        _lr = state.get("last_result")
        _ce = _lr.get("completion_evidence") if isinstance(_lr, Mapping) else None
        _sat = (
            _ce.get("already_satisfied_by_existing_artifacts")
            if isinstance(_ce, Mapping)
            else None
        )
        if isinstance(_sat, (list, tuple)) and _sat:
            evidence.append(
                {
                    "check": "existing_artifacts",
                    "status": "passed",
                    "details": redact_secrets(
                        "Already present before the run: "
                        + ", ".join(str(p) for p in list(_sat)[:15])
                    )[:400],
                }
            )

    reason = ""
    if outcome == "recovery-required":
        reason = "Rollback failed; residual files require manual inspection."
    elif outcome == "cancelled":
        reason = "Cancelled by user."
    elif outcome == "blocked":
        err = result.get("error") or (
            (result.get("errors") or state.get("errors") or [None])[-1]
        )
        if err:
            reason = redact_secrets(str(err))[:300]
        elif checks_failed:
            reason = f"Failed checks: {', '.join(checks_failed)}"
        elif str(qr.get("validation_debt") or "") in ("outstanding", "unavailable"):
            reason = "Unpaid red->green validation debt on final revision."
        elif files and not checks_passed:
            reason = "Required final-revision verification checks were not run."
        else:
            reason = "Completion contract not satisfied."
        # Q4: a bug claim the check refused is said here — the run must say
        # so rather than pass it off as a result.
        claim_note = str(state.get("bug_claim_note") or "")
        if claim_note:
            reason = f"{reason}; {claim_note}"[:400]

    live_clock = clock if isinstance(clock, TaskLifecycleClock) else None
    timings = (
        live_clock.to_timings_dict()
        if live_clock is not None
        else dict(result.get("timings") or {})
        if isinstance(result.get("timings"), Mapping)
        else {}
    )
    resolved_task_id = task_id or (live_clock.task_id if live_clock is not None else "")
    resolved_run_seq = run_seq or (live_clock.run_seq if live_clock is not None else 0)

    parts = [
        f"Outcome: {outcome}",
        f"Files: {len(files)}",
        f"Checks passed: {', '.join(checks_passed) if checks_passed else 'none'}",
        f"Settlement: {settlement}",
    ]
    if tests_not_run:
        parts.append(f"Not run: {', '.join(tests_not_run)}")
    total_ms = timings.get("total_ms")
    if isinstance(total_ms, (int, float)):
        parts.append(f"Total: {float(total_ms) / 1000.0:.2f}s")
    summary_line = " | ".join(parts)

    # S4: the test notes of a run with changed source, and their short part.
    notes_part: Optional[Dict[str, Any]] = None
    if orchestrator is not None:
        try:
            from src.core.security.change_review.test_notes import write_test_notes

            _notes_state: Mapping[str, Any] = final_state if isinstance(final_state, Mapping) else {}
            _notes_task = str(_notes_state.get("task") or _notes_state.get("original_task") or "")
            _notes = write_test_notes(
                orchestrator,
                task=_notes_task,
                history=_notes_state.get("history") or [],
            )
            notes_part = _notes.part if _notes is not None else None
        except Exception:
            notes_part = None

    # S7: when the user turned the security review off, the receipt says so —
    # a file in the project cannot turn it off (the preferences hold it).
    security_note = ""
    if orchestrator is not None:
        try:
            from src.core.security.change_review.profiles import security_state_note

            security_note = security_state_note(str(getattr(orchestrator, "working_dir", "") or "."))
        except Exception:
            security_note = ""

    # S8: the receipt says what the harness assumed about the project's
    # security — which profile counts and where it comes from, or that the
    # project is unclear and the defaults apply.  A headless run asks
    # nothing, so this is its record of the safe setting.
    security_setup = ""
    if orchestrator is not None:
        try:
            from src.core.security.change_review.profiles import profile_assumption_note

            security_setup = profile_assumption_note(str(getattr(orchestrator, "working_dir", "") or "."))
        except Exception:
            security_setup = ""

    # S9: the receipt names the rules the user excepted for this task — the
    # model cannot except a rule, so what was excepted is said here.
    rules_note = ""
    if orchestrator is not None:
        try:
            from src.core.security.change_review.rules import rules_receipt_note

            rules_note = rules_receipt_note(
                str(getattr(orchestrator, "working_dir", "") or "."), str(resolved_task_id)
            )
        except Exception:
            rules_note = ""

    receipt: Dict[str, Any] = {
        "task_id": resolved_task_id,
        "run_seq": int(resolved_run_seq),
        "outcome": outcome,
        "files": files,
        "checks_passed": checks_passed,
        "checks_failed": checks_failed,
        "tests_not_run": tests_not_run,
        "settlement": settlement,
        "residual_files": residual_files,
        "reason": reason,
        "timings": timings,
        "evidence": evidence,
        "summary_line": summary_line,
    }
    if notes_part is not None:
        receipt["test_notes"] = notes_part
    bug = _verified_bug_report(result, state)
    if bug is not None:
        receipt["bug_report"] = {"number": bug["number"], "path": str(bug["path"])}
    if security_note:
        receipt["security"] = security_note
    if security_setup:
        receipt["security_setup"] = security_setup
    if rules_note:
        receipt["rules"] = rules_note
    return receipt


def can_fast_exit_after_verified_pass(
    *,
    task: str,
    orchestrator: Any,
    state: Mapping[str, Any],
    batch_tool: Optional[str],
    batch_result: Optional[Mapping[str, Any]],
    mutating_tool_calls_count: int,
    inline_verifications: List[Dict[str, Any]],
    errors: List[str],
) -> bool:
    """Return True when the task just passed final-revision verification and
    satisfies its completion contract without needing a summary-only model turn.
    """
    # Only small models, and only after the project's test tool: a check that the model
    # chose itself (its own script, one test file) says nothing about the whole task,
    # and larger models still have cleanup, more tests or an answer to do (FA26-44).
    if state.get("model_tier") not in ("nano", "compact") or batch_tool not in _VERIFICATION_TOOL_NAMES:
        return False
    if mutating_tool_calls_count <= 0:
        return False
    if not batch_tool or not isinstance(batch_result, Mapping):
        return False
    if batch_result.get("ok") is not True:
        return False
    if any(r.get("status") == "failed" for r in inline_verifications):
        return False
    if errors:
        return False

    # Do not fast-exit mid-plan when explicit multi-step plan items remain.
    current_plan = state.get("current_plan") or []
    current_step = int(state.get("current_step") or 0)
    if isinstance(current_plan, list) and len(current_plan) > 1 and current_step < len(current_plan) - 1:
        return False

    # Must be a passing verification tool.
    raw_inner = batch_result.get("result")
    inner: Mapping[str, Any] = raw_inner if isinstance(raw_inner, Mapping) else batch_result
    status = str(inner.get("status") or "").lower()
    is_passing_check = status in ("ok", "passed", "pass") or inner.get("returncode") == 0
    if not is_passing_check:
        return False

    # Must have zero unpaid red->green validation debt on the current revision.
    if orchestrator is not None:
        try:
            from src.core.orchestration.graph.validation_authority import (
                get_or_create_debt_tracker,
            )

            debt = get_or_create_debt_tracker(orchestrator)
            if debt.unpaid_debt():
                return False
        except Exception:
            return False

    # Verify completion contract (e.g., all explicitly requested named files exist).
    try:
        from src.core.orchestration.graph.completion_contract import (
            evaluate_completion_contract,
        )

        mod_files: set[str] = set()
        if orchestrator and getattr(orchestrator, "_session_modified_files", None):
            mod_files.update(orchestrator._session_modified_files)
        if isinstance(state.get("modified_files"), (list, tuple, set)):
            mod_files.update(state["modified_files"])
        verdict = evaluate_completion_contract(
            task=task,
            content_text="Verification passed.",
            tool_calls_count=mutating_tool_calls_count + 1,
            modified_files=sorted(mod_files),
            last_result=batch_result,
            last_tool_name=batch_tool,
            mutating_tool_calls_count=mutating_tool_calls_count,
            working_dir=str(state.get("working_dir") or getattr(orchestrator, "working_dir", "") or ""),
        )
        if not verdict.is_complete:
            return False
    except Exception:
        return False

    return True

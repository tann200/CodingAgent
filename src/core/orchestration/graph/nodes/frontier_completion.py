"""Loop-completion bookkeeping for the frontier loop (P3.3).

Owns what the frontier loop says about *finishing*:

* :func:`build_exit_result` assembles the node's exit result.
* :func:`plan_completion_patch` records that the run covered its plan.
* :func:`persist_plan_progress` writes that record to the durable plan files.
* SM-6: after the completion contract has passed, a one-off "what else
  does this change affect?" check (:mod:`~src.core.orchestration.graph.nodes.finish_check`,
  experiment, off by default) may ask the model once before the completion
  is accepted.

Terminal status/outcome resolution (:func:`finalize_frontier_exit`) lives in
:mod:`src.core.orchestration.graph.nodes.frontier_exit` (FU23-H2 split).

The frontier loop runs a whole plan as one LLM+tool loop, so — unlike the
legacy ``execution_node`` — it never advances ``current_step`` and never sets a
per-step ``completed`` flag.  That left ``evaluation_node``'s ``plan_completed``
check unsatisfiable on the production tier graphs: ``current_step`` stayed 0 and
no step was ever flagged, so a fully successful run with an N-step plan was
judged "PARTIAL COMPLETION" and reported ``evaluation_result="replan"``.

The loop does have an authoritative completion signal — ``_completion_detected``,
set when the model answers a turn with no tool calls, i.e. it declares the work
finished.  That is the only claim made here: *the loop covered the plan and the
model said it was done*.  It is deliberately not a per-step claim, because the
loop has no per-step checkpoint and inventing one would put a falsehood in the
persisted plan.

Persisting the flag is what makes the memory useful: ``last_plan.json`` then
records that the plan is finished, so the next turn re-plans instead of silently
re-running completed work.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from src.core.orchestration.graph.state import replace_state_list
from src.core.orchestration.graph.validation_authority import get_unpaid_validation_debt

logger = logging.getLogger(__name__)

# Errors that mean "this run did not finish the plan" even when the model
# stopped asking for tools.  ``context_overflow`` and the P3.1 inline-verification
# cap both break the loop after work was abandoned mid-plan.
_INCOMPLETE_ERRORS = frozenset(
    {"context_overflow", "inline_verification_failed", "canceled"}
)


def completion_declared(result: Optional[Mapping[str, Any]]) -> bool:
    """Return True when the loop's last result declares the work finished.

    ``frontier_loop_node`` sets the flag on ``last_result`` when a turn comes
    back with no tool calls, so it is read from there rather than from the exit
    result's top level.
    """
    if not isinstance(result, Mapping):
        return False
    last_result = result.get("last_result")
    if isinstance(last_result, Mapping):
        return last_result.get("_completion_detected") is True
    return result.get("_completion_detected") is True


def plan_completion_patch(
    state: Mapping[str, Any],
    result: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Return the state patch recording that the loop completed its plan.

    Empty when there is no plan, when the loop did not declare completion, or
    when a blocking error / replan / approval suspension means the plan is not
    actually finished.  Requires ``_completion_detected`` rather than inferring
    completion from the absence of errors: a cut-short run has no errors either.
    """
    plan = state.get("current_plan")
    if not isinstance(plan, list) or not plan:
        return {}

    if not completion_declared(result):
        return {}

    errors = state.get("errors") or []
    if isinstance(errors, list) and any(
        str(err) in _INCOMPLETE_ERRORS for err in errors
    ):
        return {}

    # A suspended approval or a pending replan means the plan is deferred, not
    # done.  Both are recorded on the result dict by frontier_loop_node.
    if isinstance(result, Mapping) and (
        result.get("replan_required") or result.get("awaiting_plan_approval")
    ):
        return {}

    logger.info(
        "frontier_completion: plan of %d step(s) completed by the loop", len(plan)
    )
    return {"plan_completed": True}


def build_exit_result(
    *,
    history: Any,
    tool_call_count: int,
    last_result: Optional[Dict[str, Any]],
    last_tool_name: Optional[str],
    errors: Any,
    turns_taken: int,
    inline_verifications: Any,
    replan_required: Optional[str],
    modified_files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Assemble the frontier loop's exit result.

    Extracted verbatim from ``frontier_loop_node`` (P3.3) to keep that node
    inside its size guard.  ``last_result`` is replaced on context overflow
    unless it already records a failure, so a caller never sees "ok" for a run
    that was actually cut off by the context window.
    """
    result: Dict[str, Any] = {
        "history": replace_state_list(history if isinstance(history, list) else list(history or [])),
        "tool_call_count": tool_call_count,
        "last_result": last_result,
        "last_tool_name": last_tool_name,
        "errors": errors,
        "_frontier_loop_turns": turns_taken,
        "awaiting_plan_approval": False,
        "modified_files": modified_files or [],
        "replan_required": replan_required,
        "action_failed": bool(replan_required),
    }
    if inline_verifications:
        failures = [r for r in inline_verifications if r.get("status") == "failed"]
        if failures:
            result["inline_verification_failures"] = failures
    if replan_required:
        result["next_action"] = None
    if "context_overflow" in (errors or []):
        result["_budget_compaction"] = True
        result["_should_distill"] = True
        if last_result is None or last_result.get("ok") is not False:
            result["last_result"] = {
                "ok": False,
                "error": "Context window overflow — compaction triggered",
            }
    return result


def _plan_context_path_fn() -> Any:
    """Return ``agent_context_path``, or None when tools_config is unavailable."""
    try:
        from src.tools.tools_config import agent_context_path

        return agent_context_path
    except Exception:
        return None


def persist_plan_progress(
    orchestrator: Any,
    state: Mapping[str, Any],
) -> bool:
    """Persist plan completion to the durable plan records.

    Writes ``last_plan.json`` (via the shared ``save_last_plan`` helper, so there
    is still exactly one writer for that file) and appends to the append-only
    ``plan_history.jsonl``.  Never raises: losing the progress record must not
    fail the run that already did the work.
    """
    plan = state.get("current_plan")
    if not isinstance(plan, list) or not plan:
        return False

    # Fail closed on a missing working_dir — defaulting to "." would write this
    # run's plan into whatever directory the process happens to be in.
    workdir = getattr(orchestrator, "working_dir", None)
    if not workdir:
        logger.warning(
            "frontier_completion: no working_dir — plan progress not persisted"
        )
        return False

    task = str(state.get("task") or "")
    # current_step is left at the plan length: the plan ran to its end, so the
    # progress index is past-the-end rather than a per-step claim.
    step = len(plan)
    ctx_path_fn = _plan_context_path_fn()

    try:
        from src.core.orchestration.graph.nodes.planning_helpers import (
            append_plan_audit_log,
            get_last_plan_path,
            save_last_plan,
        )

        def _plan_path(workdir_arg: str) -> Path:
            return get_last_plan_path(
                workdir=workdir_arg, agent_context_path_fn=ctx_path_fn
            )

        _kw: Dict[str, Any] = dict(
            workdir=str(workdir),
            plan=plan,
            task=task,
            step=step,
            get_last_plan_path_fn=_plan_path,
            logger=logger,
        )
        # ``extra`` carries the completion flag; the canonical identity keys in
        # save_last_plan always win over it.  save_last_plan reports whether the
        # record landed — a silently-lost progress record would leave the next
        # turn re-running finished work, which is the bug P3.3 closes.
        saved = save_last_plan(extra={"plan_completed": True}, **_kw)  # type: ignore[arg-type]
        append_plan_audit_log(reason="plan_completed", **_kw)  # type: ignore[arg-type]
    except Exception as exc:
        logger.warning("frontier_completion: persist failed (non-fatal): %s", exc)
        return False

    if not saved:
        logger.warning(
            "frontier_completion: completion flag did not reach %s — the next turn "
            "may re-plan completed work",
            workdir,
        )
        return False

    logger.info(
        "frontier_completion: persisted completion of %d-step plan to %s",
        len(plan),
        workdir,
    )
    return True


def handle_no_tool_completion(
    *,
    task: str,
    content_text: Optional[str],
    turns_taken: int,
    tool_call_count: int,
    state: Mapping[str, Any],
    orchestrator: Any,
    last_result: Optional[Mapping[str, Any]] = None,
    last_tool_name: Optional[str] = None,
    mutating_tool_calls_count: int = 0,
    errors: Optional[List[str]] = None,
    may_nudge: bool = False,
    turns_remaining: Optional[int] = None,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate completion contracts when the model returns no tool calls.

    With *may_nudge*, an announced step or an empty answer asks the model to go on.
    *turns_remaining* and *history* feed the SM-6 finish check (experiment,
    off by default); when they are absent the check simply does not fire.
    """
    from src.core.orchestration.graph.unfinished_answer import should_ask_again, unfinished_reason

    reason = unfinished_reason(content_text, tool_call_count) if may_nudge else None
    asked = int(getattr(orchestrator, "_incomplete_nudge_retries", 0) or 0)
    if orchestrator is not None and should_ask_again(reason, asked):
        orchestrator._incomplete_nudge_retries = asked + 1  # reset by the next tool call
        return {"ok": False, "error": "The answer is not finished.", "error_code": reason, "_completion_detected": False}

    from src.core.orchestration.graph.completion_contract import evaluate_completion_contract
    from src.core.security.redaction import redact_secrets

    modified_files: set[str] = set()
    if orchestrator and hasattr(orchestrator, "_session_modified_files") and orchestrator._session_modified_files:
        modified_files.update(orchestrator._session_modified_files)
    _sm1 = state.get("modified_files")
    if isinstance(_sm1, (list, set, tuple)):
        modified_files.update(_sm1)
    _sm2 = state.get("_session_modified_files")
    if isinstance(_sm2, (list, set, tuple)):
        modified_files.update(_sm2)

    effective_last_result = last_result if last_result is not None else state.get("last_result")
    effective_errors = errors if errors is not None else state.get("errors")

    unpaid_debt: List[str] = []
    if orchestrator is not None:
        try:
            unpaid_debt = get_unpaid_validation_debt(orchestrator)
        except Exception as debt_exc:
            logger.warning("validation-debt lookup failed (fail-closed): %s", debt_exc)
            return {"ok": False, "error": "Validation debt state unavailable; cannot verify completion.", "error_code": "validation_debt_unavailable", "_completion_detected": False}

    contract = evaluate_completion_contract(
        task=task,
        content_text=content_text,
        tool_calls_count=tool_call_count,
        modified_files=modified_files,
        current_plan=state.get("current_plan"),
        affected_files=state.get("affected_files"),
        last_result=effective_last_result,
        errors=effective_errors,
        last_tool_name=last_tool_name or state.get("last_tool_name"),
        mutating_tool_calls_count=mutating_tool_calls_count,
        working_dir=str(getattr(orchestrator, "working_dir", "") or "") or None,
        unpaid_validation_debt=unpaid_debt or None,
    )

    if contract.is_complete:
        # SM-3 (on by default): a MUTATING run that reverted everything
        # still "modified" files — the contract checks set membership.
        # Ask once when the change log proves zero net change.  Never
        # raises and never fails the run: a None message means the
        # completion stands.
        zero_message: Optional[str] = None
        try:
            from src.core.orchestration.graph.nodes.zero_net_change import (
                maybe_zero_net_change_nudge,
            )

            zero_message = maybe_zero_net_change_nudge(
                task_type=contract.task_type.value,
                modified_files=modified_files,
                workdir=str(getattr(orchestrator, "working_dir", "") or "") or None,
                orchestrator=orchestrator,
            )
        except Exception as exc:
            logger.debug("zero-net-change check skipped (non-fatal): %s", exc)
            zero_message = None
        if zero_message:
            return {
                "ok": False,
                "error": zero_message,
                "error_code": "zero_net_change_sent",
                "task_type": contract.task_type.value,
                "_completion_detected": False,
            }

        # SM-3 candidate 3 (on by default): a MUTATING completion requires
        # that files changed, but nothing required repository-test evidence.
        # Ask once when the run journal proves none (the scratch-only and
        # no-pytest shapes of the record).  Never raises and never fails the
        # run: a None message means the completion stands.
        repo_message: Optional[str] = None
        try:
            from src.core.orchestration.graph.nodes.repo_test_check import (
                maybe_repo_test_nudge,
            )

            repo_message = maybe_repo_test_nudge(
                task_type=contract.task_type.value,
                workdir=str(getattr(orchestrator, "working_dir", "") or "") or None,
                orchestrator=orchestrator,
            )
        except Exception as exc:
            logger.debug("repo-test check skipped (non-fatal): %s", exc)
            repo_message = None
        if repo_message:
            return {
                "ok": False,
                "error": repo_message,
                "error_code": "repo_test_check_sent",
                "task_type": contract.task_type.value,
                "_completion_detected": False,
            }

        # SM-6 (experiment, off by default): ask once, with facts, before
        # accepting "done".  Never raises and never fails the run: a None
        # message means the completion stands.
        finish_message: Optional[str] = None
        try:
            from src.core.orchestration.graph.nodes.finish_check import (
                maybe_finish_check,
            )

            finish_message = maybe_finish_check(
                task_type=contract.task_type.value,
                modified_files=modified_files,
                workdir=str(getattr(orchestrator, "working_dir", "") or "") or None,
                turns_remaining=turns_remaining,
                orchestrator=orchestrator,
                history=history,
            )
        except Exception as exc:
            logger.debug("finish check skipped (non-fatal): %s", exc)
            finish_message = None
        if finish_message:
            return {
                "ok": False,
                "error": finish_message,
                "error_code": "finish_check_sent",
                "task_type": contract.task_type.value,
                "_completion_detected": False,
            }

        content_preview = redact_secrets((content_text or "")[:200])
        logger.info(
            "frontier_loop_node: no tool calls in turn %d — task complete (type=%s). "
            "Content preview: %r",
            turns_taken,
            contract.task_type.value,
            content_preview,
        )
        result: Dict[str, Any] = {
            "ok": True,
            "completed_without_tool": True,
            "_completion_detected": True,
            "task_type": contract.task_type.value,
        }
        if contract.evidence:
            result["completion_evidence"] = dict(contract.evidence)
        return result

    logger.warning(
        "frontier_loop_node: completion rejected by contract in turn %d: %s (type=%s)",
        turns_taken,
        contract.failure_reason,
        contract.task_type.value,
    )
    return {
        "ok": False,
        "error": contract.failure_reason or "Completion contract unsatisfied",
        "error_code": contract.error_code or "completion_contract_failed",
        "task_type": contract.task_type.value,
        "_completion_detected": False,
    }


_TRANSIENT_CONTRACT_ERRORS = frozenset({
    "unverified_text_only_completion", "unverified_mutation_missing", "inline_verification_failed",
    "empty_response", "unverified_completion", "unpaid_red_green_validation_debt",
    "missing_named_deliverable", "numbered_requirement_unaddressed", "mutation_failed",
    "empty_inspection",
})


def clear_transient_contract_errors(errors: list) -> list:
    """Filter out transient completion contract error codes once completed."""
    return [e for e in errors if e not in _TRANSIENT_CONTRACT_ERRORS]


def build_plan_mode_blocked_exit(
    *,
    tool_name: str,
    tool_args: dict,
    history: list,
    tool_call_count: int,
    last_result: Optional[dict],
    last_tool_name: Optional[str],
    errors: list,
    turns_taken: int,
    state: Mapping[str, Any],
    pending_tool_calls: Optional[list] = None,
    assistant_content: str = "",
) -> dict[str, Any]:
    """Assemble state update when a modifying tool is blocked awaiting approval."""
    from src.core.orchestration.graph.policy import compute_action_digest

    pending_action: Dict[str, Any] = {
        "name": tool_name,
        "arguments": tool_args,
        "summary": f"Execute {tool_name}",
        "digest": compute_action_digest(tool_name, tool_args),
    }
    next_action: Dict[str, Any] = {"name": tool_name, "arguments": tool_args}
    if pending_tool_calls and len(pending_tool_calls) > 1:
        pending_action["pending_tool_calls"] = list(pending_tool_calls)
        next_action["pending_tool_calls"] = list(pending_tool_calls)
    if assistant_content:
        pending_action["assistant_content"] = assistant_content
        next_action["assistant_content"] = assistant_content
    run_state = dict(state.get("run") or {})
    run_state.update({
        "status": "awaiting_approval",
        "outcome": "approval_required",
        "turns": int(run_state.get("turns") or 0) + turns_taken,
        "tool_calls": tool_call_count,
    })
    return {
        "history": replace_state_list(history if isinstance(history, list) else list(history or [])),
        "tool_call_count": tool_call_count,
        "last_result": last_result,
        "last_tool_name": last_tool_name,
        "errors": errors,
        "_frontier_loop_turns": turns_taken,
        "awaiting_plan_approval": True,
        "plan_mode_blocked_tool": tool_name,
        "next_action": next_action,
        "pending_action": pending_action,
        "run": run_state,
    }


_CORE_TOOL_NAMES = frozenset({"read_file", "write_file", "edit_file_atomic", "glob", "grep", "bash"})


def _filter_tools_for_tier(tools_schema: list, model_tier: str) -> list:
    if not tools_schema:
        return tools_schema
    try:
        from src.core.inference.model_tiers import ModelTier, get_tool_limit

        tier = ModelTier(model_tier.lower())
    except (ValueError, AttributeError):
        return tools_schema
    if tier == ModelTier.SMALL:
        return [t for t in tools_schema if t.get("function", {}).get("name") in _CORE_TOOL_NAMES]
    limit = get_tool_limit(tier)
    core = [t for t in tools_schema if t.get("function", {}).get("name") in _CORE_TOOL_NAMES]
    extras = [t for t in tools_schema if t.get("function", {}).get("name") not in _CORE_TOOL_NAMES]
    expanded = list(core)
    remaining = limit - len(core)
    if remaining > 0 and extras:
        expanded.extend(extras[:remaining])
    return expanded


def _is_context_overflow(error_msg: str) -> bool:
    """Return True if the error message indicates a context-window overflow."""
    if not error_msg:
        return False
    import re

    low = error_msg.lower()
    unambiguous = (
        "context_length_exceeded",
        "maximum context length exceeded",
        "context length exceeded",
        "context window exceeded",
        "exceeds context length",
        "exceeds the available context",
        "exceeds the model's maximum",
        "context length limit reached",
        "prompt is too long",
        "input is too long",
        "token limit exceeded",
        "max tokens exceeded",
    )
    if any(p in low for p in unambiguous):
        return True
    if re.search(r"maximum context length is \d+.*(?:requested|resulted|exceed|however)", low):
        return True
    partial_patterns = (
        "maximum context length",
        "context window limit",
        "reduce the length",
        "too many tokens",
    )
    return sum(1 for p in partial_patterns if p in low) >= 2


def _plan_mode_blocks(orchestrator: Any, tool_name: str, tool_args: Optional[dict] = None) -> bool:
    """Return True when plan-mode is active and the tool is blocked pending approval.

    TUI-9: a write that only touches a plan document is not blocked.
    """
    try:
        pm = getattr(orchestrator, "plan_mode", None)
        if pm and getattr(pm, "enabled", False):
            approved = getattr(orchestrator, "_plan_mode_approved", None)
            if approved is not True:
                from src.core.orchestration.plan_mode import (
                    PlanMode,
                    writes_only_plan_document,
                )

                return (
                    tool_name in PlanMode.BLOCKED_TOOLS
                    and not writes_only_plan_document(tool_name, tool_args)
                )
    except Exception:
        pass
    return False


def compute_replan_trigger(*, result: Mapping[str, Any]) -> dict[str, Any]:
    """Compute replan trigger if patch exceeded split thresholds."""
    if result.get("requires_split") is True:
        error_msg = result.get(
            "error", "Patch exceeded 200 lines. Split into multiple targeted functions."
        )
        return {
            "replan_required": error_msg,
            "action_failed": True,
            "next_action": None,
        }
    return {}

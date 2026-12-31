"""Terminal status resolution for the frontier loop exit (FU23-H2).

Owns :func:`finalize_frontier_exit`, the single place where the frontier
loop's exit facts — cancellation, context overflow, LLM error, tool/turn
budget exhaustion, the last tool result, modified files, declared
completion — are resolved into the ``run`` status/outcome pair that the
canonical router, the task receipt, and the headless exit code consume.

Branch-order invariant (FU23-H2): budget exhaustion is resolved *before*
the recovery and modified-files branches.  Re-entering recovery with an
already-exhausted cumulative tool/turn budget is futile — it would burn
recovery attempts before failing anyway — and modified files must not
launder a budget exit into ``verifying -> completed -> exit 0``.  The only
thing that outranks the budget branch is a *declared* completion
(``plan_completed`` / ``completed_without_tool`` / ``_completion_detected``);
if that guard ever fires, the run falls through to the ordinary
verification/completion branches instead of being settled failed.

FA26-28 (idea b): ``turns_out_summary`` carries the last answer without
tools that the node requests when the turns run out.  It is attached
after every branch decision, so it can never change the settled status --
a summary is never a success.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence

from src.core.orchestration.graph.nodes.frontier_completion import (
    build_exit_result,
    completion_declared,
    persist_plan_progress,
    plan_completion_patch,
)
from src.core.orchestration.graph.nodes.frontier_messages import _extract_content_text
from src.core.orchestration.graph.state import replace_state_list
from src.core.orchestration.progress import NO_PROGRESS

logger = logging.getLogger(__name__)


def finalize_frontier_exit(
    *,
    state: Mapping[str, Any],
    orchestrator: Any,
    history: list,
    tool_call_count: int,
    last_result: Optional[Dict[str, Any]],
    last_tool_name: Optional[str],
    errors: Any,
    turns_taken: int,
    inline_verifications: Any,
    replan_required: Optional[str],
    retrieved_snippets: Optional[Any] = None,
    last_tool_args: Optional[Dict[str, Any]] = None,
    verified_file_hashes: Optional[Dict[str, str]] = None,
    cancelled: bool = False,
    budget_exhausted: bool = False,
    llm_error: Optional[str] = None,
    turn_budget_exhausted: bool = False,
    turns_out_summary: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble final exit state for frontier_loop_node."""
    mod_files = set()
    if (
        orchestrator
        and hasattr(orchestrator, "_session_modified_files")
        and orchestrator._session_modified_files
    ):
        mod_files.update(orchestrator._session_modified_files)
    _mod_state = state.get("modified_files")
    if isinstance(_mod_state, (list, set, tuple)):
        mod_files.update(_mod_state)

    result = build_exit_result(
        history=history,
        tool_call_count=tool_call_count,
        last_result=last_result,
        last_tool_name=last_tool_name,
        errors=errors,
        turns_taken=turns_taken,
        inline_verifications=inline_verifications,
        replan_required=replan_required,
        modified_files=sorted(mod_files),
    )
    result["modified_files"] = sorted(mod_files)
    result["quality_handoff"] = None
    if verified_file_hashes:
        merged_hashes = dict(state.get("_verified_file_hashes") or {})
        merged_hashes.update(verified_file_hashes)
        result["_verified_file_hashes"] = merged_hashes
    if state.get("active_role"):
        result["active_role"] = state.get("active_role")
    _progress = plan_completion_patch(state, result)
    if _progress:
        result.update(_progress)
        persist_plan_progress(orchestrator, state)
    if retrieved_snippets:
        result["retrieved_snippets"] = retrieved_snippets

    # Target Action & Run State Contract
    from src.core.orchestration.graph.policy import create_last_action

    run_state = dict(state.get("run") or {})
    prev_turns = int(run_state.get("turns") or 0)
    run_state["turns"] = prev_turns + turns_taken
    run_state["tool_calls"] = tool_call_count

    # FU23-H2 guard: a declared completion outranks budget exhaustion.  Both
    # completion setters in the loop pair ``completed_without_tool`` with
    # ``_completion_detected``, so this check is defence-in-depth; if it ever
    # fires, the budget branch below is skipped and the run falls through to
    # the ordinary verifying/completion branches instead of a false failure.
    _completion_claimed = bool(
        result.get("plan_completed")
        or (last_result and last_result.get("completed_without_tool"))
        or completion_declared(last_result)
    )

    if cancelled:
        run_state["status"], run_state["outcome"] = "cancelled", "cancelled"
    elif "context_overflow" in (errors or []):
        run_state["status"], run_state["outcome"] = "running", "compact"
    elif llm_error:
        run_state["status"], run_state["outcome"] = "failed", "failed"
        if not isinstance(result.get("last_result"), dict) or result["last_result"].get("ok") is not False:
            result["last_result"] = {"ok": False, "error": llm_error}
    elif (budget_exhausted or turn_budget_exhausted) and not _completion_claimed:
        # FU23-H2: settle failed *before* recovery or the modified-files
        # branch.  Recovery re-entry with an exhausted cumulative budget is
        # futile, and modified files must not launder the exit into
        # verifying -> completed -> exit 0.  D2 item 5: the budget message
        # comes first and the last tool error after it — an old error of a
        # tool no longer hides the exhaustion, and neither is lost.
        budget_msg = (
            "Tool budget exhausted before task completion."
            if budget_exhausted
            else "Turn budget exhausted before task completion."
        )
        _prev = result.get("last_result")
        _prev_error = (
            str(_prev.get("error") or "")
            if isinstance(_prev, dict) and _prev.get("ok") is False
            else ""
        )
        result["last_result"] = {
            "ok": False,
            "error": budget_msg + (("\n" + _prev_error) if _prev_error else ""),
        }
        run_state["budget_exhausted"] = True
        run_state["stopped_at"] = (
            f"tool call limit reached ({tool_call_count} calls)" if budget_exhausted
            else f"turn limit reached ({run_state['turns']} turns)"
        )
        run_state["status"], run_state["outcome"] = "failed", "failed"
    elif replan_required or (last_result and last_result.get("ok") is False) or ("inline_verification_failed" in (errors or [])):
        prev_recoveries = int(run_state.get("recoveries") or 0)
        rt_policy = (state.get("runtime") or {}).get("policy") if isinstance(state.get("runtime"), Mapping) else None
        raw_limit = rt_policy.get("recovery_limit") if isinstance(rt_policy, Mapping) else None
        recovery_limit = int(raw_limit) if raw_limit is not None else 2
        if state.get("use_replan") is not False and prev_recoveries < recovery_limit:
            run_state["recoveries"] = prev_recoveries + 1
            run_state["status"], run_state["outcome"] = "recovering", "recover"
            reason = (
                replan_required
                or str((last_result or {}).get("error") or "")
                or "Previous attempt did not satisfy completion or verification checks."
            )
            guidance_hist = list(result.get("history") or [])
            guidance_hist.append({
                "role": "user",
                "content": (
                    f"<recovery_guidance attempt=\"{prev_recoveries + 1}/{recovery_limit}\">\n"
                    f"{reason}\nApply a focused fix using different arguments or smaller targeted edits.\n"
                    "</recovery_guidance>"
                ),
            })
            result["history"] = replace_state_list(guidance_hist)
        else:
            run_state["status"], run_state["outcome"] = "failed", "failed"
            if str(replan_required or "").startswith(NO_PROGRESS):
                run_state["stopped_at"] = "the model repeated the same steps, and they brought nothing new"
    elif mod_files:
        run_state["status"], run_state["outcome"] = "verifying", "verify"
    elif result.get("plan_completed") or (last_result and last_result.get("completed_without_tool")):
        run_state["status"], run_state["outcome"] = "completed", "complete"
    else:
        run_state["status"], run_state["outcome"] = "completed", "complete"

    result["run"] = run_state

    if last_tool_name:
        effective_args = (
            last_tool_args
            if isinstance(last_tool_args, dict)
            else (state.get("planned_action") if isinstance(state.get("planned_action"), dict) else {})
        )
        result["last_action"] = create_last_action(
            name=last_tool_name, arguments=effective_args, result=last_result,
            side_effects=sorted(mod_files) if mod_files else [], modified_files=sorted(mod_files),
        )

    if turns_out_summary:
        # FA26-28: attached after every branch decision -- the summary
        # is words on the exit, never a reason for it.
        result["turns_out_summary"] = turns_out_summary
        result["history"] = replace_state_list(
            [*list(result.get("history") or []), {"role": "assistant", "content": turns_out_summary}])

    return result


def compose_turns_out_messages(
        orchestrator: Any, history: Sequence[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """The digest message that asks for the last answer (FA26-28).

    A digest, not a replay: a partial window of a tool-call history can
    break provider validation (assistant tool_calls whose tool results
    fall outside the window); plain text cannot.
    """
    task = ""
    for message in history or []:
        if message.get("role") == "user" and str(message.get("content") or "").strip():
            task = str(message.get("content")).strip()
            break
    modified = sorted(str(p) for p in (getattr(orchestrator, "_session_modified_files", None) or ()))
    lines = [
        "Your turn budget is exhausted.  Write the final answer now, without any "
        "tool calls: say what was done and what is still open.  Claim nothing "
        "the evidence below does not show.",
    ]
    if task:
        lines.append(f"The task was: {task}")
    lines.append(
        "Files changed during the run: " + (", ".join(modified) if modified else "none recorded") + "."
    )
    lines.append("Recent history, oldest first:")
    for message in list(history or [])[-8:]:
        role = str(message.get("role") or "?")
        text = str(message.get("content") or "")
        if not text:
            names = [
                str((call.get("function") or {}).get("name") or "?")
                for call in (message.get("tool_calls") or []) if isinstance(call, Mapping)
            ]
            text = f"[tool calls: {', '.join(names)}]" if names else ""
        if text:
            lines.append(f"{role}: {text[:160]}")
    return [{"role": "user", "content": "\n".join(lines)}]


async def maybe_turns_out_summary(
        exhausted: bool,
        orchestrator: Any,
        history: list,
        call_model_fn: Callable[..., Awaitable[Any]],
        *,
        provider_name: Optional[str] = None,
        model_name: Optional[str] = None,
) -> Optional[str]:
    """FA26-28 (idea b): when the turns run out, one last answer without
    tools says what was done and what is open.

    Never a success: the caller attaches the text to the budget exit,
    which stands unchanged (see :func:`finalize_frontier_exit`).  A
    failed summary call is swallowed -- the exit is unchanged.
    """
    if not exhausted:
        return None
    try:
        messages = compose_turns_out_messages(orchestrator, history)
        response = await call_model_fn(
            messages=messages, provider=provider_name, model=model_name,
            tools=None, timeout=120,
        )
        return _extract_content_text(response).strip() or None
    except Exception:
        logger.info("turns-out summary failed; the exit is unchanged")
        return None

"""Initial-state and turn-budget helpers for the inference loop."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from src.core.orchestration.graph.policy import (
    create_run_state,
    create_runtime_state,
    normalize_target_tier,
)


def build_graph_state_base(
    *,
    task: str,
    session_id: str,
    working_dir: str,
    system_prompt: str,
    history: Optional[list[dict]] = None,
    verified_reads: Optional[list[Any]] = None,
    errors: Optional[list[Any]] = None,
    current_plan: Optional[list[Any]] = None,
    current_step: int = 0,
    parent_session_id: Optional[str] = None,
    delegation_depth: int = 0,
    override_model: Optional[str] = None,
    current_role: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "task": task,
        "session_id": session_id,
        "working_dir": working_dir,
        "history": list(history or []),
        "system_prompt": system_prompt,
        "rounds": 0,
        "errors": list(errors or []),
        "verified_reads": list(verified_reads or []),
        "next_action": None,
        "current_plan": list(current_plan or []),
        "current_step": current_step,
        "last_result": None,
        "plan_validation": None,
        "verification_result": None,
        "evaluation_result": None,
        "delegations": [],
        "delegation_results": None,
        "parent_session_id": parent_session_id,
        "delegation_depth": delegation_depth,
        "override_model": override_model,
        "current_role": current_role,
    }


def _resolve_initial_runtime(orch: Any) -> tuple[str, str, str]:
    """Resolve provider, model, and target tier for initial state."""
    try:
        from src.core.inference.model_tiers import classify_model
        from src.core.inference.provider_utils import resolve_provider_and_model

        provider, model = resolve_provider_and_model(orch)
        adapter = getattr(orch, "_adapter", None) or getattr(orch, "adapter", None)
        ctx_window = int(getattr(adapter, "context_window", 0) or 0)
        tier_enum = classify_model(model or "", ctx_window)
        tier = normalize_target_tier(tier_enum)
        return str(provider or ""), str(model or ""), tier
    except Exception:
        return "", "", "medium"


def build_initial_state(
    *,
    orch: Any,
    prompt: str,
    full_system_prompt: str,
    cancel_event: Any,
    system_prompt_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the initial graph state for one agent run."""
    role_name = system_prompt_name or getattr(orch, "active_role", None) or "operational"
    provider, model, tier = _resolve_initial_runtime(orch)
    from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy

    rt_policy = resolve_runtime_policy(orch, model=model, provider=provider)
    runtime_state = create_runtime_state(
        tier=rt_policy.target_tier if model else tier,
        provider=provider,
        model=model,
        custom_policy=rt_policy.to_policy_dict(),
    )
    runtime_state["policy_tier"] = rt_policy.policy_tier
    runtime_state["toolset_name"] = rt_policy.toolset_name
    run_state = create_run_state(status="running", outcome="continue")

    from src.core.inference.workflow_selector import (
        WorkflowConfig,
        resolve_workflow_config,
    )
    try:
        wf_cfg = getattr(orch, "workflow_config", None)
        if not isinstance(wf_cfg, WorkflowConfig):
            if hasattr(orch, "get_workflow_config") and callable(orch.get_workflow_config):
                res = orch.get_workflow_config()
                if isinstance(res, WorkflowConfig):
                    wf_cfg = res
                else:
                    wf_cfg = resolve_workflow_config(orch)
            else:
                wf_cfg = resolve_workflow_config(orch)
    except Exception:
        wf_cfg = None

    tool_limit = int(wf_cfg.tool_limit) if wf_cfg else 30
    max_turns_cfg = int(wf_cfg.max_turns) if wf_cfg else 50
    # tool_limit caps the number of tool *schemas* exposed in the prompt (e.g. 10-13
    # for compact local models); max_tool_calls caps total tool *invocations* per run
    # and must not be starved down to the prompt schema count on multi-file tasks.
    explicit_max_calls = getattr(wf_cfg, "max_tool_calls", None) if wf_cfg else None
    max_tool_calls = (
        int(explicit_max_calls)
        if explicit_max_calls is not None
        else max(max_turns_cfg * 2, tool_limit, 30)
    )
    context_limit = int(wf_cfg.context_limit) if wf_cfg else 16384
    use_verification = bool(wf_cfg.use_verification) if wf_cfg else True
    use_replan = bool(wf_cfg.use_replan) if wf_cfg else True
    use_vector_memory = bool(wf_cfg.use_vector_memory) if wf_cfg else False
    wf_type = str(wf_cfg.workflow_type.value) if wf_cfg else "capable_loop"
    thinking_mode = (
        str(getattr(wf_cfg.thinking_mode, "value", wf_cfg.thinking_mode))
        if wf_cfg
        else "off"
    )

    return {
        **build_graph_state_base(
            task=prompt,
            session_id=orch._current_task_id,
            working_dir=str(orch.working_dir),
            system_prompt=full_system_prompt,
            history=orch.msg_mgr.messages,
            verified_reads=list(orch._session_read_files),
            parent_session_id=None,
            delegation_depth=0,
        ),
        "active_role": role_name,
        "deterministic": getattr(orch, "deterministic", False),
        "cancel_event": cancel_event,
        "seed": getattr(orch, "seed", None),
        "runtime": runtime_state,
        "run": run_state,
        "pending_action": None,
        "last_action": None,
        "verification": None,
        "model_tier": tier,
        "analysis_summary": None,
        "relevant_files": [],
        "repo_summary_data": None,
        "debug_attempts": 0,
        "max_debug_attempts": 3,
        "total_debug_attempts": 0,
        "verification_passed": None,
        "verification_result": None,
        "tool_call_count": 0,
        "max_tool_calls": max_tool_calls,
        "tool_limit": tool_limit,
        "max_turns": max_turns_cfg,
        "context_limit": context_limit,
        "use_verification": use_verification,
        "use_replan": use_replan,
        "use_vector_memory": use_vector_memory,
        "workflow_type": wf_type,
        "thinking_mode": thinking_mode,
        "workflow_config": wf_cfg,
        "tool_last_used": {},
        "files_read": {},
        "analyst_findings": None,
        "plan_completed": False,
        "retrieved_snippets": None,
        "_frontier_loop_turns": 0,
        "modified_files": [],
        "awaiting_plan_approval": False,
        "plan_mode_approved": None,
        "plan_mode_blocked_tool": None,
        "needs_clarification": None,
        "_write_queue": [],
        "_agent_session_manager": getattr(orch, "agent_session_manager", None),
        "_context_controller": getattr(orch, "context_controller", None),
        "plan_enforce_warnings": False,
        "turn_count": 0,
        "pending_preview_id": None,
        "awaiting_user_input": False,
        "preview_confirmed": None,
        "_should_distill": None,
        "_force_compact": None,
        "_budget_compaction": None,
        "_p2p_context": None,
        "action_failed": None,
        "delegation_depth": 0,
        "evaluation_result": None,
        "last_tool_name": None,
        "no_plan_fail_count": 0,
        "original_task": prompt,
        "plan_validation": None,
        "planned_action": None,
        "replan_required": None,
        "step_retry_counts": {},
        "task_history": None,
        "snapshots": [],
        "agent_mode": None,
        "parent_session_id": None,
        "_pending_injections_source": getattr(orch, "_injection_source", None),
    }


def prepare_system_prompt(
    *,
    orch: Any,
    system_prompt_name: Optional[str],
    load_system_prompt: Callable[[Optional[str]], Optional[str]],
) -> str:
    """Build the full runtime system prompt and sync it to the MessageManager."""
    full_system_prompt = (
        load_system_prompt(system_prompt_name)
        or "You are a helpful coding assistant."
    )

    try:
        from src.core.orchestration.instruction_loader import build_runtime_context

        runtime_ctx = build_runtime_context(cwd=orch.working_dir)
        if runtime_ctx:
            full_system_prompt = full_system_prompt + runtime_ctx
    except Exception:
        pass

    try:
        orch.msg_mgr.set_system_prompt(full_system_prompt)
    except Exception:
        pass

    return full_system_prompt


def resolve_max_turns(
    *,
    initial_state: Dict[str, Any],
    config_getter: Optional[Callable[[str], Any]] = None,
) -> int:
    """Resolve the effective max_turns with config override support."""
    max_turns = int(initial_state.get("max_turns") or 50)
    if config_getter is None:
        return max_turns
    try:
        cfg_max = config_getter("max_turns")
        if cfg_max is not None:
            max_turns = int(cfg_max)
    except Exception:
        pass
    return max_turns


def _compute_default_max_turns(orch: Any) -> int:
    """Return the tier-appropriate default max_turns for the active model."""
    try:
        from src.core.inference.workflow_selector import (
            WorkflowConfig,
            resolve_workflow_config,
        )

        wf = getattr(orch, "workflow_config", None)
        if isinstance(wf, WorkflowConfig):
            return int(wf.max_turns)
        wf = resolve_workflow_config(orch)
        if wf and getattr(wf, "max_turns", None):
            return int(wf.max_turns)

        from src.core.inference.model_tiers import classify_model, get_max_turns
        from src.core.inference.provider_utils import resolve_provider_and_model

        _, model = resolve_provider_and_model(orch)
        if not model:
            return 50
        adapter = getattr(orch, "_adapter", None) or getattr(orch, "adapter", None)
        ctx_window = int(getattr(adapter, "context_window", 0) or 0)
        tier = classify_model(model, ctx_window)
        return get_max_turns(tier)
    except Exception:
        return 50

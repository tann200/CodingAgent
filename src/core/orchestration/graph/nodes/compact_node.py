"""Compaction Node for the unified 6-node 2026 AgentRunner cognitive pipeline.

Performs TurnGroup-atomic 2-stage deterministic history reduction:
- Groups [assistant(tool_calls), tool, tool, ...] into indivisible TurnGroups so
  compaction NEVER orphans a role="tool" message or leaves a dangling tool_call_id.
- Stage A: Replaces stale large role="tool" payloads in older TurnGroups with
  compact provenance stubs while preserving tool_call_id 1:1.
- Stage B: Folds older middle TurnGroups into a structured <context_checkpoint>
  summary when message count exceeds the window threshold.  The summary carries
  recorded facts and the model's notes (see compaction_notes.py, FA26-34).
- Monotonically bounded by policy.compaction_limit (per tier, see runtime_policy.py).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from src.core.orchestration.graph.nodes.compaction_notes import knowledge_lines
from src.core.orchestration.graph.nodes.tool_output_truncation import prune_tool_outputs
from src.core.orchestration.graph.state import RunnerConfig, StateLike, replace_state_list

logger = logging.getLogger(__name__)

_STAGE_A_PRESERVE_RECENT_GROUPS = 3
_STAGE_A_TOOL_CHAR_CAP = 360
_STAGE_B_MESSAGE_THRESHOLD = 30
_STAGE_B_TAIL_MESSAGE_BUDGET = 18


def group_atomic_turns(history: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Partition history into indivisible TurnGroups.

    An assistant message with native ``tool_calls`` and all immediately following
    ``role == "tool"`` messages form a single TurnGroup. Legacy assistant +
    ``tool_execution_result`` user pairs are also grouped together. Orphan leading
    ``role == "tool"`` messages without a preceding ``assistant.tool_calls`` are
    dropped so provider APIs never fail validation.
    """
    groups: List[List[Dict[str, Any]]] = []
    idx = 0
    n = len(history)
    while idx < n:
        raw = history[idx]
        if not isinstance(raw, Mapping):
            idx += 1
            continue
        msg = dict(raw)
        role = msg.get("role")

        if role == "tool":
            # Orphan tool message with no preceding assistant.tool_calls — drop safely
            logger.debug("compact_node: dropping orphan role='tool' message at index %d", idx)
            idx += 1
            continue

        if role == "assistant" and msg.get("tool_calls"):
            group = [msg]
            idx += 1
            while idx < n and isinstance(history[idx], Mapping) and history[idx].get("role") == "tool":
                group.append(dict(history[idx]))
                idx += 1
            groups.append(group)
            continue

        if (
            role == "assistant"
            and idx + 1 < n
            and isinstance(history[idx + 1], Mapping)
            and history[idx + 1].get("role") == "user"
            and "tool_execution_result" in str(history[idx + 1].get("content") or "")
        ):
            groups.append([msg, dict(history[idx + 1])])
            idx += 2
            continue

        groups.append([msg])
        idx += 1
    return groups


def _stub_stale_tool_outputs(groups: List[List[Dict[str, Any]]]) -> List[List[Dict[str, Any]]]:
    """Stage A: Replace large role='tool' payloads in older TurnGroups with compact stubs."""
    if len(groups) <= _STAGE_A_PRESERVE_RECENT_GROUPS:
        return groups

    cutoff = len(groups) - _STAGE_A_PRESERVE_RECENT_GROUPS
    out: List[List[Dict[str, Any]]] = []
    for g_idx, group in enumerate(groups):
        if g_idx >= cutoff:
            out.append(group)
            continue
        new_group: List[Dict[str, Any]] = []
        for msg in group:
            if msg.get("role") == "tool":
                content = str(msg.get("content") or "")
                if len(content) > _STAGE_A_TOOL_CHAR_CAP and '"compacted": true' not in content.lower():
                    tool_name = str(msg.get("name") or "tool")
                    stub = json.dumps(
                        {
                            "compacted": True,
                            "tool": tool_name,
                            "original_chars": len(content),
                            "preview": content[:140],
                            "hint": "Output compacted; re-read target slice if needed.",
                        },
                        ensure_ascii=False,
                    )
                    stubbed_msg = dict(msg)
                    stubbed_msg["content"] = stub
                    new_group.append(stubbed_msg)
                    continue
            new_group.append(msg)
        out.append(new_group)
    return out


def _build_checkpoint_summary(
    folded_groups: List[List[Dict[str, Any]]],
    state: Mapping[str, Any],
    knowledge: Sequence[str] = (),
) -> Dict[str, Any]:
    """Build a canonical versioned marker containing a <context_checkpoint> summary."""
    tools_used: List[str] = []
    folded_msg_count = 0
    for grp in folded_groups:
        folded_msg_count += len(grp)
        for m in grp:
            if m.get("role") == "assistant" and isinstance(m.get("tool_calls"), list):
                for tc in m["tool_calls"]:
                    if isinstance(tc, Mapping):
                        fn = tc.get("function") if isinstance(tc.get("function"), Mapping) else tc
                        tname = str((fn or {}).get("name") or "")
                        if tname and tname not in tools_used:
                            tools_used.append(tname)
            elif m.get("role") == "tool" and m.get("name"):
                tname = str(m["name"])
                if tname not in tools_used:
                    tools_used.append(tname)

    task = str(state.get("task") or "").strip()
    mod_files = list(state.get("modified_files") or [])
    lines = [
        "<context_checkpoint>",
        f"Compacted {len(folded_groups)} older turn groups ({folded_msg_count} messages).",
    ]
    if task:
        lines.append(f"Active goal: {task[:240]}")
    if mod_files:
        lines.append(f"Modified files so far: {', '.join(str(f) for f in mod_files[:10])}")
    if tools_used:
        lines.append(f"Tools executed in compacted turns: {', '.join(tools_used[:12])}")
    verification = state.get("verification") or {}
    if verification.get("passed") is False:
        lines.append("Verification failed; the outstanding check needs new evidence.")
    if state.get("pending_action"):
        lines.append("An action awaits approval; this summary conveys no authorization.")
    from src.core.memory.compaction_marker import (
        MAX_MARKER_BODY_CHARS,
        serialize_compaction_summary,
    )

    lines.extend(knowledge)
    # Whole lines only, and room for the end tag and its escaping.
    while len("\n".join(lines)) > MAX_MARKER_BODY_CHARS - 200 and len(lines) > 2:
        lines = "\n".join(lines)[: MAX_MARKER_BODY_CHARS - 200].split("\n")[:-1]
    lines.append("</context_checkpoint>")

    return serialize_compaction_summary(
        "\n".join(lines), source="graph", preserved_count=folded_msg_count
    )


def _split_groups(
    groups: List[List[Dict[str, Any]]], max_messages: int
) -> Tuple[int, int]:
    """Indexes of the TurnGroups to fold: ``groups[start:end]`` (may be empty)."""
    if len(groups) <= 3:
        return 0, 0
    # A small context is full before *max_messages*.  Stage A would leave only
    # previews of the older outputs there, so those turns get a checkpoint too.
    few = sum(len(g) for g in groups) <= max_messages
    older = groups[:-_STAGE_A_PRESERVE_RECENT_GROUPS]
    if few and not any(
        m.get("role") == "tool" and len(str(m.get("content") or "")) > _STAGE_A_TOOL_CHAR_CAP
        for g in older for m in g
    ):
        return 0, 0

    # Preserve initial anchor group(s) (up to 2 single-message non-tool anchors)
    start = 0
    while (
        start < min(2, len(groups) - 2)
        and len(groups[start]) == 1
        and groups[start][0].get("role") in ("system", "user")
    ):
        start += 1

    if few:
        return start, len(older)

    # Keep whole TurnGroups from the tail up to _STAGE_B_TAIL_MESSAGE_BUDGET
    tail_msgs = 0
    end = len(groups)
    while end > start:
        size = len(groups[end - 1])
        if tail_msgs and tail_msgs + size > _STAGE_B_TAIL_MESSAGE_BUDGET:
            break
        tail_msgs += size
        end -= 1
    return start, end


def compact_history_atomic(
    history: List[Dict[str, Any]],
    state: Mapping[str, Any] | None = None,
    max_messages: int = _STAGE_B_MESSAGE_THRESHOLD,
    knowledge: Sequence[str] = (),
) -> List[Dict[str, Any]]:
    """Run deterministic 2-stage TurnGroup-atomic compaction on history.

    *knowledge* holds the checkpoint lines that keep what the folded turns found.
    """
    pruned = prune_tool_outputs(list(history))
    # Decided on the unshortened outputs, as in the node; the grouping is the same.
    start, end = _split_groups(group_atomic_turns(history), max_messages)
    groups = _stub_stale_tool_outputs(group_atomic_turns(pruned))
    if start < end:
        checkpoint = _build_checkpoint_summary(groups[start:end], state or {}, knowledge)
        groups = [*groups[:start], [checkpoint], *groups[end:]]
    return [m for grp in groups for m in grp]


async def compact_node(state: StateLike, config: RunnerConfig) -> Dict[str, Any]:
    """Compact conversation history when context pressure exceeds threshold."""
    return await _compact_node_impl(state, config)


async def _compact_node_impl(state: StateLike, config: RunnerConfig) -> Dict[str, Any]:
    """TurnGroup-atomic deterministic history reduction."""
    logger.info("=== compact_node START ===")
    run_state = dict(state.get("run") or {})
    cancel_event = state.get("cancel_event")
    if cancel_event is None:
        try:
            from src.core.orchestration.graph.nodes.node_utils import _resolve_orchestrator

            _o = _resolve_orchestrator(state, config)
            cancel_event = getattr(_o, "cancel_event", None) if _o else None
        except Exception:
            cancel_event = None
    if cancel_event is not None and hasattr(cancel_event, "is_set") and cancel_event.is_set() is True:
        run_state["status"] = "cancelled"
        run_state["outcome"] = "cancelled"
        return {"run": run_state, "_budget_compaction": False, "_should_distill": False}
    runtime_state = dict(state.get("runtime") or {})
    policy = dict(runtime_state.get("policy") or {})

    raw_limit = policy.get("compaction_limit") if "compaction_limit" in policy else None
    compaction_limit = int(raw_limit) if raw_limit is not None else 1
    compactions_taken = int(run_state.get("compactions") or 0) + 1
    run_state["compactions"] = compactions_taken

    if compactions_taken > compaction_limit:
        logger.warning(
            "compact_node: compaction limit exceeded (%d > %d) — routing to finalize",
            compactions_taken,
            compaction_limit,
        )
        run_state["status"] = "failed"
        run_state["outcome"] = "failed"
        run_state["stopped_at"] = (
            f"the context was full again after making room {compaction_limit} times"
        )
        errors = list(state.get("errors") or [])
        errors.append("context_overflow_exhausted")
        return {
            "run": run_state,
            "errors": errors,
            "_budget_compaction": False,
        }

    history = list(state.get("history") or [])
    initial_len = len(history)
    groups = group_atomic_turns(history)
    start, end = _split_groups(groups, _STAGE_B_MESSAGE_THRESHOLD)
    knowledge: List[str] = []
    if start < end:
        from src.core.orchestration.graph.nodes.node_utils import _resolve_orchestrator as _find

        knowledge = await knowledge_lines(
            groups[start:end],
            task=str(state.get("task") or ""),
            context_window=int(policy.get("context_window") or 0),
            orchestrator=_find(state, config),
            cancel_event=cancel_event,
        )
    compacted = compact_history_atomic(history, state=state, knowledge=knowledge)

    logger.info(
        "compact_node: compaction %d/%d complete (messages: %d -> %d)",
        compactions_taken,
        compaction_limit,
        initial_len,
        len(compacted),
    )
    try:
        from src.core.orchestration.graph.nodes.node_utils import _resolve_orchestrator
        from src.core.inference.kv_cache_governor import reset_governor_for_orchestrator

        orch = _resolve_orchestrator(state, config)
        if orch is not None:
            reset_governor_for_orchestrator(orch)
            try:
                orch._kv_governor_compactions = compactions_taken
            except Exception:
                pass
    except Exception:
        pass
    run_state["status"] = "running"
    run_state["outcome"] = "continue"

    errors = [e for e in (state.get("errors") or []) if e != "context_overflow"]

    return {
        "run": run_state,
        "history": replace_state_list(compacted),
        "quality_handoff": "resume",
        "errors": errors,
        "_budget_compaction": False,
        "_should_distill": False,
        "_compacted_history": compacted,
    }

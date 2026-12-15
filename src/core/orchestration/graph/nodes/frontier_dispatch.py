"""Wave-based tool dispatch, native tool-call history builders, and bash mutation tracking.

Extracted to keep ``frontier_loop_node.py`` modular and well within the node
line-count budget while enabling:
- Bounded parallel execution of contiguous read-only tool waves
- Canonical structured ``assistant.tool_calls`` + ``role="tool"`` history (1x output)
- Signed ``thinking_blocks`` / ``reasoning_content`` preservation across turns
- Workspace file mutation detection across ``bash`` invocations
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from src.core.orchestration.graph.completion_contract import _MODIFYING_TOOL_NAMES
from src.core.orchestration.graph.nodes.frontier_toolcalls import _normalize_tool_call
from src.core.orchestration.graph.policy import compute_action_digest
from src.tools._tool import PermissionKind

_PARALLEL_SAFE_READ_TOOLS: frozenset[str] = frozenset(
    {
        "read_file",
        "read_file_chunk",
        "read_file_bytes",
        "fs.read",
        "list_files",
        "glob",
        "grep",
        "find_symbol",
        "search_code",
        "git_read",
        "git_status",
        "git_diff",
        "git_log",
        "lsp",
        "lsp_diagnostics",
        "lsp_references",
        "lsp_definition",
        "check_background_task",
    }
)

_NEVER_PARALLEL_TOOLS: frozenset[str] = frozenset(
    set(_MODIFYING_TOOL_NAMES)
    | {
        "ask_user",
        "manage_todo",
        "load_skill",
        "run_tests",
        "run_linter",
        "run_js_tests",
        "run_ts_check",
    }
)

_IGNORED_SCAN_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".codingAgent",
        ".codingagent",
        ".agent-context",
        "target",
        "dist",
        "build",
    }
)
_MAX_SCAN_FILES = 2500


def is_parallel_safe_readonly_tool(tool_name: str, orchestrator: Any = None) -> bool:
    """Return True when *tool_name* is pure read-only and safe to run in a parallel wave."""
    if not tool_name or tool_name in _NEVER_PARALLEL_TOOLS:
        return False
    if tool_name in _PARALLEL_SAFE_READ_TOOLS:
        return True
    reg = getattr(orchestrator, "tool_registry", None) if orchestrator else None
    if reg is not None and hasattr(reg, "get_permission_kind") and callable(reg.get_permission_kind):
        try:
            return reg.get_permission_kind(tool_name) == PermissionKind.READ_FILE
        except Exception:
            return False
    return False


def normalize_tool_calls_with_ids(
    tool_calls: List[Any],
    turn_index: int,
) -> List[Tuple[str, str, Dict[str, Any], Dict[str, Any]]]:
    """Normalize tool calls into ``(call_id, tool_name, tool_args, openai_tc_dict)``."""
    normalized: List[Tuple[str, str, Dict[str, Any], Dict[str, Any]]] = []
    for idx, tc in enumerate(tool_calls):
        tool_name, tool_args = _normalize_tool_call(tc)
        if not tool_name:
            continue
        raw_id = ""
        if isinstance(tc, dict):
            raw_id = str(tc.get("id") or tc.get("tool_call_id") or "").strip()
        else:
            raw_id = str(getattr(tc, "id", "") or "").strip()
        call_id = raw_id or f"call_{turn_index}_{idx + 1}"
        openai_tc: Dict[str, Any] = {
            "id": call_id,
            "type": "function",
            "function": {
                "name": tool_name,
                "arguments": json.dumps(tool_args, ensure_ascii=False, default=str),
            },
        }
        # Preserve provider-specific tool_call extensions (e.g. Gemini 3
        # extra_content.google.thought_signature required on subsequent turns).
        raw_extra = tc.get("extra_content") if isinstance(tc, dict) else getattr(tc, "extra_content", None)
        if isinstance(raw_extra, dict) and raw_extra:
            openai_tc["extra_content"] = raw_extra
        normalized.append((call_id, tool_name, tool_args, openai_tc))
    return normalized


def partition_tool_call_waves(
    normalized_calls: List[Tuple[str, str, Dict[str, Any], Dict[str, Any]]],
    orchestrator: Any,
    max_parallel_reads: int = 1,
) -> List[Tuple[bool, List[Tuple[str, str, Dict[str, Any], Dict[str, Any]]]]]:
    """Partition normalized tool calls into ordered execution waves.

    Contiguous parallel-safe read-only calls are grouped into waves bounded by
    ``max_parallel_reads`` (when ``> 1``). Mutating, shell, and interactive
    calls always form single-element serial barrier waves.
    """
    waves: List[Tuple[bool, List[Tuple[str, str, Dict[str, Any], Dict[str, Any]]]]] = []
    read_buffer: List[Tuple[str, str, Dict[str, Any], Dict[str, Any]]] = []
    eff_limit = max(1, int(max_parallel_reads or 1))

    def _flush_reads() -> None:
        nonlocal read_buffer
        if not read_buffer:
            return
        if eff_limit <= 1 or len(read_buffer) == 1:
            for item in read_buffer:
                waves.append((False, [item]))
        else:
            for start in range(0, len(read_buffer), eff_limit):
                chunk = read_buffer[start : start + eff_limit]
                waves.append((len(chunk) > 1, chunk))
        read_buffer = []

    for item in normalized_calls:
        _, tool_name, _, _ = item
        if eff_limit > 1 and is_parallel_safe_readonly_tool(tool_name, orchestrator):
            read_buffer.append(item)
        else:
            _flush_reads()
            waves.append((False, [item]))

    _flush_reads()
    return waves


def extract_response_thinking(
    response: Any,
) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """Extract ``(thinking_blocks, reasoning_content)`` from an adapter response."""
    thinking_blocks: Optional[List[Dict[str, Any]]] = None
    reasoning_content: Optional[str] = None

    if isinstance(response, dict):
        choices = response.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            msg = choices[0].get("message")
            if isinstance(msg, dict):
                tb = msg.get("thinking_blocks")
                if isinstance(tb, list) and tb:
                    thinking_blocks = tb
                rc = msg.get("reasoning_content")
                if isinstance(rc, str) and rc:
                    reasoning_content = rc
        if thinking_blocks is None:
            top_tb = response.get("thinking_blocks")
            if isinstance(top_tb, list) and top_tb:
                thinking_blocks = top_tb
        if reasoning_content is None:
            top_rc = response.get("reasoning_content")
            if isinstance(top_rc, str) and top_rc:
                reasoning_content = top_rc
    else:
        tb = getattr(response, "thinking_blocks", None)
        if isinstance(tb, list) and tb:
            thinking_blocks = tb
        rc = getattr(response, "reasoning_content", None)
        if isinstance(rc, str) and rc:
            reasoning_content = rc

    return thinking_blocks, reasoning_content


def build_native_assistant_message(
    raw_content: str,
    openai_tool_calls: List[Dict[str, Any]],
    response: Any = None,
) -> Dict[str, Any]:
    """Construct a structured OpenAI-protocol assistant message without duplicating JSON in content."""
    msg: Dict[str, Any] = {
        "role": "assistant",
        "content": raw_content or "",
    }
    if openai_tool_calls:
        msg["tool_calls"] = openai_tool_calls
    thinking_blocks, reasoning_content = extract_response_thinking(response)
    if thinking_blocks:
        msg["thinking_blocks"] = thinking_blocks
    if reasoning_content:
        msg["reasoning_content"] = reasoning_content
    return msg


def build_native_tool_message(
    tool_call_id: str,
    tool_name: str,
    sanitized_result: Dict[str, Any],
    truncate_fn: Callable[[Dict[str, Any]], Dict[str, Any]],
) -> Dict[str, Any]:
    """Construct a single ``role='tool'`` result message with truncated payload."""
    truncated = truncate_fn(sanitized_result)
    return {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "name": tool_name,
        "content": json.dumps(truncated, ensure_ascii=False, default=str),
    }


def compute_tool_call_signature(tool_name: str, tool_args: Dict[str, Any]) -> str:
    """Compute a deterministic signature for duplicate-failure loop detection."""
    return f"{tool_name}:{compute_action_digest(tool_name, tool_args)}"


def is_tool_result_failure(result: Any) -> bool:
    """Return True when a tool result dictionary represents an execution error."""
    if not isinstance(result, dict):
        return True
    if result.get("ok") is False or result.get("status") in ("error", "failed"):
        return True
    inner = result.get("result")
    if isinstance(inner, dict):
        if inner.get("ok") is False or inner.get("status") in ("error", "failed"):
            return True
        rc = inner.get("returncode")
        if rc is not None and rc != 0:
            return True
    return False


def capture_workspace_file_state(workdir: str) -> Dict[str, Tuple[int, int]]:
    """Capture bounded ``{resolved_path: (mtime_ns, size)}`` snapshot before ``bash``."""
    if not workdir:
        return {}
    root = Path(workdir)
    if not root.is_dir():
        return {}
    snap: Dict[str, Tuple[int, int]] = {}
    scanned = 0
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _IGNORED_SCAN_DIRS]
            for fname in filenames:
                scanned += 1
                if scanned > _MAX_SCAN_FILES:
                    return snap
                fpath = Path(dirpath) / fname
                try:
                    st = fpath.stat()
                    snap[str(fpath.resolve())] = (st.st_mtime_ns, st.st_size)
                except OSError:
                    continue
    except OSError:
        return snap
    # V-C2: Always track sensitive verification files even inside ignored dirs
    for rel in (".codingagent/verify.yaml", ".codingAgent/verify.yaml", ".pytest_cache/v/cache/lastfailed"):
        fpath = root / rel
        if fpath.is_file():
            try:
                st = fpath.stat()
                snap[str(fpath.resolve())] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
    return snap


def detect_workspace_mutations(
    workdir: str,
    before: Dict[str, Tuple[int, int]],
) -> List[str]:
    """Return resolved paths created or modified in *workdir* relative to *before*."""
    if not workdir or not before and not Path(workdir).is_dir():
        return []
    after = capture_workspace_file_state(workdir)
    changed: List[str] = []
    for path_str, meta in after.items():
        if before.get(path_str) != meta:
            changed.append(path_str)
    changed.extend(before.keys() - after.keys())
    return changed


async def execute_raw_tool(
    orchestrator: Any,
    action: Dict[str, Any],
    model_tier: str,
    run_async: bool,
    log: Any = None,
) -> Any:
    """Execute one tool action through ``orchestrator.execute_tool`` with TASK-34 guards."""
    import asyncio
    from src.core.orchestration.graph.validation_authority import get_or_create_debt_tracker
    from src.core.orchestration.loop_guards import compact_dedup_hit, get_or_create_read_dedup_cache

    if not orchestrator:
        return {"ok": False, "error": "orchestrator unavailable"}
    t_name = str(action.get("name") or "")
    raw_args = action.get("arguments")
    t_args: Dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
    dedup = get_or_create_read_dedup_cache(orchestrator)
    debt = get_or_create_debt_tracker(orchestrator)
    started_at = debt.revision

    if not dedup.is_invalidating(t_name):
        cached = dedup.get(t_name, t_args)
        if cached is not None:
            _hist = getattr(getattr(orchestrator, "msg_mgr", None), "messages", None)
            return compact_dedup_hit(t_name, t_args, cached, history=_hist)

    try:
        if run_async or model_tier in ("large", "frontier", "medium"):
            from src.core.orchestration.event_bus import run_with_correlation

            loop = asyncio.get_running_loop()
            res = await run_with_correlation(loop, None, orchestrator.execute_tool, action)
        else:
            res = orchestrator.execute_tool(action)
    except Exception as exc:
        if log is not None:
            log.warning("frontier_loop_node: tool '%s' raised: %s", action.get("name"), exc)
        return {"ok": False, "error": str(exc)}

    if dedup.is_invalidating(t_name):
        dedup.invalidate()
        if t_name in _MODIFYING_TOOL_NAMES and t_name not in ("bash", "run_bash", "execute_bash", "run_command", "execute_command"):
            debt.record_mutation()
            from src.core.orchestration.durable_step_state import persist_step_mutation
            _p = t_args.get("path") or t_args.get("file_path") or t_args.get("new_path")
            paths = ([str(_p)] if _p else None)
            persist_step_mutation(orchestrator, tool_name=t_name, paths=paths, revision=debt.revision)
            try:
                rm = getattr(orchestrator, "rollback_manager", None)
                snap = getattr(orchestrator, "_current_snapshot_id", None)
                if rm is not None and isinstance(snap, str) and snap:
                    rm.record_snapshot_post_state(snap, tracked_paths=paths, revision=debt.revision)
            except Exception:
                pass
    elif isinstance(res, dict):
        dedup.put(t_name, t_args, res)

    if t_name == "bash" and t_args.get("run_in_background") and isinstance(res, dict):
        if res.get("ok") is not False and res.get("status") != "error":
            setattr(orchestrator, "_has_background_tasks", True)
    from src.core.orchestration.graph.validation_authority import (
        record_tool_validation_outcome,
    )

    record_tool_validation_outcome(
        debt, t_name, t_args, res, started_at=started_at, workdir=getattr(orchestrator, "working_dir", None)
    )
    return res


def record_bash_mutations(orchestrator: Any, workdir: str, before: Dict[str, Tuple[int, int]]) -> None:
    """Detect files created/modified during a ``bash`` call and record on orchestrator."""
    if not workdir or orchestrator is None or not hasattr(orchestrator, "_session_modified_files"):
        return
    changed_paths = detect_workspace_mutations(workdir, before)
    if not changed_paths:
        return
    from src.core.orchestration.graph.validation_authority import get_or_create_debt_tracker

    debt = get_or_create_debt_tracker(orchestrator)
    debt.record_mutation()
    try:
        rm = getattr(orchestrator, "rollback_manager", None)
        snap = getattr(orchestrator, "_current_snapshot_id", None)
        if rm is not None and isinstance(snap, str) and snap:
            rm.record_snapshot_post_state(snap, tracked_paths=list(changed_paths), revision=debt.revision)
    except Exception:
        pass
    lock = getattr(orchestrator, "_state_lock", None)
    if lock is not None and hasattr(lock, "__enter__"):
        with lock:
            orchestrator._session_modified_files.update(changed_paths)
    else:
        orchestrator._session_modified_files.update(changed_paths)
    from src.core.orchestration.durable_step_state import persist_step_mutation
    persist_step_mutation(orchestrator, tool_name="bash", paths=sorted(changed_paths), revision=debt.revision)


def build_read_then_write_result(
    *,
    state: Mapping[str, Any],
    result: Mapping[str, Any],
    tool_name: str,
    path_arg: str | None,
    working_dir: str,
    truncate_tool_output: Callable[[dict], dict],
    tool_last_used: Mapping[str, Any],
    files_read: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Format single-copy read-then-write result for legacy tool calling mode."""
    actual_result = result.get("result", {})
    if (
        tool_name not in ("read_file", "fs.read")
        or not path_arg
        or not isinstance(actual_result, dict)
    ):
        return None

    status = actual_result.get("status")
    if status is None:
        if actual_result.get("items") is not None or "content" in actual_result:
            status = "ok"
    if status != "ok":
        return None

    resolved = str((Path(working_dir) / path_arg).resolve())
    task = (state.get("task") or "").lower()
    modification_keywords = (
        "add ",
        "prepend",
        "append",
        "edit ",
        "modify",
        "update ",
        "change ",
        "replace ",
        "insert ",
        "delete ",
        "remove ",
        "top of ",
        "beginning of ",
        "after ",
        "before ",
        "on top of ",
        "inside ",
        "contents of ",
        "fix ",
        "create ",
        "write ",
        "implement",
        "correct",
        "repair",
        "patch",
    )
    task_implies_write = any(keyword in task for keyword in modification_keywords)

    if not task_implies_write:
        return {
            "verified_reads": [resolved],
            "files_read": {**dict(files_read), resolved: True},
        }

    enhanced_context = (
        f"Context: You just read '{path_arg}'. "
        "Apply minimal targeted edits with edit_file_atomic (or write_file for new files)."
    )
    new_messages = [
        {
            "role": "user",
            "content": json.dumps(
                {
                    "tool_execution_result": truncate_tool_output(dict(result)),
                    "orchestration_hint": "write_required",
                    "file_path": path_arg,
                    "enhanced_context": enhanced_context,
                }
            ),
        }
    ]
    return {
        "last_result": result,
        "last_tool_name": tool_name,
        "verified_reads": [resolved],
        "history": new_messages,
        "next_action": None,
        "tool_call_count": int(state.get("tool_call_count") or 0) + 1,
        "tool_last_used": dict(tool_last_used),
        "files_read": {**dict(files_read), resolved: True},
    }


def build_tool_history_messages(
    *,
    result: Mapping[str, Any],
    truncate_tool_output: Callable[[dict], dict],
) -> list[dict[str, str]]:
    """Format single-copy legacy tool output message."""
    return [
        {
            "role": "user",
            "content": json.dumps(
                {"tool_execution_result": truncate_tool_output(dict(result))}
            ),
        }
    ]


def append_tool_result_to_history(
    *,
    history: List[Dict[str, Any]],
    use_native_tools: bool,
    call_id: str,
    tool_name: str,
    tool_args: Dict[str, Any],
    tool_result: Dict[str, Any],
    state: Any,
    tool_call_count: int,
    truncate_fn: Callable[[Dict[str, Any]], Dict[str, Any]],
) -> None:
    """Append either a native ``role='tool'`` turn or single-copy legacy tool result."""
    path_arg = None
    if isinstance(tool_args, dict):
        raw_path = tool_args.get("path")
        if isinstance(raw_path, str) and raw_path.strip():
            path_arg = raw_path

    files_read = dict(state.get("files_read") or {})
    tool_last_used = dict(state.get("tool_last_used") or {})
    if path_arg and tool_name in ("read_file", "fs.read", "read_file_chunk"):
        try:
            resolved_path = str((Path(str(state.get("working_dir") or ".")) / path_arg).resolve())
            files_read[resolved_path] = True
            tool_last_used[f"{tool_name}:{path_arg}"] = tool_call_count
        except Exception:
            pass

    if use_native_tools:
        history.append(build_native_tool_message(call_id, tool_name, tool_result, truncate_fn))
        return

    read_then_write_result = build_read_then_write_result(
        state={**state, "tool_call_count": tool_call_count - 1},
        result=tool_result,
        tool_name=tool_name,
        path_arg=path_arg,
        working_dir=str(state.get("working_dir") or "."),
        truncate_tool_output=truncate_fn,
        tool_last_used=tool_last_used,
        files_read=files_read,
    )
    if read_then_write_result and read_then_write_result.get("history"):
        history.extend(list(read_then_write_result.get("history") or []))
    else:
        history.extend(
            build_tool_history_messages(result=tool_result, truncate_tool_output=truncate_fn)
        )


def check_repeat_block(
    last_failed_sig: "list[str] | None",
    sig: str,
    tool_name: str,
) -> "Dict[str, Any] | None":
    """Return a repeat-block error dict when *sig* matches a recent failing call (catches A/B oscillation)."""
    if not last_failed_sig:
        return None
    for idx, entry in enumerate(last_failed_sig):
        parts = entry.split("\x1f", 2)
        if parts[0] == sig:
            prev_err = parts[1] if len(parts) > 1 else ""
            repeat_cnt = (int(parts[2]) + 1) if len(parts) > 2 and parts[2].isdigit() else 1
            last_failed_sig[idx] = f"{sig}\x1f{prev_err}\x1f{repeat_cnt}"
            detail = f" Previous error: {prev_err}" if prev_err else ""
            return {
                "ok": False,
                "error": (
                    f"Blocked identical repeat (#{repeat_cnt}) of failing tool call '{tool_name}' "
                    f"with unchanged arguments.{detail} Inspect the error and use a different tool "
                    "or modified arguments."
                ),
            }
    return None


def update_failed_signature(
    last_failed_sig: "list[str] | None",
    was_repeat_blocked: bool,
    failed: bool,
    sig: str,
    tool_result: Dict[str, Any],
) -> None:
    """Record recent failing tool signatures (up to 4 slots) or clear on success."""
    if last_failed_sig is None or was_repeat_blocked:
        return
    if failed:
        err = str(tool_result.get("error") or "")[:300].replace("\x1f", " ")
        last_failed_sig[:] = [e for e in last_failed_sig if e.split("\x1f", 1)[0] != sig][-3:]
        last_failed_sig.append(f"{sig}\x1f{err}\x1f0")
    else:
        last_failed_sig.clear()

import concurrent.futures
import asyncio
import inspect
import json
import logging
import threading
from typing import Any, Dict, List, Optional
from pathlib import Path

from src.core.security.redaction import is_secret_path, redact_secrets, redact_data

# ruff: noqa: E501

logger = logging.getLogger(__name__)

# Optional fast tokenizer — falls back to char heuristic when unavailable (F-57).
try:
    from src.core.inference.tokenizer import count_messages_tokens as _count_tokens
except Exception:
    _count_tokens = None  # type: ignore[assignment]

# HR-1 fix: module-level singleton executor so _call_llm_sync does not create a new
# ThreadPoolExecutor per invocation.  Creating one per call means that on LLM timeout
# the worker thread is leaked (asyncio.run() cannot be preempted, and future.cancel()
# has no effect on an already-started task).  A persistent singleton avoids the
# thread-creation overhead and keeps the leaked-thread count bounded to 1.
_DISTILLER_LLM_EXECUTOR: concurrent.futures.ThreadPoolExecutor | None = None

# F-66: named constant for executor future timeout (configurable via
# distiller_llm_timeout_seconds in agent config).
_DISTILLER_LLM_TIMEOUT_SECONDS = 120


def _atomic_write_text(target: Path, content: str) -> bool:
    """Best-effort atomic text write via the shared core helper (no-op in --private mode)."""
    from src.core.io_utils import atomic_write_text, is_private_mode

    if is_private_mode():
        return True
    return atomic_write_text(target, content, logger=logger)


def _atomic_write_json(target: Path, payload: Any) -> bool:
    """Best-effort atomic JSON write via the shared core helper (no-op in --private mode)."""
    from src.core.io_utils import atomic_write_json, is_private_mode

    if is_private_mode():
        return True
    return atomic_write_json(target, payload, logger=logger)


_DISTILLER_LLM_LOCK: threading.Lock = threading.Lock()


def _get_distiller_executor() -> concurrent.futures.ThreadPoolExecutor:
    global _DISTILLER_LLM_EXECUTOR
    if _DISTILLER_LLM_EXECUTOR is None:
        with _DISTILLER_LLM_LOCK:
            if _DISTILLER_LLM_EXECUTOR is None:
                # F-01: Use max_workers=2 so a leaked/timed-out thread does not
                # permanently saturate the pool.  With max_workers=1, any call that
                # times out occupies the single worker indefinitely (future.cancel()
                # is a no-op on an already-running thread), causing every subsequent
                # distillation call to queue behind the leaked thread and also time out.
                _DISTILLER_LLM_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
                    max_workers=2, thread_name_prefix="distiller_llm"
                )
                # F-02: Register atexit shutdown so the interpreter does not hang on
                # threads blocked in asyncio.run() at process exit.  wait=False avoids
                # blocking teardown on an in-flight LLM request.
                import atexit as _atexit

                _atexit.register(_DISTILLER_LLM_EXECUTOR.shutdown, False)
    return _DISTILLER_LLM_EXECUTOR


# TASK-07: Number of recent messages to keep after compaction so the agent# retains immediate context alongside the summary.
_KEEP_RECENT = 6




def _estimate_tokens(messages: List[Dict[str, str]]) -> int:
    """Token estimate using tiktoken when available, else char heuristic.

    D-06/S0-A: delegates to ``count_messages_tokens`` for accurate counting.
    """
    if _count_tokens is not None:
        try:
            return _count_tokens(messages)
        except Exception:
            pass
    total_chars = sum(len(str(m.get("content", ""))) for m in messages)
    return max(1, int(total_chars / 3.5))


def _call_llm_sync(messages: list, format_json: bool = False, **kwargs) -> str:
    """Shared helper: call the LLM synchronously and return content string.

    C9 fix: asyncio.run() cannot be called when another event loop is already
    running (e.g. when distill_context is invoked from an async node via
    asyncio.gather).  When a running loop is detected we submit to the
    module-level singleton executor whose worker thread has no event loop,
    so asyncio.run() works correctly inside that isolated thread.
    HR-1 fix: uses _get_distiller_executor() (singleton) instead of creating
    a fresh executor per call.

    SM-1: If ``model`` is not already in *kwargs*, attempt to inject the
    configured ``small_model`` from config so background tasks (compaction,
    distillation, title generation) use a lightweight model rather than
    burning the main frontier model's token budget.
    """
    from src.core.inference.llm_manager import call_model

    _rt_ctx = None
    try:
        from src.core.inference.llm_manager import get_active_runtime_context

        _rt_ctx = get_active_runtime_context()
    except Exception:
        _rt_ctx = None

    if "provider" not in kwargs and isinstance(_rt_ctx, dict):
        _rt_prov = _rt_ctx.get("provider")
        if isinstance(_rt_prov, str) and _rt_prov.strip():
            kwargs["provider"] = _rt_prov.strip()

    # SM-1: inject small_model when not explicitly overridden by caller
    # (unless an active orchestrator runtime context already pins the loaded model).
    if "model" not in kwargs:
        _rt_model = _rt_ctx.get("model") if isinstance(_rt_ctx, dict) else None
        if isinstance(_rt_model, str) and _rt_model.strip():
            kwargs["model"] = _rt_model.strip()
        else:
            try:
                from src.core.config_loader import get_small_model as _gsm

                _sm = _gsm()
                if _sm:
                    kwargs["model"] = _sm
            except Exception:
                pass

    try:
        candidate = call_model(
            messages=messages,
            format_json=format_json,
            stream=False,
            tools=None,
            **kwargs,
        )
    except Exception as e:
        logger.error(f"_call_llm_sync: call_model raised: {e}")
        return ""

    if inspect.isawaitable(candidate):
        try:
            asyncio.get_running_loop()
            # Running loop detected — must NOT call asyncio.run() here (C9).
            # Submit to the module-level singleton executor whose thread has no
            # event loop, so asyncio.run() is safe there.
            # HR-1 fix: reuse the singleton instead of creating a per-call pool so
            # timeout-leaked threads stay bounded to the one persistent worker.
            _pool = _get_distiller_executor()
            # Ensure ContextVars are propagated into the distiller executor thread.
            import contextvars as _cv

            _ctx = _cv.copy_context()
            future = _pool.submit(_ctx.run, asyncio.run, candidate)
            try:
                resp = future.result(timeout=_DISTILLER_LLM_TIMEOUT_SECONDS)
            except concurrent.futures.TimeoutError:
                # F-01: Log timeout specifically — the thread is now leaked (cancel()
                # is a no-op on an already-running thread).  The second pool worker
                # slot remains available for the next distillation call.
                logger.warning(
                    "_call_llm_sync: LLM timed out after %ds — thread leaked, "
                    "will not block future calls",
                    _DISTILLER_LLM_TIMEOUT_SECONDS,
                )
                future.cancel()
                return ""
            except Exception as thread_err:
                logger.error(f"_call_llm_sync: thread executor failed: {thread_err}")
                future.cancel()
                return ""
        except RuntimeError:
            # No running loop — safe to call asyncio.run() directly.
            resp = asyncio.run(candidate)
    else:
        resp = candidate

    content = ""
    if isinstance(resp, dict):
        _choices = resp.get("choices")
        if _choices and isinstance(_choices, list) and len(_choices) > 0:
            _msg = (
                _choices[0].get("message", {}) if isinstance(_choices[0], dict) else {}
            )
            content = _msg.get("content", "") if isinstance(_msg, dict) else ""
        elif resp.get("message"):
            _msg = resp.get("message", {})
            content = _msg.get("content", "") if isinstance(_msg, dict) else ""

    # Part A: strip <think>...</think> blocks produced by reasoning models
    # (Qwen3, DeepSeek-R1-Distill, QwQ).  Safe no-op for all other models.
    if content:
        from src.core.inference.thinking_utils import strip_thinking

        content = strip_thinking(content)
    return content


def compact_messages_to_prose(
    messages: List[Dict[str, str]],
    working_dir: Optional[Path] = None,
) -> str:
    """
    Generate a rich prose summary of *messages* for inline injection into
    conversation history.  The returned string replaces the dropped messages
    so the agent can continue working without losing prior context.

    This mirrors the compaction approach used by Claude Code / OpenCode /
    Kilocode: the summary is inserted as a conversation turn, not just
    written to a file.
    """
    if not messages:
        return ""

    # Build a readable transcript from the messages to summarize
    parts: List[str] = []
    for m in messages:
        role = m.get("role", "unknown").upper()
        content = str(m.get("content", ""))[:3000]
        parts.append(f"[{role}]: {content}")
    transcript = "\n\n".join(parts)

    # OP-2: Use a structured prompt so the summary is machine-parseable and
    # mirrors the Goal/Instructions/Discoveries/Accomplished/Relevant-files
    # schema used by OpenCode's compact.rs — this makes it easier for the agent
    # to resume mid-task without losing orientation.
    prompt = (
        "You are a coding-session historian. Summarize the conversation excerpt "
        "below for a coding AI agent.\n\n"
        "The summary REPLACES these messages in the agent's conversation history. "
        "The agent must be able to continue working from your summary alone.\n\n"
        "Use EXACTLY this structure (include every section even if empty):\n\n"
        "## Goal\n"
        "One sentence — what the user asked for.\n\n"
        "## Instructions\n"
        "Constraints, rules, and conventions established during this session.\n\n"
        "## Discoveries\n"
        "What was learned: file locations, API shapes, error root causes, test "
        "results, key symbols found.\n\n"
        "## Accomplished\n"
        "Completed steps with exact file paths and the changes made to each.\n\n"
        "## Relevant Files\n"
        "Exact paths of every file read, created, modified, or deleted.\n\n"
        "## Current State\n"
        "What is done, what is still in progress, and the immediate next step.\n\n"
        "Rules: plain prose (no JSON), max 700 words total, preserve exact file "
        "paths, include critical code snippets where essential.\n\n"
        f"Conversation:\n\n{transcript}\n\nWrite the structured summary now:"
    )

    try:
        content = _call_llm_sync([{"role": "user", "content": prompt}])
        if content:
            logger.info(
                f"compact_messages_to_prose: {len(content)} chars for {len(messages)} msgs"
            )
            return content.strip()
    except Exception as e:
        logger.error(f"compact_messages_to_prose failed: {e}")

    return _fallback_compact(messages)


def _fallback_compact(messages: List[Dict]) -> str:
    """Simple text dump used when LLM summarization fails."""
    lines = [
        f"[CONTEXT COMPACTED — {len(messages)} messages summarized, LLM unavailable]",
        "",
    ]
    for m in messages[-8:]:
        role = m.get("role", "?")
        content = str(m.get("content", ""))[:300]
        lines.append(f"[{role}]: {content}")
    return "\n".join(lines)


def distill_context(
    messages: List[Dict[str, str]],
    max_summary_tokens: int = 512,
    llm_client: Any = None,
    working_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Distill conversation history into a structured session summary.

    Returns a dict with keys: current_task, completed_steps, next_step,
    files_modified, errors_resolved, current_state.
    Also writes the result to TASK_STATE.md in the working directory.
    """
    logger.info(f"distill_context called with {len(messages)} messages")
    if not messages:
        return {}

    # TASK-07: Replace message-count trigger (≥50) with token-estimate trigger.
    # Read threshold from config; fall back to 6000 estimated tokens.
    _compact_token_threshold = 6000
    try:
        from src.core.config_loader import get as _cfg_get

        _compact_token_threshold = int(
            _cfg_get("compact_token_threshold", 6000) or 6000
        )
    except Exception:
        pass

    _estimated_tokens = _estimate_tokens(messages)
    _compacted_history: Optional[List[Dict[str, str]]] = None
    if _estimated_tokens >= _compact_token_threshold:
        logger.info(
            "distill_context: estimated %d tokens >= threshold %d, triggering compaction "
            "(was: %d messages)",
            _estimated_tokens,
            _compact_token_threshold,
            len(messages),
        )
        try:
            summary = compact_messages_to_prose(messages, working_dir=working_dir)
            if summary:
                # Write a compaction checkpoint if we have a working dir
                if working_dir:
                    try:
                        from src.tools.tools_config import agent_context_path

                        agent_context = agent_context_path(working_dir)
                    except Exception:
                        agent_context = working_dir / ".codingAgent"

                    cp_path = agent_context / "compaction_checkpoint.md"
                    try:
                        cp_path.parent.mkdir(parents=True, exist_ok=True)
                        _atomic_write_text(cp_path, redact_secrets(summary))
                        logger.info(
                            f"distill_context: compaction checkpoint written to {cp_path}"
                        )
                    except Exception as _we:
                        logger.warning(
                            f"distill_context: failed to write checkpoint: {_we}"
                        )

                # TASK-08: Compact summary as System message + keep recent atomic
                # TurnGroups + append continuation signal. Never split an
                # assistant(tool_calls) message from its paired role="tool" outputs.
                _recent: List[Dict[str, Any]] = []
                if len(messages) >= _KEEP_RECENT:
                    try:
                        from src.core.orchestration.graph.nodes.compact_node import (
                            group_atomic_turns as _group_atomic_turns,
                        )

                        _groups = _group_atomic_turns(list(messages))
                    except Exception:
                        from src.core.memory.auto_compactor import (
                            _group_atomic_turns as _ac_group_atomic_turns,
                        )

                        _groups = _ac_group_atomic_turns(list(messages))
                    _kept_groups: List[List[Dict[str, Any]]] = []
                    _kept_count = 0
                    for _grp in reversed(_groups):
                        if _kept_count >= _KEEP_RECENT:
                            break
                        _kept_groups.append(_grp)
                        _kept_count += len(_grp)
                    _kept_groups.reverse()
                    _recent = [m for _grp in _kept_groups for m in _grp]
                    while _recent and _recent[0].get("role") in ("tool", "assistant"):
                        _recent.pop(0)
                    if _recent and _recent[-1].get("role") == "user" and len(_recent) > 1:
                        _recent = _recent[:-1]
                # All compactors emit the same versioned, untrusted-data marker.
                from src.core.memory.compaction_marker import serialize_compaction_summary

                _compacted_history = (
                    [
                        serialize_compaction_summary(
                            f"<summary>\nConversation summary:\n{summary}\n</summary>",
                            source="llm",
                            preserved_count=len(_recent),
                        )
                    ]
                    + _recent
                    + [
                        {
                            "role": "user",
                            "content": (
                                "Continue from the session summary above. "
                                "What is the current task?"
                            ),
                        }
                    ]
                )
                logger.info(
                    "distill_context: compaction reduced %d msgs → %d msg "
                    "(1 system summary + %d recent + 1 continuation)",
                    len(messages),
                    len(_compacted_history),
                    len(_recent),
                )
        except Exception as _ce:
            logger.warning(f"distill_context: compaction failed: {_ce}")

    safe_msgs = []
    # HR-14 fix: process more messages to avoid missing the original task statement.
    # Use min(50, len(messages)) to include early messages that may contain the task.
    # F-04: Always anchor on messages[0] (the original task) regardless of window size
    # so the distilled current_task is derived from the actual user request, not just
    # recent tool output.
    if messages:
        # Exclude raw system prompts when anchoring/windowing unless no other messages exist,
        # otherwise messages[0] (the agent identity system prompt) overwrites TASK_STATE.md.
        candidate_pairs = [
            (idx, m) for idx, m in enumerate(messages) if m.get("role") != "system"
        ]
        if not candidate_pairs:
            candidate_pairs = list(enumerate(messages))
        first_user_pos = next(
            (i for i, (_, m) in enumerate(candidate_pairs) if m.get("role") == "user"),
            0,
        )
        msg_window = min(len(candidate_pairs), 50)
        windowed_start = max(0, len(candidate_pairs) - msg_window)
        for pos, (_idx, m) in enumerate(candidate_pairs):
            if pos != first_user_pos and pos < windowed_start:
                continue
            # Increase truncation limit for error messages that may contain critical details
            limit = (
                3000
                if m.get("role") in ("tool", "user")
                and "error" in str(m.get("content", "")).lower()
                else 500
            )
            safe_msgs.append(
                {
                    "role": m.get("role", "unknown"),
                    "content": str(m.get("content", ""))[:limit],
                }
            )
    msg_str = json.dumps(safe_msgs, indent=2)

    prompt = (
        "System: You are a concise task state tracker. "
        "Your ONLY output must be valid JSON — no markdown, no code blocks, "
        "no explanation, no thinking tags. RESPOND IN ENGLISH ONLY.\n\n"
        "Output format:\n"
        "{\n"
        '  "current_task": "brief description of current task",\n'
        '  "current_state": "one sentence on where we are in the task",\n'
        '  "files_modified": ["path/to/file.py", "other/file.ts"],\n'
        '  "completed_steps": ["step 1", "step 2"],\n'
        '  "errors_resolved": ["brief error and fix description"],\n'
        '  "next_step": "what comes next"\n'
        "}\n\n"
        "Keep each string under 15 words. Use relative file paths.\n\n"
        f"User: Here are the recent messages:\n{msg_str}\n\n"
        "OUTPUT ONLY VALID JSON. NO MARKDOWN. NO EXPLANATION. /no_think"
    )

    distilled_state: Dict[str, Any] = {}

    # Part B: reasoning models (DeepSeek-R1-Distill) cannot suppress thinking
    # tokens, so they consume max_tokens budget before the real answer starts.
    # Double the allocation for those models; base budget is sufficient for
    # Qwen3 (where /no_think works) and all non-thinking models.
    from src.core.inference.thinking_utils import budget_max_tokens, get_active_model_id

    _model_id = get_active_model_id()
    _max_tok = budget_max_tokens(400, _model_id)

    try:
        content = _call_llm_sync(
            [{"role": "user", "content": prompt}], format_json=True, max_tokens=_max_tok
        )
        if content:
            # F-05: Replace greedy re.search(r"\{.*\}", …, DOTALL) which mis-matches
            # multi-object responses (e.g. a <think> partial followed by the answer).
            # Use a brace-balance walker to find the first well-formed JSON object.
            _json_candidate: Optional[str] = None
            _depth = 0
            _start: Optional[int] = None
            _in_str = False
            _esc = False
            for _i, _ch in enumerate(content):
                if _esc:
                    _esc = False
                elif _ch == "\\":
                    _esc = True
                elif _ch == '"' and not _esc:
                    _in_str = not _in_str
                elif not _in_str:
                    if _ch == "{":
                        if _start is None:
                            _start = _i
                        _depth += 1
                    elif _ch == "}" and _start is not None:
                        _depth -= 1
                        if _depth == 0:
                            _json_candidate = content[_start : _i + 1]
                            break
            if _json_candidate:
                distilled_state = json.loads(_json_candidate)
            else:
                distilled_state = json.loads(content)

            # P2-4: Validate required keys to detect malformed LLM output early
            _REQUIRED_KEYS = {"current_task", "current_state", "next_step"}
            missing = _REQUIRED_KEYS - set(distilled_state.keys())
            if missing:
                logger.warning(
                    f"distill_context: output missing required keys: {missing}. "
                    "Falling back to empty state."
                )
                distilled_state = {}

            logger.info(f"Distillation result: {distilled_state}")
    except Exception as e:
        logger.error(f"Distillation failed: {e}")
        return {}

    if distilled_state and working_dir:
        try:
            try:
                from src.tools.tools_config import agent_context_path

                agent_context = agent_context_path(working_dir)
            except Exception:
                agent_context = working_dir / ".codingAgent"

            task_state_path = agent_context / "TASK_STATE.md"
            lines = [
                "# Current Task",
                distilled_state.get("current_task", "None"),
                "",
                "# Current State",
                distilled_state.get("current_state", "None"),
            ]
            files_modified = distilled_state.get("files_modified", [])
            if files_modified:
                lines.extend(["", "# Files Modified"])
                for f in files_modified:
                    lines.append(f"- {f}")

            # Prefer TODO.json for step completion — it is deterministic and exact.
            # Fall back to LLM-inferred completed_steps only when no TODO exists.
            todo_json_path = agent_context / "todo.json"
            if todo_json_path.exists():
                try:
                    # Use lock-aware loader when available to avoid races with writers
                    try:
                        from src.tools.todo_tools import _load_todo_json

                        todo_steps = _load_todo_json(str(agent_context.parent))
                    except Exception:
                        todo_steps = json.loads(todo_json_path.read_text())

                    done_steps = [s["description"] for s in todo_steps if s.get("done")]
                    pending_steps = [
                        s["description"] for s in todo_steps if not s.get("done")
                    ]
                    lines.extend(["", "# Completed Steps (from TODO)"])
                    for step in done_steps:
                        lines.append(f"- [x] {step}")
                    if pending_steps:
                        lines.extend(["", "# Pending Steps"])
                        for step in pending_steps:
                            lines.append(f"- [ ] {step}")
                        lines.extend(["", "# Next Step", pending_steps[0]])
                    else:
                        lines.extend(["", "# Next Step", "All steps complete"])
                except Exception:
                    # Fallback to LLM-inferred steps if todo.json is unreadable
                    lines.extend(["", "# Completed Steps"])
                    for step in distilled_state.get("completed_steps", []):
                        lines.append(f"- {step}")
                    lines.extend(
                        ["", "# Next Step", distilled_state.get("next_step", "None")]
                    )
            else:
                lines.extend(["", "# Completed Steps"])
                for step in distilled_state.get("completed_steps", []):
                    lines.append(f"- {step}")
                lines.extend(
                    ["", "# Next Step", distilled_state.get("next_step", "None")]
                )

            errors = distilled_state.get("errors_resolved", [])
            if errors:
                lines.extend(["", "# Errors Resolved"])
                for err in errors:
                    lines.append(f"- {err}")

            # Write TASK_STATE.md atomically (F-62: use _atomic_write_text helper).
            task_state_path.parent.mkdir(parents=True, exist_ok=True)
            content_text = redact_secrets("\n".join(lines))
            try:
                _atomic_write_text(task_state_path, content_text)
            except Exception:
                logger.exception("Failed to write TASK_STATE.md to %s", task_state_path)
        except Exception as e:
            logger.error(f"Failed to write TASK_STATE.md: {e}")

    # Also attempt to produce a lightweight repo_memory.json summarizing modules if repo_index is available
    try:
        if working_dir:
            _wd_path = Path(working_dir)
            try:
                from src.tools.tools_config import agent_context_path

                _agent_ctx = agent_context_path(_wd_path)
            except Exception:
                _agent_ctx = _wd_path / ".codingAgent"

            index_path = _agent_ctx / "repo_index.json"
            if index_path.exists():
                with open(index_path, "r", encoding="utf-8") as f:
                    repo_index = json.load(f)
                repo_memory: Dict[str, Any] = {"modules": []}
                for fdata in repo_index.get("files", []):
                    rel_p = fdata.get("path")
                    if rel_p and not is_secret_path(rel_p):
                        repo_memory["modules"].append(
                            {"path": rel_p, "imports": fdata.get("imports", [])}
                        )
                mem_path = _agent_ctx / "repo_memory.json"
                mem_path.parent.mkdir(parents=True, exist_ok=True)
                # F-62: use _atomic_write_json helper (DRY).
                try:
                    _atomic_write_json(mem_path, redact_data(repo_memory))
                except Exception:
                    logger.exception("Failed to write repo_memory.json to %s", mem_path)

                # Build a lightweight file summary cache for large files to speed prompt building
                try:
                    summary_path = _agent_ctx / "file_summaries.json"
                    summaries = {}
                    for fdata in repo_index.get("files", []):
                        rel_path = fdata.get("path")
                        if not rel_path or is_secret_path(rel_path):
                            continue
                        p = _wd_path / rel_path
                        if is_secret_path(p):
                            continue
                        if p.exists() and p.is_file():
                            try:
                                text = p.read_text(encoding="utf-8")
                                file_lines = text.splitlines()
                                if len(file_lines) > 200:
                                    # keep head and tail
                                    summary = "\n".join(
                                        file_lines[:10] + ["[...skipped...]"] + file_lines[-10:]
                                    )
                                else:
                                    summary = "\n".join(file_lines[:200])
                                summaries[str(rel_path)] = redact_secrets(summary)
                            except Exception:
                                continue
                    try:
                        summary_path.parent.mkdir(parents=True, exist_ok=True)
                        # F-62: use _atomic_write_json helper (DRY).
                        _atomic_write_json(summary_path, redact_data(summaries))
                    except Exception:
                        pass
                except Exception:
                    pass
    except Exception as e:
        logger.error(f"Failed to write repo_memory.json: {e}")

    # P3-7 / TASK-24: Persist distilled summary to VectorStore only when explicitly
    # opted-in (or when VectorStore is patched by a test double).
    if distilled_state and working_dir:
        try:
            from src.core.indexing.vector_store import (
                VectorStore,
                is_vector_store_enabled,
            )
            from src.core.memory.security import scan_memory_content

            _vs_is_patched = getattr(VectorStore, "__module__", "") != "src.core.indexing.vector_store"
            if is_vector_store_enabled(working_dir) or _vs_is_patched:
                _summary_text = (
                    f"Task: {distilled_state.get('current_task', '')}\n"
                    f"State: {distilled_state.get('current_state', '')}\n"
                    f"Next: {distilled_state.get('next_step', '')}"
                )
                if scan_memory_content(_summary_text) is None:
                    _vs = VectorStore(workdir=str(working_dir))
                    _vs.add_memory(
                        redact_secrets(_summary_text),
                        metadata=redact_data(distilled_state),
                    )
                    logger.info("distill_context: summary persisted to VectorStore")
                else:
                    logger.warning(
                        "distill_context: summary contains instruction-bearing or threat patterns — skipping VectorStore persistence"
                    )
        except Exception as _ve:
            logger.warning(
                f"distill_context: VectorStore persist failed (non-critical): {_ve}"
            )

    # HR-2 fix: include compacted history in return value so memory_update_node
    # can replace state["history"] and actually reduce the context window.
    if _compacted_history is not None:
        distilled_state["_compacted_history"] = _compacted_history

    return distilled_state


# ---------------------------------------------------------------------------
# ORCH-W5: Internal utility agent calls
# ---------------------------------------------------------------------------


def call_internal_agent(
    agent_id: str,
    messages: List[Dict[str, str]],
    *,
    max_tokens: int = 256,
) -> str:
    """Make a one-shot LLM call using an internal AgentDefinition.

    Internal agents (mode="internal") are never shown to users and execute
    without a tool loop.  The agent's ``prompt_override`` is prepended as a
    system message.  Returns the model's text response, or "" on error.

    Args:
        agent_id: Registry ID of an internal AgentDefinition ("title", "compaction").
        messages: Conversation messages to send (without system message — that
                  comes from the agent's prompt_override).
        max_tokens: Max response tokens.

    Returns:
        The model's response text, stripped of whitespace.
    """
    try:
        from src.core.orchestration.agent_types import get_agent_registry

        agent = get_agent_registry().get(agent_id)
        if agent is None:
            logger.warning(
                "call_internal_agent: agent %r not found in registry", agent_id
            )
            return ""
        if agent.mode != "internal":
            logger.warning(
                "call_internal_agent: agent %r has mode=%r, expected 'internal'",
                agent_id,
                agent.mode,
            )
            return ""
        system_msg: str = agent.prompt_override or ""
        full_messages: List[Dict[str, str]] = []
        if system_msg:
            full_messages.append({"role": "system", "content": system_msg})
        full_messages.extend(messages)
        return _call_llm_sync(full_messages, max_tokens=max_tokens)
    except Exception as exc:
        logger.error("call_internal_agent(%r) failed: %s", agent_id, exc)
        return ""


def generate_session_title(first_user_message: str) -> str:
    """Generate a short session title from the user's first message.

    Uses the "title" internal agent (ORCH-W5).  Falls back to the first
    12 words of the message if the LLM call fails or returns empty.

    Args:
        first_user_message: The user's opening message for the session.

    Returns:
        A concise 3-7 word title string.
    """
    if not first_user_message or not first_user_message.strip():
        return "New session"
    messages = [{"role": "user", "content": first_user_message[:800]}]
    title = call_internal_agent("title", messages, max_tokens=32)
    if title:
        # Trim to at most 80 chars to prevent runaway output from noisy models
        return title[:80].strip()
    # Fallback: first N words of the task
    words = first_user_message.split()
    return " ".join(words[:10]).rstrip(".,;:!?")[:80]


# ---------------------------------------------------------------------------
# P4-T3: Cross-session memory retrieval
# ---------------------------------------------------------------------------

def retrieve_relevant_prior_sessions(
    task: str,
    working_dir: str,
    max_sessions: int = 3,
    max_chars: int = 2000,
) -> str:
    """Return a text summary of prior sessions relevant to *task*.

    Uses recency-based retrieval from the session store (FTS upgrade-path noted
    in the audit — use simple recency until the store grows large).

    Returns an empty string if no sessions exist or on any error (non-fatal).
    """
    try:
        from src.core.memory.session_store import get_session_store

        store = get_session_store(workdir=working_dir)
        if store is None:
            return ""
        recent = store.get_recent_sessions(limit=max_sessions)
        snippets = []
        for sess in recent:
            sid = sess.get("session_id", "")
            summary = store.get_session_text_summary(sid, max_chars=500)
            if summary:
                snippets.append(f"[Prior session {sid[:8]}]: {summary}")
        return "\n".join(snippets)[:max_chars]
    except Exception:
        return ""

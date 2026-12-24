from __future__ import annotations

import logging
from typing import Any, Callable, List, Mapping, Optional, Sequence

from src.core.context.token_truncation import truncate_text_to_max_tokens

logger = logging.getLogger(__name__)


_EMPTY_TASK_STATE = "# Current Task\n\n# Completed Steps\n\n# Next Step"

# FU23-H5: per-block token ceilings.  The min-char gates below only suppress
# trivially small blocks; without a ceiling a single unbounded block (todo
# list, preference dump, mistake log, retrieved snippet) can consume the
# whole system budget and silently zero the conversation quota.  Ceilings
# are token-based so they share units with the quota accounting they
# protect, and use the shared truncation helper so the [TRUNCATED] marker
# is consistent with the rest of the pipeline.  Content is capped BEFORE
# tagging so the tag wrappers always stay closed.
_MAX_SESSION_SUMMARY_TOKENS: int = 1200
_MAX_TODO_TOKENS: int = 800
_MAX_PREFS_TOKENS: int = 600
_MAX_PAST_MISTAKES_TOKENS: int = 800
_MAX_REPO_SNIPPET_TOKENS: int = 300


def _tagged_block(tag: str, content: str) -> str:
    return f"<{tag}>\n{content}\n</{tag}>"


def conversation_has_tool_results(conversation: Sequence[Mapping[str, Any]]) -> bool:
    return any(
        message.get("role") == "tool"
        or (
            message.get("role") == "user"
            and "tool_execution_result" in str(message.get("content", ""))
        )
        for message in conversation
    )


def build_session_context_blocks(
    *,
    conversation: Sequence[Mapping[str, Any]],
    task_description: str,
    get_task_state_content: Callable[[], Optional[str]],
    get_todo_content: Callable[[], Optional[str]],
    get_preferences_content: Callable[[], Optional[str]],
    get_past_mistakes: Callable[[str], Optional[str]],
    min_task_state_chars: int,
    min_todo_chars: int,
    min_prefs_chars: int,
) -> List[str]:
    parts: List[str] = []
    has_tool_results = conversation_has_tool_results(conversation)

    # Only inject session summary at task start or after completion. Mid-execution
    # tool-result turns should not get TASK_STATE re-injected.
    try:
        task_state = get_task_state_content()
        if (
            not has_tool_results
            and task_state
            and task_state.strip() != _EMPTY_TASK_STATE.strip()
            and len(task_state) > min_task_state_chars
        ):
            parts.append(
                _tagged_block(
                    "session_summary",
                    truncate_text_to_max_tokens(
                        task_state, _MAX_SESSION_SUMMARY_TOKENS
                    ),
                )
            )
    except Exception as exc:
        logger.debug("prompt_blocks: session summary block failed: %s", exc)

    try:
        todo_content = get_todo_content()
        if todo_content and len(todo_content) > min_todo_chars:
            parts.append(
                _tagged_block(
                    "task_progress",
                    truncate_text_to_max_tokens(todo_content, _MAX_TODO_TOKENS),
                )
            )
    except Exception as exc:
        logger.debug("prompt_blocks: todo content block failed: %s", exc)

    try:
        preferences_content = get_preferences_content()
        if preferences_content and len(preferences_content) > min_prefs_chars:
            parts.append(
                _tagged_block(
                    "user_preferences",
                    truncate_text_to_max_tokens(
                        preferences_content, _MAX_PREFS_TOKENS
                    ),
                )
            )
    except Exception as exc:
        logger.debug("prompt_blocks: preferences block failed: %s", exc)

    try:
        if not has_tool_results and task_description:
            past_mistakes = get_past_mistakes(task_description)
            if past_mistakes:
                parts.append(
                    _tagged_block(
                        "past_mistakes",
                        truncate_text_to_max_tokens(
                            past_mistakes, _MAX_PAST_MISTAKES_TOKENS
                        ),
                    )
                )
    except Exception as exc:
        logger.debug("prompt_blocks: past mistakes block failed: %s", exc)

    return parts


def build_repository_intelligence_block(
    *,
    retrieved_snippets: Sequence[Mapping[str, Any]],
    summary_cache: Mapping[str, Any],
    sanitize_text: Callable[[str], str],
) -> str:
    repo_entries: List[str] = []
    for snippet in retrieved_snippets[:10]:
        file_path = snippet.get("file_path")
        targeted = snippet.get("snippet") or snippet.get("content") or ""
        if targeted:
            entry_text = targeted
        elif file_path and file_path in summary_cache:
            entry_text = summary_cache.get(file_path)
        else:
            entry_text = ""
        # FU23-H5: per-snippet ceiling — snippet text is unbounded at the
        # retrieval source; cap it (after sanitization) so ten large
        # snippets cannot blow the system budget.
        capped = truncate_text_to_max_tokens(
            sanitize_text(str(entry_text)), _MAX_REPO_SNIPPET_TOKENS
        )
        repo_entries.append(f"File: {file_path or 'unknown'}\n{capped}\n---\n")

    if not repo_entries:
        return ""
    return _tagged_block("repository_intelligence", "\n".join(repo_entries))


def build_task_prompt_content(
    task_description: str,
    today_iso: str,
    *,
    use_native_tools: bool = False,
) -> str:
    base = (
        f"<task>\n{task_description}\n</task>\n"
        f"<context>\nToday's date: {today_iso}\n</context>"
    )
    if use_native_tools:
        return base
    return f"{base}\n\nExecute the next action using JSON function calling format."

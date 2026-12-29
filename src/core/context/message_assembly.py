from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Mapping, Sequence

logger = logging.getLogger(__name__)


def sanitize_conversation_messages(
    *,
    conversation: Sequence[Mapping[str, object]],
    sanitize_text: Callable[[str], str],
) -> List[Dict[str, Any]]:
    """Sanitize conversation messages while preserving paired structured tool turns.

    Keeps ``user`` and ``assistant`` turns (including ``tool_calls``,
    ``thinking_blocks``, and ``reasoning_content`` on assistant turns) and keeps
    ``role == 'tool'`` turns whose ``tool_call_id`` matches a preceding
    assistant ``tool_calls`` entry. Orphan ``tool`` messages without a matching
    preceding ``assistant.tool_calls`` are dropped to prevent provider HTTP 400s.
    """
    sanitized: List[Dict[str, Any]] = []
    valid_tool_call_ids: set[str] = set()

    for message in conversation:
        role = str(message.get("role") or "")
        if role == "system":
            # Legacy system-role summaries were dropped by the live prompt
            # assembler. Normalize them to the canonical user-data marker.
            try:
                from src.core.memory.compaction_marker import (
                    is_compaction_summary,
                    migrate_history,
                )

                if is_compaction_summary(message):
                    canonical = migrate_history([message])[0]
                    sanitized.append(
                        {
                            "role": "assistant",
                            "content": sanitize_text(str(canonical.get("content", ""))),
                        }
                    )
            except Exception:
                pass
            continue
        if role == "user":
            sanitized.append(
                {
                    "role": "user",
                    "content": sanitize_text(str(message.get("content", ""))),
                }
            )
        elif role == "assistant":
            entry: Dict[str, Any] = {
                "role": "assistant",
                "content": sanitize_text(str(message.get("content", "") or "")),
            }
            raw_tcs = message.get("tool_calls")
            if isinstance(raw_tcs, list) and raw_tcs:
                clean_tcs: List[Dict[str, Any]] = []
                for tc in raw_tcs:
                    if isinstance(tc, Mapping):
                        tc_dict = dict(tc)
                        tc_id = str(tc_dict.get("id") or "")
                        if tc_id:
                            valid_tool_call_ids.add(tc_id)
                        clean_tcs.append(tc_dict)
                if clean_tcs:
                    entry["tool_calls"] = clean_tcs
            raw_tb = message.get("thinking_blocks")
            if isinstance(raw_tb, list) and raw_tb:
                entry["thinking_blocks"] = list(raw_tb)
            if message.get("reasoning_content"):
                entry["reasoning_content"] = str(message["reasoning_content"])
            sanitized.append(entry)
        elif role == "tool":
            tc_id = str(message.get("tool_call_id") or "")
            if tc_id and tc_id in valid_tool_call_ids:
                tool_entry: Dict[str, Any] = {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": sanitize_text(str(message.get("content", "") or "")),
                }
                if message.get("name"):
                    tool_entry["name"] = str(message["name"])
                sanitized.append(tool_entry)

    return sanitized


def _group_for_quota_truncation(
    conversation: Sequence[Mapping[str, Any]],
) -> List[List[Dict[str, Any]]]:
    """Group ``assistant(tool_calls)`` with its immediately following ``tool`` results."""
    groups: List[List[Dict[str, Any]]] = []
    i = 0
    n = len(conversation)
    while i < n:
        msg = dict(conversation[i])
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            grp = [msg]
            j = i + 1
            while j < n and conversation[j].get("role") == "tool":
                grp.append(dict(conversation[j]))
                j += 1
            groups.append(grp)
            i = j
        else:
            groups.append([msg])
            i += 1
    return groups


def _group_token_count(
    grp: Sequence[Mapping[str, Any]], token_estimator: Callable[[str], int]
) -> int:
    return sum(token_estimator(json.dumps(m, default=str)) for m in grp)


def _sent_token_count(
    grp: Sequence[Mapping[str, Any]], token_estimator: Callable[[str], int]
) -> int:
    """Tokens that reach the model (FA26-18).

    Except on Basalt (FA26-35), ``reasoning_content`` is removed from earlier
    turns; there the server's own count starts the compaction.
    Counting it dropped old steps although the prompt was far below the limit.
    """
    return _group_token_count(
        [{k: v for k, v in m.items() if k != "reasoning_content"} for m in grp],
        token_estimator,
    )


#: FA26-4 step 2: never shrink a message body below this many chars, and
#: mark every shortened body so the model (and auditors) can tell.
_SHRINK_FLOOR_CHARS: int = 128
_SHRINK_MARKER: str = "\n…[FA26-4: content truncated to fit the conversation quota]"


def _shrink_group_contents(
    grp: List[Dict[str, Any]],
    conversation_quota: int,
    token_estimator: Callable[[str], int],
) -> None:
    """FA26-4 step 2: shorten message contents until *grp* fits the quota.

    Messages are never removed: an assistant ``tool_calls`` entry must keep
    its result message (pair integrity) and the model must still see that
    the call happened.  Only ``content`` strings are shortened, halving the
    longest body each round down to :data:`_SHRINK_FLOOR_CHARS` (strictly
    decreasing, so the loop terminates).  ``thinking_blocks`` are left
    alone (card trap).
    """

    def _body_len(content: str) -> int:
        if content.endswith(_SHRINK_MARKER):
            return len(content) - len(_SHRINK_MARKER)
        return len(content)

    while _group_token_count(grp, token_estimator) > conversation_quota:
        candidates = [m for m in grp if isinstance(m.get("content"), str)]
        if not candidates:
            break
        longest = max(candidates, key=lambda m: _body_len(str(m["content"])))
        body = _body_len(str(longest["content"]))
        if body <= _SHRINK_FLOOR_CHARS:
            break  # everything is at the floor; shrinking cannot converge
        target = max(_SHRINK_FLOOR_CHARS, body // 2)
        # target < body always, so the slice never reaches into a marker
        # appended by an earlier round (markers sit at position >= body).
        longest["content"] = str(longest["content"])[:target] + _SHRINK_MARKER


def truncate_conversation_to_quota(
    *,
    conversation: Sequence[Mapping[str, Any]],
    conversation_quota: int,
    token_estimator: Callable[[str], int],
) -> List[Dict[str, Any]]:
    truncated: List[Dict[str, Any]] = []
    if conversation_quota <= 0 or not conversation:
        if conversation_quota <= 0 and conversation:
            # FU23-H5: the drop used to be fully silent.  ContextBuilder
            # reserves a minimum quota and trims the system prompt first;
            # reaching here means even that could not honor the floor.
            logger.warning(
                "message_assembly: conversation quota is %d with %d message(s) "
                "pending; entire history dropped (FU23-H5)",
                conversation_quota,
                len(conversation),
            )
        return truncated

    groups = _group_for_quota_truncation(conversation)

    # FA26-4 (audit 2026-12-26): one oversized turn used to erase the whole
    # conversation -- the fit loop below breaks at the first group that does
    # not fit, even when that group is the newest one.  Two shrink steps run
    # before the loop:
    #
    # 1. any group larger than quota // 4 sheds its ``reasoning_content``
    #    (the faceoff's 200,919-token reasoning generation was re-sent on
    #    every turn); ``thinking_blocks`` are left alone (card trap).
    # 2. if the NEWEST group still exceeds the quota and carries
    #    ``tool_calls``, its contents are shortened.  Only tool_calls groups
    #    are shrunk: shrinking an arbitrary oversized message would keep
    #    text the prompt-cache budget pin expects dropped entirely.
    shed_threshold = conversation_quota // 4
    for grp in groups:
        if _group_token_count(grp, token_estimator) > shed_threshold:
            for msg in grp:
                if msg.get("reasoning_content"):
                    msg.pop("reasoning_content")
                    logger.info(
                        "message_assembly: shed reasoning_content from an "
                        "oversized conversation group (FA26-4)"
                    )

    if groups:
        newest = groups[-1]
        if _sent_token_count(newest, token_estimator) > conversation_quota and any(
            m.get("tool_calls") for m in newest
        ):
            _shrink_group_contents(newest, conversation_quota, token_estimator)

    total_tokens = 0
    dropped_groups = 0
    for idx in range(len(groups) - 1, -1, -1):
        grp = groups[idx]
        grp_tokens = _sent_token_count(grp, token_estimator)
        if total_tokens + grp_tokens <= conversation_quota:
            truncated = grp + truncated
            total_tokens += grp_tokens
        else:
            dropped_groups = idx + 1
            break
    if dropped_groups:
        # FA26-4 card rule: drops are never silent.
        logger.warning(
            "message_assembly: FA26-4 dropped %d of %d conversation group(s) "
            "that did not fit quota %d (kept %d message(s))",
            dropped_groups,
            len(groups),
            conversation_quota,
            len(truncated),
        )
    return truncated


def _mark_earlier_tasks(messages: List[Dict[str, Any]]) -> None:
    """Send an earlier message of the user as it was sent before, with its marks.

    Without them the text changes one step later, and the server reads everything after it again.
    """
    from src.core.memory.compaction_marker import is_compaction_summary

    for message in messages[:-1]:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, str) or not content or "<task>" in content:
            continue
        if not content.startswith("<turn_state>") and not is_compaction_summary(message):
            message["content"] = f"<task>\n{content}\n</task>"


def append_task_message(
    *,
    built_messages: List[Dict[str, Any]],
    truncated_conversation: Sequence[Mapping[str, Any]],
    task_prompt_content: str,
    use_native_tools: bool = False,
) -> List[Dict[str, Any]]:
    messages = list(built_messages)
    messages.extend(dict(message) for message in truncated_conversation)
    if use_native_tools:
        _mark_earlier_tasks(messages)

    if truncated_conversation and truncated_conversation[0].get("role") == "assistant":
        messages.insert(1, {"role": "user", "content": task_prompt_content})
        return messages

    # Structured native tool history ending with role == 'tool': never append a
    # duplicate <task> user prompt after a tool result (preserves KV prefix!).
    if messages and messages[-1].get("role") == "tool":
        has_user = any(m.get("role") == "user" for m in messages)
        if not has_user:
            messages.insert(1, {"role": "user", "content": task_prompt_content})
        return messages

    if not messages or messages[-1].get("role") != "user":
        messages.append({"role": "user", "content": task_prompt_content})
        return messages

    last_message = messages[-1]
    if "<task>" not in str(last_message.get("content", "")):
        if use_native_tools:
            last_message["content"] = f"<task>\n{last_message['content']}\n</task>"
        else:
            last_message["content"] = (
                f"<task>\n{last_message['content']}\n</task>\n\n"
                "Execute the next action using JSON function calling format."
            )
    return messages

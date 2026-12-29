"""SSE stream consumer for OpenAI-compatible and reasoning LLM responses.

Extracted from ``src/core/inference/llm_manager.py`` (TASK-43).
"""

from __future__ import annotations

import json
import logging
from typing import Any, List, Optional

from src.core.security.redaction import redact_secrets

from src.core.inference.streaming import (
    StreamedTurnAccumulator,
    StreamedTurnText,
    decode_sse_line,
    extract_stream_deltas,
    finalize_stream,
    parse_sse_chunk,
    publish_stream_chunk,
    split_thinking_content,
    stream_closed,
)

_fallback_logger = logging.getLogger("coding_agent")
_MOST_OTHER_LINES = 100_000


def _whole_answer(lines: List[Any]) -> Optional[StreamedTurnText]:
    """The answer of a server that ignored ``stream`` and sent one complete JSON object."""
    try:
        body = json.loads(b"\n".join(line if isinstance(line, bytes) else str(line).encode() for line in lines))
        choice = body["choices"][0]
        message = choice["message"]
        text = str(message.get("content") or "")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    usage = StreamedTurnAccumulator()
    usage.feed_chunk({"usage": body.get("usage")})
    thought = str(message.get("reasoning_content") or "")
    calls = message.get("tool_calls") or []
    return StreamedTurnText(
        text if text.strip() or calls else thought, tool_calls=calls, reasoning_content=thought,
        finish_reason=str(choice.get("finish_reason") or "stop"), usage=usage.usage,
    )


def consume_sse_stream(
    raw_response: Any,
    model: Optional[str] = None,
    *,
    logger: Any = None,
) -> StreamedTurnText:
    """Iterate an OpenAI-compatible SSE stream and return accumulated text plus error state.

    Three reasoning-detection sources are tried in order:
      1. ``delta.reasoning_content`` / ``delta.thinking`` -- structured field.
      2. ``<think>`` / ``</think>`` tag split inside ``delta.content``.
      3. ``delta.is_reasoning`` boolean flag (some providers).
    """
    log = logger if logger is not None else _fallback_logger
    try:
        from src.core.orchestration.event_bus import get_event_bus

        bus = get_event_bus()
    except Exception:
        bus = None

    model_id = model or ""
    try:
        from src.core.inference.thinking_utils import is_reasoning_model as _is_rm

        tag_split_enabled = _is_rm(model_id)
    except Exception:
        tag_split_enabled = False

    inside_think = False
    accumulated: List[str] = []
    turn_acc = StreamedTurnAccumulator()
    utf8_carry = bytearray()
    tag_buffer: List[str] = []
    error: Optional[str] = None
    saw_done = False
    other_lines: List[Any] = []

    def _publish_chunk(chunk: str, is_reasoning: bool) -> None:
        if is_reasoning and chunk:
            turn_acc.record_reasoning(chunk)
        publish_stream_chunk(bus=bus, chunk=chunk, is_reasoning=is_reasoning)

    def _fail(message: str) -> None:
        nonlocal error
        if error is None:
            error = message

    try:
        for raw_line in raw_response.iter_lines():
            if stream_closed():
                _fail("Stream cancelled")
                break
            data = decode_sse_line(raw_line, carry=utf8_carry)
            if data is None:
                if raw_line and not accumulated and len(other_lines) < _MOST_OTHER_LINES:
                    other_lines.append(raw_line)
                continue
            if data == "[DONE]":
                saw_done = True
                break
            chunk = parse_sse_chunk(data)
            if chunk is None:
                _fail("malformed SSE data line: expected a JSON object")
                break
            if chunk.get("error") or chunk.get("type") == "error":
                _fail("Provider reported an error during the stream")
                break
            # Anthropic streams terminate with `event: message_stop` /
            # `data: {"type":"message_stop"}`, not OpenAI's `[DONE]` marker.
            if chunk.get("type") == "message_stop":
                saw_done = True
                break
            turn_acc.feed_chunk(chunk)
            extracted = extract_stream_deltas(chunk)
            if extracted is None:
                continue

            delta, reasoning_delta, content_delta = extracted
            used_original_content = False

            if not reasoning_delta:
                (
                    split_reasoning,
                    content_delta,
                    inside_think,
                    prepublished_text,
                    used_original_content,
                ) = split_thinking_content(
                    content_delta=content_delta,
                    inside_think=inside_think,
                    tag_split_enabled=tag_split_enabled,
                    publish_chunk=_publish_chunk,
                    tag_buffer=tag_buffer,
                )
                if prepublished_text:
                    accumulated.extend(prepublished_text)
                if split_reasoning:
                    reasoning_delta = split_reasoning

            if reasoning_delta:
                _publish_chunk(reasoning_delta, True)

            token_text = (
                content_delta
                if content_delta
                else (
                    delta.get("content") or ""
                    if not reasoning_delta and not used_original_content
                    else ""
                )
            )
            if token_text:
                accumulated.append(token_text)
                _publish_chunk(token_text, False)
        if error is None and not saw_done and not accumulated and (whole := _whole_answer(other_lines)) is not None:
            if whole.reasoning_content:
                _publish_chunk(whole.reasoning_content, True)
            return whole
        if error is None and not saw_done:
            _fail("SSE stream ended before a terminal marker")
        if tag_buffer:
            trailing = "".join(tag_buffer)
            tag_buffer.clear()
            if trailing:
                if inside_think:
                    _publish_chunk(trailing, True)
                else:
                    accumulated.append(trailing)
                    _publish_chunk(trailing, False)
    except Exception as exc:
        safe_error = redact_secrets(f"{type(exc).__name__}: {exc}")[:500]
        _fail(safe_error)
        log.warning("_consume_sse_stream: stream iteration error: %s", safe_error)
    finally:
        close = getattr(raw_response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                _fail("Failed to close provider stream")

    full_text = finalize_stream(bus=None if error else bus, accumulated=accumulated)
    finish_reason = "error" if error else (turn_acc.finish_reason or "stop")
    return StreamedTurnText(
        full_text,
        tool_calls=[] if error else turn_acc.build_tool_calls(),
        thinking_blocks=turn_acc.build_thinking_blocks(),
        reasoning_content=turn_acc.reasoning_content,
        finish_reason=finish_reason,
        usage=turn_acc.usage,
        error=error,
    )

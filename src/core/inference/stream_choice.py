"""Decide whether an answer is shown while the model writes it, and go on without when a server cannot do it."""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from src.core.inference.server_context import is_local_server

logger = logging.getLogger(__name__)

# Servers on the user's own computer, reached with the OpenAI protocol.
_LOCAL = {"basalt", "basalt_qwen_abliterated", "strata", "llama_server", "mlx", "mlx_lm", "ollama", "litellm"}
_CANNOT_STREAM = ("terminal marker", "malformed SSE", "'status_code': 400", "'status_code': 404", "'status_code': 422", "'status_code': 501")


def wants_stream(orchestrator: Any, provider: str | None, tools: Any) -> bool:
    """``stream_responses`` is set by the interface: True for every server of this kind, "auto" for local ones.

    Without native tools the calls stand in the text; showing them half written helps nobody.
    """
    choice = getattr(orchestrator, "stream_responses", False)
    name = (provider or "").lower()
    entry = getattr(getattr(orchestrator, "adapter", None), "provider", None)
    if isinstance(entry, dict) and name != "openai_compat" and (entry.get("own") is True or is_local_server(entry.get("base_url"))):
        name = "litellm"  # a server that the user added speaks the same protocol
    if choice is True:
        return name == "openai_compat" or (name in _LOCAL and bool(tools))
    return choice == "auto" and name in _LOCAL and bool(tools) and getattr(orchestrator, "_no_stream", False) is not True


async def call_with_stream(call: Callable[..., Awaitable[Any]], options: dict[str, Any], orchestrator: Any) -> Any:
    """Call the model; a server that cannot stream is asked once more in the usual way, and from then on only so."""
    if not options.get("stream") or getattr(orchestrator, "stream_responses", False) != "auto":
        return await call(**options)
    response = await call(**options, stream_options={"include_usage": True})
    if not isinstance(response, dict) or response.get("ok") is not False or str(response.get("text") or "").strip():
        return response
    error = f"{response.get('error')} {response.get('raw')}"
    if not any(sign in error for sign in _CANNOT_STREAM):
        return response
    logger.info("the server does not stream; answers are shown when they are complete")
    orchestrator._no_stream = True
    return await call(**{key: value for key, value in options.items() if key != "stream"})

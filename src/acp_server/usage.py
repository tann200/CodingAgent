"""N7 item 3: the context size over the protocol.

After each call of the model one ``usage_update``: how much of the context
window the run has in use, and how large the window is — never a
percentage.  Both from the same source as ``context_in_use()`` shows the
terminal (``src/core/inference/context_in_use.py``'s route): the size from
the effective route of the provider and model that answered, the used count
from the token budget the run keeps — the one ``token.budget.update``
reports and the terminal's token display reads.

A model call that cannot be measured says nothing: no event, no update.
Setup and teardown ride the run's subscription list: every handler appended
to ``server._tool_handlers`` is unsubscribed by
``tool_events.teardown_tool_events``.
"""
from __future__ import annotations

from typing import Any


def _used_tokens(server: Any) -> int:
    """The tokens the run has in use, from the token budget it keeps."""
    orchestrator = server._orchestrator
    monitor = getattr(orchestrator, "token_monitor", None)
    if monitor is None:
        return 0
    from src.core.memory.session_ids import resolve_session_id

    session_id = resolve_session_id(
        getattr(orchestrator, "_current_task_id", None), context="acp-usage"
    )
    budget = monitor.get_budget(session_id)
    used = getattr(budget, "used_tokens", 0)
    return int(used) if isinstance(used, int) and used > 0 else 0


def _window_size(server: Any, payload: Any) -> int:
    """The context window size, from the same source as ``context_in_use()``."""
    from src.core.inference.effective_route import build_effective_route

    info = payload if isinstance(payload, dict) else {}
    provider = str(info.get("provider") or "").strip() or None
    model = str(info.get("model") or "").strip() or None
    orchestrator = server._orchestrator
    workdir = getattr(orchestrator, "working_dir", None) or server._workdir
    route = build_effective_route(workdir, provider=provider, model=model)
    value = str(getattr(route.context, "value", "") or "").strip()
    return int(value) if value.isdigit() else 0


def setup_usage(server: Any) -> None:
    """Subscribe the usage bridge for one run (the N2 subscription pattern)."""
    from acp import schema

    orchestrator = server._orchestrator
    if orchestrator is None:
        return

    def _handler(payload: Any) -> None:
        try:
            update = schema.UsageUpdate(
                session_update="usage_update",
                used=_used_tokens(server),
                size=_window_size(server, payload),
            )
        except Exception:
            return  # a model call that cannot be measured says nothing
        server._emit(server._session_id or "", update)

    try:
        orchestrator.event_bus.subscribe("model.response", _handler)
        server._tool_handlers.append(("model.response", _handler))
    except Exception:
        pass


__all__ = ["setup_usage"]

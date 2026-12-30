"""The one answer to "how much context does a run have?" (TUI-23).

The sidebar, the settings, ``/status``, ``codingagent status`` and ``doctor`` show this
size and say where it comes from: the limit of the user for the model, else what the
server says, else the settings, else an assumption.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping, Optional

from src.core.inference.effective_route import EffectiveRoute, RouteField

WORDS = {
    "user_limit": "your limit",
    "server": "from the server",
    "bundled_catalog": "from the settings",
    "policy_default": "assumed, not reported",
}


def _limit(limits: Any, model: str) -> int:
    wanted = model.strip().lower()
    if not isinstance(limits, Mapping):
        return 0
    found = next((size for name, size in limits.items() if str(name).strip().lower() == wanted), 0)
    return found if isinstance(found, int) and not isinstance(found, bool) and found > 0 else 0


def context_field(served: Optional[int], limits: Any, model: str, requested: RouteField) -> RouteField:
    """*served* is what the server has, or the part of it that the limit left."""
    limit = _limit(limits, model)
    if limit and (not served or limit <= served):
        return RouteField(str(limit), "user_limit", WORDS["user_limit"])
    if served:
        return RouteField(str(served), "server", WORDS["server"])
    return RouteField(requested.value, requested.source, WORDS.get(requested.source, "unknown"))


def ask_the_server(route: EffectiveRoute) -> EffectiveRoute:
    """The same route with the size that the local server reports now; other servers are not asked."""
    from src.core.inference.server_context import served_size

    if route.served_context or not route.endpoint.value or not route.model.value:
        return route
    address = route.endpoint.value.rstrip("/")
    served = served_size(f"{address}/models" if address.endswith("/v1") else f"{address}/v1/models", route.model.value)
    return with_served(route, served) if served else route


def with_served(route: EffectiveRoute, served: int) -> EffectiveRoute:
    field = context_field(served, route.context_limits, route.model.value, route.requested_context)
    return replace(route, served_context=served, context=field)


def in_words(field: Mapping[str, Any]) -> str:
    """``40,960 tokens (from the server)``, or nothing."""
    size = str(field.get("value") or "")
    return f"{int(size):,} tokens ({field.get('detail') or 'unknown'})" if size.isdigit() else ""


__all__ = ["WORDS", "ask_the_server", "context_field", "in_words", "with_served"]

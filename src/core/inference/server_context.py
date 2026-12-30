"""How much context a local server offers, and how a run divides it (FA26-32).

The owner sets up the model and its context on the server, so the size that the
server reports is the limit, for every model.  ``modelContextLimits`` in the
provider entry can set a smaller one.  From the size follow, in this order:

* compaction, which keeps facts and notes, starts first;
* old tool results are cleared only above that, as a safety net;
* the prompt always leaves room for the answer.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_TIMEOUT_S = 3.0


def is_local_server(url: Optional[str]) -> bool:
    """True for this computer and private networks; other servers are not asked."""
    host = (urlparse(str(url or "")).hostname or "").lower()
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private


def runs_here(orchestrator: Any) -> bool:
    """The model of this run is on this computer or in the own network, whatever the server is called."""
    entry = getattr(getattr(orchestrator, "adapter", None), "provider", None)
    return isinstance(entry, dict) and is_local_server(entry.get("base_url"))


def _fetch_models(url: str, headers: Mapping[str, str]) -> List[Dict[str, Any]]:
    import requests

    response = requests.get(url, headers=dict(headers), timeout=_TIMEOUT_S)
    response.raise_for_status()
    data = response.json()
    rows = data.get("data") if isinstance(data, dict) else data
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _positive(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def size_from_row(row: Mapping[str, Any]) -> int:
    """The loaded size in one ``/models`` row: Basalt, llama.cpp or vLLM."""
    meta = row.get("meta")
    loaded = _positive(meta.get("n_ctx")) if isinstance(meta, dict) else 0
    return loaded or _positive(row.get("context_length")) or _positive(row.get("max_model_len"))


def working_size(model: str, served: int, limits: Any = None) -> int:
    """The part of *served* that a run uses. A limit of the user also holds when the server did not say; else 0."""
    chosen = 0
    if isinstance(limits, dict):
        wanted = model.strip().lower()
        chosen = next((_positive(v) for k, v in limits.items() if str(k).strip().lower() == wanted), 0)
    return min(chosen, served) if chosen and served > 0 else chosen or max(served, 0)


def served_size(url: Optional[str], model: str, headers: Optional[Mapping[str, str]] = None) -> int:
    """Ask the server at *url* for the size of *model*; 0 when unknown."""
    if not url or not model or not is_local_server(url):
        return 0
    wanted = model.strip().lower()
    try:
        rows = _fetch_models(url, headers or {})
        return next((size_from_row(r) for r in rows if str(r.get("id") or "").strip().lower() == wanted), 0)
    except Exception as exc:  # server down or an unknown answer: keep the defaults
        logger.debug("server_context: no size from %s: %s", url, exc)
        return 0


def _room_for_prompt(size: int, tier: str) -> int:
    """What a prompt may use of *size*: the answer and a small margin stay free."""
    from src.core.inference.model_output_caps import resolve_tier_output_cap

    return int((size - min(resolve_tier_output_cap(tier), size // 4)) * 0.95)


def _sizes(orchestrator: Any) -> Tuple[int, int]:
    """``(server, working)`` size; zeros when no local server reported one."""
    from src.core.inference.provider_context import _load_active_context_length

    served = _positive(getattr(getattr(orchestrator, "adapter", None), "context_window", 0))
    return (served, min(_load_active_context_length(), served)) if served else (0, 0)


def compaction_ratio(orchestrator: Any, ratio: float, size: int, tier: str) -> float:
    """The trigger *ratio*, lowered where the answer needs the space above it."""
    if size <= 0 or not _sizes(orchestrator)[0]:
        return ratio
    return min(ratio, 0.9 * _room_for_prompt(size, tier) / size)


def prompt_budget(orchestrator: Any, tier: str) -> Tuple[int, int]:
    """``(budget, most tokens of old results kept)`` for building one prompt."""
    from src.core.inference.provider_context import get_context_budget

    served, working = _sizes(orchestrator)
    if not served:
        return get_context_budget(model_tier=tier), 40_000
    budget = min(_room_for_prompt(served, tier), int(working * 1.25))
    pictures = getattr(orchestrator, "_picture_tokens", 0)
    if isinstance(pictures, int):
        budget = max(budget // 2, budget - pictures)
    return budget, budget


def clearing_share(orchestrator: Any, tier: str) -> Optional[float]:
    """Share of the budget at which old results are cleared; ``None``: the default.

    Clearing writes no notes, so it stays above the start of the compaction (FA26-36).
    """
    served, working = _sizes(orchestrator)
    if not served:
        return None
    budget, _most = prompt_budget(orchestrator, tier)
    return min(0.95 * budget, 0.9 * working) / budget


class ServerContextMixin:
    """Adds ``get_loaded_context_length`` to an OpenAI-compatible adapter."""

    context_window: int

    def get_loaded_context_length(self, model_name: Optional[str] = None) -> int:
        """Working context size for *model_name*; also stores the server's own size."""
        model = str(model_name or getattr(self, "default_model", None) or "")
        endpoints = self._models_endpoints()  # type: ignore[attr-defined]
        served = served_size(endpoints[0] if endpoints else None, model, self._headers())  # type: ignore[attr-defined]
        if endpoints and is_local_server(endpoints[0]):
            self.context_window = served
        provider = getattr(self, "provider", None)
        limits = provider.get("model_context_limits") if isinstance(provider, dict) else None
        return working_size(model, served, limits)

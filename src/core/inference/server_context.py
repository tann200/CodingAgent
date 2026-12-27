"""How much context a local server offers, and how much of it a run uses (FA26-32).

Two numbers, on purpose:

* the *server's* size is a hard limit; the answer length is checked against it;
* the *working* size decides when the history is shortened.  Small models lose
  track in very long histories, so it is capped per tier.  ``modelContextLimits``
  in the provider entry sets another cap for one model.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

#: Working size per policy tier.  nano and compact keep the size they had when it
#: was fixed; a larger one needs its own benchmark (SM-8).
WORKING_CONTEXT: Dict[str, int] = {
    "nano": 16_384,
    "compact": 32_768,
    "standard": 128_000,
    "frontier": 200_000,
}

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
    """The part of *served* that a run uses; 0 when the server did not say."""
    if served <= 0:
        return 0
    chosen = 0
    if isinstance(limits, dict):
        wanted = model.strip().lower()
        chosen = next((_positive(v) for k, v in limits.items() if str(k).strip().lower() == wanted), 0)
    if not chosen:
        from src.core.orchestration.graph.runtime_policy import resolve_policy_tier

        chosen = WORKING_CONTEXT.get(resolve_policy_tier(model), WORKING_CONTEXT["compact"])
    return min(chosen, served)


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


def prompt_budget(orchestrator: Any, tier: str) -> Tuple[int, int]:
    """``(budget, most tokens of old results kept)`` for building one prompt.

    Old results are cleared at a share of the budget, without notes.  When the
    server has room beyond the working size, a 35B run counts that room, so that
    compaction, which keeps facts and notes, comes first (FA26-36).
    """
    from src.core.inference.provider_context import get_context_budget

    budget = get_context_budget(model_tier=tier)
    served = _positive(getattr(getattr(orchestrator, "adapter", None), "context_window", 0))
    # 1.7 x the working size puts the 46% step above the 78% compaction trigger.
    wider = int(served * 0.75)
    if tier != "standard" or wider < 1.7 * WORKING_CONTEXT["standard"]:
        return budget, 40_000
    return wider, wider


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

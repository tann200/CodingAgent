"""Use the model that the local server really has (FA26-68).

The bundled default names one model.  After another one is loaded on the server, a run
asked for a model that is not there.  Only servers on this computer or in the private
network are asked, and an answer that does not come changes nothing.
"""

from __future__ import annotations

import logging
from typing import Any, List, Optional, Tuple

logger = logging.getLogger(__name__)


def served_names(adapter: Any) -> List[str]:
    """The model ids the adapter's endpoint really lists.

    ``[]`` when the endpoint is unknown, when the server is on the internet,
    or when no answer comes — the caller changes nothing then.
    """
    try:
        from src.core.inference.model_discovery import sanitize_model_ids
        from src.core.inference.server_context import _fetch_models, is_local_server

        endpoints = adapter._models_endpoints()
        if not endpoints or not is_local_server(endpoints[0]):
            return []
        return sanitize_model_ids(
            [str(row.get("id") or "") for row in _fetch_models(endpoints[0], adapter._headers())]
        )
    except Exception as exc:  # no server, or one that lists nothing
        logger.debug("served_model: %s", type(exc).__name__)
        return []


def choose(wanted: str, served: List[str], named_by_user: bool) -> Tuple[str, str]:
    """``(model, note for the user)``; the note is empty when there is nothing to say."""
    key = wanted.strip().lower()
    for name in served:
        if name.lower() == key:
            return name, ""
    if not served:
        return wanted, ""
    offered = ", ".join(served[:10])
    if named_by_user:
        alike = [name for name in served if key in name.lower()]
        if len(alike) == 1:
            return alike[0], f"Using the model {alike[0]}."
        return wanted, f"The server does not list the model {wanted}. It offers: {offered}"
    if len(served) == 1:
        return served[0], f"Using the model {served[0]}, the only one on the server."
    return wanted, f"The server does not have the default model {wanted}. Choose one with --model: {offered}"


def model_for_run(provider: Optional[str], model: Optional[str]) -> Tuple[Optional[str], str]:
    """The model for a headless run: *model*, or ``None`` to keep the default."""
    from src.core.inference.llm_manager import get_provider_manager
    from src.core.inference.provider_config import canonical_provider_name

    try:
        manager = get_provider_manager()
        adapter = manager.get_provider(canonical_provider_name(provider)) if provider else manager.get_active_adapter()
        if adapter is None:
            return model, ""
        default = str(getattr(adapter, "default_model", None) or "")
        if not (model or default):
            return model, ""
        served = served_names(adapter)
    except Exception as exc:  # no server, or one that lists nothing
        logger.debug("served_model: %s", type(exc).__name__)
        return model, ""
    chosen, note = choose(model or default, served, bool(model))
    return (chosen if model or chosen != default else None), note


__all__ = ["choose", "model_for_run", "served_names"]

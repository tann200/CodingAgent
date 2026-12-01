"""Provider lifecycle status derived truthfully from configuration and probes.

Progression:
- ``configured``: saved/bundled endpoint or credential exists; probe not yet started.
- ``checking``: background probe is actively running.
- ``reachable``: provider responded, but the selected model is not confirmed installed.
- ``model_ready``: provider responded and confirmed the selected model is available.
- ``disconnected``: unreachable or missing required hosted credential.
"""

from __future__ import annotations

from typing import Sequence


def startup_provider_status(
    *,
    provider_type: str,
    has_credential: bool,
    local_types: set[str],
    has_base_url: bool,
    probe_scheduled: bool = True,
) -> str:
    """Return a configured-but-unprobed status, never ``connected`` or ``model_ready``.

    A stored endpoint or key proves configuration only. Reachability and model
    readiness are published only after a live provider probe succeeds. A cloud
    provider without a credential is immediately ``disconnected``.
    """
    if has_credential or provider_type in local_types or has_base_url:
        return "checking" if probe_scheduled else "configured"
    return "disconnected"


def classify_probed_provider_status(
    *,
    reachable: bool,
    models: Sequence[str],
    selected_model: str = "",
) -> str:
    """Classify a live probe result into ``disconnected``, ``reachable``, or ``model_ready``."""
    if not reachable:
        return "disconnected"
    available = [str(m).strip() for m in models if str(m or "").strip()]
    if not available:
        return "reachable"
    wanted = (selected_model or "").strip()
    if not wanted or wanted in available:
        return "model_ready"
    return "reachable"

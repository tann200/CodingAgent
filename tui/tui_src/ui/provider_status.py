"""Startup provider status derived from configuration, not reachability."""

from __future__ import annotations


def startup_provider_status(
    *,
    provider_type: str,
    has_credential: bool,
    local_types: set[str],
    has_base_url: bool,
) -> str:
    """Return a configured-but-unprobed status, never ``connected``.

    A stored endpoint or key proves configuration only. Reachability is
    published later by the provider probe. A cloud provider without a
    credential is definitely unavailable.
    """
    if has_credential or provider_type in local_types or has_base_url:
        return "initializing"
    return "disconnected"

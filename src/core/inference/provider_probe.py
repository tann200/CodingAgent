from __future__ import annotations

import inspect
from typing import Any, Callable, Dict, List, Optional, Sequence

from src.core.inference._protocols import LockProtocol
from src.core.messaging.event_types import ProviderContextWindow, ProviderModelsCached, ProviderModelsEmpty, ProviderModelsList, ProviderStatusChanged


def to_ask(adapters: dict[str, Any], entries: Sequence[Any], active: Optional[str], also: Sequence[str] = ()) -> dict[str, Any]:
    """Servers on this computer that are not chosen are not asked at the start; the list of models asks them (F2).

    *also*: those that the user has just changed.
    """
    from src.core.inference.provider_config import canonical_provider_name
    from src.core.inference.server_context import is_local_server

    here = {
        canonical_provider_name(str(entry.get("name") or entry.get("type") or ""))
        for entry in entries if isinstance(entry, dict) and is_local_server(entry.get("base_url"))
    }
    kept = {key: adapter for key, adapter in adapters.items() if not active or key == active or key in also or key not in here}
    return adapters if len(kept) == len(adapters) else kept


def should_probe_provider(
    *,
    provider_config: Optional[dict],
    canonical_provider: Callable[[Any], str],
    has_credentials: bool = False,
) -> bool:
    if not provider_config:
        return True

    from urllib.parse import urlparse

    base_url = str(provider_config.get("base_url") or "").strip()
    host = ""
    if base_url:
        try:
            host = (urlparse(base_url).hostname or "").lower()
        except Exception:
            host = ""
    is_loopback = host in {"127.0.0.1", "localhost", "::1", "0.0.0.0"}  # noqa: S104 -- loopback detection membership check, not a bind
    ptype = canonical_provider(provider_config.get("type") or "")
    is_local = is_loopback or ptype in {
        "openai_compat",
        "local",
        "llama_server",
        "mlx",
        "mlx_lm",
        "litellm",
    }
    # An inactive non-local provider is skipped unless a credential is
    # available — credentials prove the user configured it deliberately, so
    # it stays probeable for live model discovery even while inactive.
    if provider_config.get("active") is False and not is_local and not has_credentials:
        return False
    return True


def determine_explicit_status(adapter: Any) -> Optional[str]:
    if not hasattr(adapter, "validate_connection"):
        return None
    validator = adapter.validate_connection
    if inspect.iscoroutinefunction(validator):
        return None
    try:
        valid = validator()
        if inspect.isawaitable(valid):
            close = getattr(valid, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
            return None
        return "connected" if valid else "disconnected"
    except Exception:
        return None


async def validate_provider_connection(*, adapter: Any) -> bool:
    if not adapter:
        return False
    try:
        if hasattr(adapter, "validate_connection"):
            result = adapter.validate_connection()
            if inspect.isawaitable(result):
                return bool(await result)
            return bool(result)
        if hasattr(adapter, "get_models_from_api"):
            try:
                response = adapter.get_models_from_api()
                if inspect.isawaitable(response):
                    response = await response
                return response is not None
            except Exception:
                return False
        return True
    except Exception:
        return False


def probe_adapter_models(
    *,
    adapter: Any,
    provider_key: str,
    extract_models_from_api_response: Callable[[object], List[str]],
) -> List[str]:
    if not hasattr(adapter, "get_models_from_api"):
        return []
    try:
        response = adapter.get_models_from_api()
    except Exception:
        response = None

    return extract_models_from_api_response(response)


def cache_probed_models(
    *,
    provider_key: str,
    models: List[str],
    provider_models_cache: Dict[str, List[str]],
    module_models_cache: Dict[str, List[str]],
    module_models_cache_time: Dict[str, float],
    model_cache_lock: LockProtocol,
    now: Callable[[], float],
) -> None:
    provider_models_cache[provider_key] = models
    with model_cache_lock:
        module_models_cache[provider_key] = models
        module_models_cache_time[provider_key] = now()


def publish_provider_probe_events(
    *,
    event_bus: Any,
    provider_key: str,
    models: Sequence[str],
    explicit_status: Optional[str],
) -> None:
    if not event_bus:
        return
    try:
        if models:
            event_bus.publish_typed(ProviderModelsList(provider=provider_key, models=list(models)))
            event_bus.publish_typed(ProviderModelsCached(provider=provider_key, models=list(models)))
            event_bus.publish_typed(ProviderStatusChanged(provider=provider_key, status=explicit_status or "connected"))
        else:
            event_bus.publish_typed(ProviderModelsEmpty(provider=provider_key))
            event_bus.publish_typed(ProviderStatusChanged(provider=provider_key, status=explicit_status or "disconnected"))
    except Exception:
        pass


def publish_unknown_provider_status(
    *, event_bus: Any, provider_key: str, explicit_status: Optional[str]
) -> None:
    if not event_bus:
        return
    try:
        event_bus.publish_typed(ProviderStatusChanged(provider=provider_key, status=explicit_status or "unknown"))
    except Exception:
        pass


def run_provider_probe_cycle(
    *,
    providers: Sequence[dict],
    providers_map: dict[str, Any],
    provider_models_cache: Dict[str, List[str]],
    module_models_cache: Dict[str, List[str]],
    module_models_cache_time: Dict[str, float],
    model_cache_lock: LockProtocol,
    now: Callable[[], float],
    event_bus: Any,
    canonical_provider: Callable[[Any], str],
    should_probe_provider_fn: Callable[..., bool],
    determine_explicit_status_fn: Callable[[Any], Optional[str]],
    probe_adapter_models_fn: Callable[..., List[str]],
    cache_probed_models_fn: Callable[..., None],
    publish_provider_probe_events_fn: Callable[..., None],
    publish_unknown_provider_status_fn: Callable[..., None],
    logger: Any,
    get_loaded_context_length_fn: Callable[[Any, Optional[str]], Any],
    set_active_context_length_fn: Callable[[Any, str], None],
    is_active_provider_fn: Callable[[str, Optional[dict]], bool],
    has_credentials_fn: Optional[Callable[[str], bool]] = None,
    remember_discovered_models_fn: Optional[Callable[[str, Any], None]] = None,
) -> None:
    for provider_key, adapter in list(providers_map.items()):
        try:
            provider_config = next(
                (
                    provider
                    for provider in providers
                    if canonical_provider(
                        provider.get("name") or provider.get("type") or ""
                    )
                    == provider_key
                ),
                None,
            )
            has_creds = False
            if has_credentials_fn is not None:
                try:
                    has_creds = bool(has_credentials_fn(provider_key))
                except Exception:
                    has_creds = False
            if not should_probe_provider_fn(
                provider_config=provider_config,
                canonical_provider=canonical_provider,
                has_credentials=has_creds,
            ):
                continue

            if not adapter:
                if not provider_models_cache.get(provider_key):
                    provider_models_cache[provider_key] = []
                if event_bus:
                    try:
                        event_bus.publish_typed(ProviderStatusChanged(provider=provider_key, status="disconnected"))
                    except Exception:
                        pass
                continue

            explicit_status = determine_explicit_status_fn(adapter)

            if hasattr(adapter, "get_models_from_api"):
                models = probe_adapter_models_fn(
                    adapter=adapter,
                    provider_key=provider_key,
                )

                if models:
                    # Merge catalog IDs behind live-reported IDs so the
                    # listing shows every bundled model too (live first).
                    # The bundled catalog is never rewritten.
                    try:
                        from src.core.inference.model_discovery import merge_models

                        catalog_ids = (provider_config or {}).get("models") or []
                        if isinstance(catalog_ids, list) and catalog_ids:
                            models = merge_models(models, catalog_ids)
                    except Exception:
                        pass
                    cache_probed_models_fn(
                        provider_key=provider_key,
                        models=models,
                        provider_models_cache=provider_models_cache,
                        module_models_cache=module_models_cache,
                        module_models_cache_time=module_models_cache_time,
                        model_cache_lock=model_cache_lock,
                        now=now,
                    )
                    if remember_discovered_models_fn is not None:
                        try:
                            remember_discovered_models_fn(provider_key, models)
                        except Exception:
                            pass
                    logger.info(
                        f"ProviderManager: cached models for {provider_key}: {models}"
                    )
                    publish_provider_probe_events_fn(
                        event_bus=event_bus,
                        provider_key=provider_key,
                        models=models,
                        explicit_status=explicit_status,
                    )
                    if event_bus:
                        try:
                            active_model = models[0] if models else ""
                            context_length = get_loaded_context_length_fn(
                                adapter, active_model
                            )
                            if context_length and context_length > 0:
                                if is_active_provider_fn(provider_key, provider_config):
                                    set_active_context_length_fn(context_length, provider_key)
                                    event_bus.publish_typed(ProviderContextWindow(provider=provider_key, model=active_model, context_window=context_length))
                        except Exception:
                            pass
                else:
                    if not provider_models_cache.get(provider_key):
                        provider_models_cache[provider_key] = []
                    publish_provider_probe_events_fn(
                        event_bus=event_bus,
                        provider_key=provider_key,
                        models=[],
                        explicit_status=explicit_status,
                    )
            else:
                if not provider_models_cache.get(provider_key):
                    provider_models_cache[provider_key] = []
                publish_unknown_provider_status_fn(
                    event_bus=event_bus,
                    provider_key=provider_key,
                    explicit_status=explicit_status,
                )
        except Exception:
            try:
                provider_models_cache[provider_key] = []
            except Exception:
                pass

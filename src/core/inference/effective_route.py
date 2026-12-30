"""Read-only projection of the effective provider/model route.

``codingagent status``, ``codingagent doctor``, the TUI startup banner, TUI
``/status``, and TUI Settings all read this projection so the route a user
sees is the route the orchestrator will request. The projection never contains
raw credentials; a key is reported only by presence and source.

Precedence reflected here matches the running provider manager:
invocation overrides (for this run only) > user preferences > bundled provider
catalog. Workspace files can influence permission mode when trusted, but
workspace provider/model/endpoint entries do not change the active adapter and
are reported as ignored rather than displayed as effective.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from src.core.config_loader import (
    UNTRUSTED_WORKSPACE_KEYS,
    resolve_project_config_paths,
)
from src.core.security.project_approval import settings_allowed
from src.core.inference import provider_config as _provider_config
from src.core.inference.provider_config import (
    apply_user_prefs_to_providers,
    canonical_provider_name,
    is_bundled_providers_config,
)

LOCAL_PROVIDER_TYPES = frozenset(
    {
        "openai_compat",
        "local",
        "mlx",
        "llama_server",
        "vllm",
        "litellm",
        "strata",
        "basalt",
    }
)

CLOUD_PROVIDER_TYPES = frozenset(
    {
        "openai",
        "anthropic",
        "gemini",
        "google",
        "groq",
        "openrouter",
        "github_copilot",
        "mistral",
        "deepseek",
        "nvidia",
    }
)

_PROVIDER_ENV_KEYS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "groq": ("GROQ_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "mistral": ("MISTRAL_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "nvidia": ("NVIDIA_API_KEY",),
}

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"})  # noqa: S104 -- loopback host detection set, not a bind
_ROUTE_WORKSPACE_KEYS = frozenset(
    {
        "provider",
        "default_provider",
        "active_provider",
        "providers",
        "model",
        "default_model",
        "base_url",
        "api_base",
    }
)
_PERMISSION_WORKSPACE_KEYS = frozenset({"permissionMode", "permission_mode"})


@dataclass(frozen=True)
class RouteField:
    """One projected value together with the layer that supplied it."""

    value: str
    source: str
    detail: str = ""


@dataclass(frozen=True)
class IgnoredOverride:
    """An override that exists on disk or in prefs but does not affect this request."""

    key: str
    source: str
    reason: str


@dataclass(frozen=True)
class EffectiveRoute:
    provider: RouteField
    model: RouteField
    endpoint: RouteField
    destination: RouteField
    requested_context: RouteField
    policy: dict[str, Any]
    permission_mode: RouteField
    trusted: bool
    credential: RouteField
    served_context: Optional[int] = None
    context: RouteField = RouteField("", "unknown")
    context_limits: dict[str, int] = field(default_factory=dict)
    ignored: tuple[IgnoredOverride, ...] = ()
    applies: dict[str, str] = field(default_factory=dict)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        def _field(item: RouteField) -> dict[str, Any]:
            return {"value": item.value, "source": item.source, "detail": item.detail}

        return {
            "provider": _field(self.provider),
            "model": _field(self.model),
            "endpoint": _field(self.endpoint),
            "destination": _field(self.destination),
            "requested_context": _field(self.requested_context),
            "served_context": self.served_context,
            "context": _field(self.context),
            "policy": dict(self.policy),
            "permission_mode": _field(self.permission_mode),
            "trusted": self.trusted,
            "credential": _field(self.credential),
            "ignored": [
                {"key": item.key, "source": item.source, "reason": item.reason}
                for item in self.ignored
            ],
            "applies": dict(self.applies),
            "error": self.error,
        }


def _default_catalog_path() -> Path:
    return _provider_config.resolve_providers_config_path(None, __file__)


def _load_catalog(path: Path) -> tuple[list[dict[str, Any]], str]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], "providers_missing"
    except (OSError, ValueError):
        return [], "providers_unreadable"
    # Canonical on-disk shape is the nested {"providers": {<id>: ...}} form;
    # normalize to flat snake_case entries via the schema boundary.  A bare
    # single-provider dict is still accepted as a one-entry list.
    try:
        from src.core.inference.provider_schema import normalize_providers_payload

        entries = normalize_providers_payload(raw)
    except Exception:
        return [], "providers_unreadable"
    return [entry for entry in entries if isinstance(entry, dict)], ""


def _load_prefs() -> tuple[Any, str]:
    from src.core.user_prefs import UserPrefs

    try:
        return UserPrefs.load(strict=True), ""
    except OSError as exc:
        # Keep the CLI/TUI usable, never overwrite the corrupt file, and report why.
        return UserPrefs.load(), str(exc) or "preferences_read_failed"


def _provider_key(entry: dict[str, Any]) -> str:
    return canonical_provider_name(str(entry.get("name") or entry.get("type") or ""))


def _first_model_name(entry: dict[str, Any]) -> str:
    models = entry.get("models") or []
    if not isinstance(models, list) or not models:
        return ""
    first = models[0]
    if isinstance(first, str):
        return first
    if isinstance(first, dict):
        return str(first.get("id") or first.get("name") or first.get("model") or "")
    return ""


def _select_entry(
    entries: list[dict[str, Any]],
    prefs: Any,
    *,
    provider_override: Optional[str] = None,
    layered_with_prefs: bool = True,
) -> tuple[Optional[dict[str, Any]], str]:
    override_key = canonical_provider_name(provider_override)
    if override_key:
        for entry in entries:
            if _provider_key(entry) == override_key:
                return entry, "invocation"
        return None, "invocation"

    if layered_with_prefs:
        selected = canonical_provider_name(prefs.selected_model_provider)
        if selected:
            for entry in entries:
                if _provider_key(entry) == selected:
                    return entry, "user_preferences"
            return None, "user_preferences"

        raw_ov = prefs.data.get("providers")
        if isinstance(raw_ov, dict):
            for entry in entries:
                pkey = _provider_key(entry)
                ov = raw_ov.get(pkey)
                if isinstance(ov, dict) and ov.get("active") is True:
                    return entry, "user_preferences"

    for entry in entries:
        if entry.get("active") is True:
            return entry, "bundled_catalog"
    return None, "none"


def _endpoint(
    entry: Optional[dict[str, Any]],
    prefs: Any,
    key: str,
    *,
    endpoint_override: Optional[str] = None,
) -> RouteField:
    if endpoint_override and endpoint_override.strip():
        return RouteField(endpoint_override.strip(), "invocation")
    if not entry:
        return RouteField("", "none", "no provider selected")
    value = str(entry.get("base_url") or entry.get("api_base") or "")
    overrides = prefs.data.get("providers")
    source = "bundled_catalog"
    if isinstance(overrides, dict):
        override = overrides.get(key)
        if not isinstance(override, dict):
            override = overrides.get(str(entry.get("type") or "").lower())
        if isinstance(override, dict) and override.get("base_url"):
            source = "user_preferences"
    if not value:
        return RouteField("", source, "provider has no endpoint")
    return RouteField(value, source)


def _parse_host(endpoint: str) -> str:
    if not endpoint:
        return ""
    try:
        from urllib.parse import urlparse

        return (urlparse(endpoint).hostname or "").lower()
    except Exception:
        return ""


def _destination(entry: Optional[dict[str, Any]], endpoint: str) -> RouteField:
    host = _parse_host(endpoint)
    if host in _LOOPBACK_HOSTS:
        return RouteField("local", "endpoint", host)
    if host:
        return RouteField("remote", "endpoint", host)
    if not entry:
        return RouteField("unknown", "none")
    provider_type = str(entry.get("type") or "").strip().lower().replace("-", "_")
    if provider_type in LOCAL_PROVIDER_TYPES:
        return RouteField("local", "bundled_catalog", f"provider type {provider_type}")
    if provider_type in CLOUD_PROVIDER_TYPES:
        return RouteField("remote", "bundled_catalog", f"provider type {provider_type}")
    return RouteField("unknown", "endpoint", "endpoint host unavailable")


def _requested_context(
    entry: Optional[dict[str, Any]], policy: dict[str, Any]
) -> RouteField:
    if entry:
        for key in ("num_ctx", "context_length", "context_window"):
            raw = entry.get(key)
            if raw is None:
                continue
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            if value > 0:
                return RouteField(str(value), "bundled_catalog", key)
    fallback = policy.get("context_window")
    if fallback:
        return RouteField(str(fallback), "policy_default", "runtime policy tier")
    return RouteField("", "unknown", "no requested context configured")


def _live_served_context(key: str) -> Optional[int]:
    if not key:
        return None
    try:
        from src.core.inference.provider_context import get_live_context_window

        value = int(get_live_context_window(key) or 0)
    except Exception:
        return None
    return value or None


def _runtime_policy(provider: str, model: str, context: str) -> dict[str, Any]:
    if not provider and not model:
        return {}
    try:
        from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy

        policy = resolve_runtime_policy(
            model=model,
            provider=provider,
            context_window=int(context or 0),
        )
        return {
            "tier": policy.policy_tier,
            "toolset": policy.toolset_name,
            "tool_limit": policy.tool_limit,
            "verification_mode": policy.verification_mode,
            "parallel_reads": policy.max_parallel_reads,
            "turn_limit": policy.turn_limit,
            "context_window": policy.context_window,
        }
    except Exception:
        return {}


def _inspect_workspace_files(
    workdir: Path,
    trusted: bool,
    *,
    permission_mode_override: Optional[str] = None,
) -> tuple[Optional[str], list[IgnoredOverride], str]:
    """Read workspace config/settings files without mutating global state.

    Returns ``(workspace_permission_mode, ignored_overrides, workspace_error)``.
    """
    from src.core.orchestration.project_settings import _PERMISSION_MODE_MAP

    ignored: list[IgnoredOverride] = []
    workspace_perm: Optional[str] = None
    workspace_error = ""

    for path in resolve_project_config_paths(
        workdir,
        include_bundled=False,
        include_user=False,
        include_legacy=True,
    ):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            ignored.append(
                IgnoredOverride(
                    key="*",
                    source=str(path),
                    reason="unreadable workspace file; original left untouched",
                )
            )
            if not workspace_error:
                workspace_error = "workspace_config_read_failed"
            continue
        if not isinstance(data, dict):
            ignored.append(
                IgnoredOverride(
                    key="*",
                    source=str(path),
                    reason="workspace config is not a JSON object; original left untouched",
                )
            )
            if not workspace_error:
                workspace_error = "workspace_config_read_failed"
            continue

        allowed = trusted and settings_allowed(path, workdir)
        for key, val in data.items():
            if not allowed and key in UNTRUSTED_WORKSPACE_KEYS | _ROUTE_WORKSPACE_KEYS:
                ignored.append(
                    IgnoredOverride(
                        key=key,
                        source=str(path),
                        reason="untrusted workspace override",
                    )
                )
                continue
            if key in _ROUTE_WORKSPACE_KEYS:
                ignored.append(
                    IgnoredOverride(
                        key=key,
                        source=str(path),
                        reason="active provider route comes from the saved selection",
                    )
                )
                continue
            if key in _PERMISSION_WORKSPACE_KEYS and isinstance(val, str):
                mapped = _PERMISSION_MODE_MAP.get(val.strip())
                if mapped:
                    if permission_mode_override:
                        ignored.append(
                            IgnoredOverride(
                                key=key,
                                source=str(path),
                                reason="overridden by invocation --permission-mode for this run only",
                            )
                        )
                    else:
                        workspace_perm = mapped

    return workspace_perm, ignored, workspace_error


def _permission_mode(
    workspace_perm: Optional[str],
    *,
    permission_mode_override: Optional[str] = None,
) -> RouteField:
    if permission_mode_override and permission_mode_override.strip():
        return RouteField(permission_mode_override.strip(), "invocation")
    try:
        from src.tools.tools_config import get_active_permission_mode

        active = get_active_permission_mode()
        if active is not None:
            return RouteField(str(getattr(active, "value", active)), "runtime")
    except Exception:
        pass
    if workspace_perm:
        return RouteField(workspace_perm, "workspace_settings")
    return RouteField("workspace_write", "default", "default permission policy")


def _credential(
    entry: Optional[dict[str, Any]],
    prefs: Any,
    key: str,
    destination: RouteField,
) -> RouteField:
    """Return credential presence and source without ever exposing secret values."""
    provider_type = (
        str(entry.get("type") or "").strip().lower().replace("-", "_")
        if entry is not None
        else key
    )

    overrides = prefs.data.get("providers")
    if isinstance(overrides, dict):
        override = overrides.get(key)
        if not isinstance(override, dict) and provider_type:
            override = overrides.get(provider_type)
        if isinstance(override, dict) and override.get("api_key"):
            return RouteField("present", "user_preferences", "saved api key")

    if entry is not None and entry.get("api_key"):
        return RouteField("present", "bundled_catalog", "catalog api key")

    if provider_type == "github_copilot" or key == "github_copilot":
        try:
            from src.core.inference.adapters import github_copilot_auth

            if github_copilot_auth.is_authenticated():
                return RouteField("present", "oauth", "github copilot token")
        except Exception:
            pass
        return RouteField("missing", "none", "github copilot login required")

    for env_var in _PROVIDER_ENV_KEYS.get(provider_type or key, ()):
        if os.getenv(env_var):
            return RouteField("present", "environment", env_var)

    if provider_type in LOCAL_PROVIDER_TYPES or destination.value == "local":
        return RouteField("not_required", "none", "local provider")

    if entry is None and not key:
        return RouteField("not_required", "none", "no provider selected")

    return RouteField("missing", "none", "credential required")


def build_effective_route(
    workdir: str | Path | None = None,
    *,
    trusted: bool | None = None,
    providers_config_path: str | Path | None = None,
    provider: str | None = None,
    model: str | None = None,
    endpoint: str | None = None,
    permission_mode: str | None = None,
) -> EffectiveRoute:
    """Project the active provider/model route without contacting a provider."""
    base = Path(workdir) if workdir is not None else Path.cwd()
    if trusted is None:
        try:
            from src.core.orchestration.deferred_init import is_trusted

            trusted = is_trusted()
        except Exception:
            trusted = False

    prefs, error = _load_prefs()
    catalog_path = (
        Path(providers_config_path)
        if providers_config_path is not None
        else _default_catalog_path()
    )
    entries, catalog_error = _load_catalog(catalog_path)
    error = error or catalog_error

    bundled = is_bundled_providers_config(catalog_path)
    layered = (
        apply_user_prefs_to_providers(entries, canonical_provider_name, prefs=prefs)
        if bundled
        else [dict(e) for e in entries]
    )

    entry, provider_source = _select_entry(
        layered,
        prefs,
        provider_override=provider,
        layered_with_prefs=bundled,
    )
    key = (
        _provider_key(entry)
        if entry
        else canonical_provider_name(provider or prefs.selected_model_provider)
    )

    provider_value = ""
    if entry:
        provider_value = str(entry.get("name") or entry.get("type") or key)
    elif key:
        provider_value = key
    provider_detail = ""
    if key and entry is None and provider_source in ("user_preferences", "invocation"):
        provider_detail = "selected provider has no catalog entry"

    model_override = (model or "").strip()
    model_value = ""
    model_source = provider_source
    if model_override:
        model_value = model_override
        model_source = "invocation"
    elif entry:
        model_value = str(entry.get("default_model") or "")
        if model_value:
            if (
                bundled
                and prefs.selected_model_name
                and canonical_provider_name(prefs.selected_model_provider) == key
                and model_value == prefs.selected_model_name
            ):
                model_source = "user_preferences"
            else:
                model_source = "bundled_catalog"
        else:
            model_value = _first_model_name(entry)
            model_source = "bundled_catalog" if model_value else provider_source

    endpoint_field = _endpoint(entry, prefs, key, endpoint_override=endpoint)
    destination = _destination(entry, endpoint_field.value)
    policy = _runtime_policy(provider_value, model_value, "")
    requested_context = _requested_context(entry, policy)
    if requested_context.value and policy.get("context_window") != int(
        requested_context.value
    ):
        policy = _runtime_policy(provider_value, model_value, requested_context.value)

    credential = _credential(entry, prefs, key, destination)

    workspace_perm, ignored, ws_error = _inspect_workspace_files(
        base,
        bool(trusted),
        permission_mode_override=permission_mode,
    )
    error = error or ws_error

    # Record saved user selections overridden for this single invocation.
    saved_provider = canonical_provider_name(prefs.selected_model_provider)
    if provider and saved_provider and saved_provider != key:
        ignored.append(
            IgnoredOverride(
                key="selected_model_provider",
                source="user_preferences",
                reason="overridden by invocation --provider for this run only",
            )
        )
    if model_override and prefs.selected_model_name and prefs.selected_model_name != model_override:
        ignored.append(
            IgnoredOverride(
                key="selected_model_name",
                source="user_preferences",
                reason="overridden by invocation --model for this run only",
            )
        )

    applies = {
        "provider": "this run" if provider else "next run",
        "model": "this run" if model_override else "next run",
        "endpoint": "this run" if (endpoint and endpoint.strip()) else "next run",
        "requested_context": "restart",
        "permission_mode": "this run" if (permission_mode and permission_mode.strip()) else "next run",
    }

    from src.core.inference.context_in_use import context_field

    served, limits = _live_served_context(key), dict((entry or {}).get("model_context_limits") or {})
    return EffectiveRoute(
        provider=RouteField(provider_value, provider_source, provider_detail),
        model=RouteField(model_value, model_source),
        endpoint=endpoint_field,
        destination=destination,
        requested_context=requested_context,
        policy=policy,
        permission_mode=_permission_mode(
            workspace_perm, permission_mode_override=permission_mode
        ),
        trusted=bool(trusted),
        credential=credential,
        served_context=served,
        context=context_field(served, limits, model_value, requested_context),
        context_limits=limits,
        ignored=tuple(ignored),
        applies=applies,
        error=error,
    )

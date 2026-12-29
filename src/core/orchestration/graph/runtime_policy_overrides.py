"""Trusted configuration overrides for the runtime policy.

Split out of ``runtime_policy.py`` (day ticket D2) because that module sits
at its 810-line ceiling, and ceilings may only be lowered by splitting.

Two resolvers read ``policy_tier`` and quality-profile overrides from
trusted sources only — the adapter's provider dict, ``UserPrefs``, and the
bundled ``src/config/providers.json``.  Workspace configuration is filtered
by ``config_loader`` elsewhere and is never consulted here.

They are imported by ``runtime_policy.py``; nothing else should import them
directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from src.core.orchestration.graph.runtime_policy import PolicyTier

_VALID_POLICY_TIERS: frozenset[str] = frozenset({"nano", "compact", "standard", "frontier"})


def _resolve_provider_policy_tier_override(
    orchestrator: Any,
    provider: Optional[str],
    model: str,
) -> Optional[PolicyTier]:
    """Return an explicit ``policy_tier`` override configured for a provider or model.

    Lookup order:
      1. ``adapter.provider`` dict (``model_policy_tiers[model]`` then ``policy_tier``)
      2. ``UserPrefs`` ``providers.<provider>`` (``model_policy_tiers[model]`` then ``policy_tier``)
      3. Bundled ``src/config/providers.json`` matching *provider*
    """
    adapter = (
        (getattr(orchestrator, "_adapter", None) or getattr(orchestrator, "adapter", None))
        if orchestrator is not None
        else None
    )
    prov_name = (
        provider
        or (getattr(orchestrator, "_provider_name", None) if orchestrator is not None else None)
        or (getattr(adapter, "name", None) if adapter is not None else None)
        or ""
    )
    prov_key = str(prov_name).strip().lower().replace("-", "_").replace(" ", "_")
    model_lower = (model or "").strip().lower()

    def _extract_from_cfg(cfg: Any) -> Optional[PolicyTier]:
        if not isinstance(cfg, dict):
            return None
        mpt = cfg.get("model_policy_tiers")
        if isinstance(mpt, dict) and model_lower:
            for mk, mv in mpt.items():
                if str(mk).strip().lower() == model_lower:
                    cand = str(mv).strip().lower()
                    if cand in _VALID_POLICY_TIERS:
                        return cand  # type: ignore[return-value]
        pt = cfg.get("policy_tier")
        if isinstance(pt, str):
            cand = pt.strip().lower()
            if cand in _VALID_POLICY_TIERS:
                return cand  # type: ignore[return-value]
        return None

    # 1. Adapter provider dict
    if adapter is not None:
        hit = _extract_from_cfg(getattr(adapter, "provider", None))
        if hit:
            return hit

    if not prov_key:
        return None

    # 2. UserPrefs provider override
    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
        provs = prefs.data.get("providers")
        if isinstance(provs, dict):
            hit = _extract_from_cfg(provs.get(prov_key))
            if hit:
                return hit
    except Exception:
        pass

    # 3. Bundled providers.json entry
    try:
        import json
        from pathlib import Path

        cfg_path = Path(__file__).parents[3] / "config" / "providers.json"
        if cfg_path.exists():
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            entries = raw if isinstance(raw, list) else [raw]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                ek = str(entry.get("type") or entry.get("name") or "").strip().lower().replace("-", "_").replace(" ", "_")
                if ek == prov_key:
                    hit = _extract_from_cfg(entry)
                    if hit:
                        return hit
    except Exception:
        pass

    return None


def _resolve_quality_profile_overrides(
    orchestrator: Any,
    provider: Optional[str],
    model: str,
) -> tuple[Any, Any, Any]:
    """Return trusted (model, provider, global) quality-profile overrides.

    Sources are limited to the adapter, ``UserPrefs``, and bundled provider
    config.  Workspace configuration is filtered by ``config_loader`` and is
    never consulted here.
    """
    from src.core.context.quality_profiles import normalize_quality_profile

    adapter = (
        (getattr(orchestrator, "_adapter", None) or getattr(orchestrator, "adapter", None))
        if orchestrator is not None
        else None
    )
    prov_name = (
        provider
        or (getattr(orchestrator, "_provider_name", None) if orchestrator is not None else None)
        or (getattr(adapter, "name", None) if adapter is not None else None)
        or ""
    )
    prov_key = str(prov_name).strip().lower().replace("-", "_").replace(" ", "_")
    model_lower = (model or "").strip().lower()

    def _extract(cfg: Any) -> tuple[Any, Any]:
        if not isinstance(cfg, dict):
            return None, None
        model_value = None
        mapping = cfg.get("model_quality_profiles")
        if isinstance(mapping, dict) and model_lower:
            for key, value in mapping.items():
                if str(key).strip().lower() == model_lower:
                    candidate = normalize_quality_profile(value)
                    if candidate is not None:
                        model_value = candidate
                        break
        provider_value = normalize_quality_profile(cfg.get("quality_profile"))
        return model_value, provider_value

    model_override = None
    provider_override = None
    global_override = None

    if adapter is not None:
        m, p = _extract(getattr(adapter, "provider", None))
        model_override = model_override or m
        provider_override = provider_override or p

    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
        global_override = normalize_quality_profile(prefs.data.get("quality_profile"))
        provs = prefs.data.get("providers")
        if isinstance(provs, dict) and prov_key:
            m, p = _extract(provs.get(prov_key))
            model_override = model_override or m
            provider_override = provider_override or p
    except Exception:
        pass

    try:
        import json
        from pathlib import Path

        cfg_path = Path(__file__).parents[3] / "config" / "providers.json"
        if cfg_path.exists():
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            entries = raw if isinstance(raw, list) else [raw]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                key = str(entry.get("type") or entry.get("name") or "").strip().lower().replace("-", "_").replace(" ", "_")
                if key == prov_key:
                    m, p = _extract(entry)
                    model_override = model_override or m
                    provider_override = provider_override or p
    except Exception:
        pass

    return model_override, provider_override, global_override

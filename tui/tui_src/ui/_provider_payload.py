"""Provider payload collection for the TUI system-settings publish.

Gathers the available provider list from the bundled providers.json (nested
on-disk shape, normalized to flat entries via the schema boundary), applies
user preferences, and merges the in-memory live-model discovery cache so a
publish that races a completed probe still shows live models.

The bundled catalog is read-only: discovery merging only affects the
in-memory published list, never providers.json.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional


def _find_providers_config() -> Optional[Path]:
    # __file__ = tui/tui_src/ui/_provider_payload.py → parents[3] = project root
    cfg_path = Path(__file__).parents[3] / "src" / "config" / "providers.json"
    if not cfg_path.exists():
        cfg_path = Path("src/config/providers.json")
    return cfg_path if cfg_path.exists() else None


def _merge_discovered(pid: str, catalog: List[str]) -> List[str]:
    """Overlay cached live-discovered models on the catalog list (live first)."""
    from src.core.inference.model_discovery import (
        get_discovered_models,
        merge_models,
    )

    discovered = get_discovered_models(pid)
    if not discovered:
        return catalog
    return merge_models(discovered, catalog)


def collect_providers_payload() -> List[Dict[str, Any]]:
    """Return the normalized provider list for the SystemSettings publish.

    Returns an empty list when the catalog is unavailable — the caller falls
    back gracefully (dev / mock mode).
    """
    cfg_path = _find_providers_config()
    if cfg_path is None:
        return []
    # FU23-M11: route through the canonical boundary -- load_providers_file
    # returns [] for read errors, empty files, invalid JSON, and legacy
    # shapes, honoring the documented "empty list when unavailable"
    # contract (the raw json.loads(read_text(...)) raised instead).
    from src.core.inference.provider_schema import load_providers_file

    entries = load_providers_file(cfg_path)
    try:
        from src.core.inference.provider_config import (
            apply_user_prefs_to_providers,
            canonical_provider_name,
            is_bundled_providers_config,
        )

        if is_bundled_providers_config(cfg_path):
            entries = apply_user_prefs_to_providers(
                entries, canonical_provider_name
            )
    except Exception:
        pass

    providers: List[Dict[str, Any]] = []
    for p in entries:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("type") or p.get("name") or "")
        models = p.get("models") or []
        try:
            models = _merge_discovered(pid, models)
        except Exception:
            pass
        providers.append(
            {
                "name": p.get("name") or p.get("type") or "",
                "type": p.get("type") or "",
                "models": models,
                "active": p.get("active", False),
                "base_url": p.get("base_url") or "",
                **({"own": True} if p.get("own") is True else {}),
            }
        )
    return providers

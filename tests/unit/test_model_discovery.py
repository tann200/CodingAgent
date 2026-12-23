"""Unit tests for live model discovery (src/core/inference/model_discovery.py)
and its wiring into the probe cycle and the TUI settings store.

All tests are offline: no network, no real credentials. Credential checks use
monkeypatched environment variables and stored-credential loaders only.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest

from src.core.inference.model_discovery import (
    DISCOVERY_CACHE_TTL_SECONDS,
    MAX_MODELS_PER_PROVIDER,
    clear_discovery_cache,
    get_discovered_models,
    merge_models,
    provider_has_credentials,
    remember_discovered_models,
    sanitize_model_ids,
)
from src.core.inference.provider_probe import (
    run_provider_probe_cycle,
    should_probe_provider,
)


@pytest.fixture(autouse=True)
def _clean_discovery_cache():
    clear_discovery_cache()
    yield
    clear_discovery_cache()


def _canonical(value: str) -> str:
    return str(value).lower().replace(" ", "_")


# ---------------------------------------------------------------------------
# sanitize_model_ids — untrusted provider input
# ---------------------------------------------------------------------------


def test_sanitize_rejects_control_characters():
    assert sanitize_model_ids(["good-model", "bad\x00model", "evil\x1b[31m"]) == [
        "good-model"
    ]


def test_sanitize_caps_id_length():
    long_id = "m" * 5000
    assert sanitize_model_ids([long_id, "ok"]) == ["ok"]


def test_sanitize_caps_count():
    ids = [f"model-{i}" for i in range(MAX_MODELS_PER_PROVIDER + 50)]
    out = sanitize_model_ids(ids)
    assert len(out) == MAX_MODELS_PER_PROVIDER
    assert out[0] == "model-0"


def test_sanitize_dedupes_and_strips():
    assert sanitize_model_ids([" a ", "a", "b", ""]) == ["a", "b"]


def test_sanitize_accepts_dict_entries_prefering_id():
    raw = [
        {"id": "full/id", "key": "short", "name": "display"},
        {"key": "only-key"},
        {"name": "only-name"},
        {"nothing": "here"},
    ]
    assert sanitize_model_ids(raw) == ["full/id", "only-key", "only-name"]


def test_sanitize_non_list_returns_empty():
    assert sanitize_model_ids(None) == []  # type: ignore[arg-type]
    assert sanitize_model_ids("model") == []  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# merge_models — live first, catalog appended, deduplicated
# ---------------------------------------------------------------------------


def test_merge_models_live_first_with_dedupe():
    live = ["live-a", "shared", "live-b"]
    catalog = ["shared", "catalog-only", "live-a"]
    assert merge_models(live, catalog) == ["live-a", "shared", "live-b", "catalog-only"]


def test_merge_models_empty_inputs():
    assert merge_models([], []) == []
    assert merge_models(["x"], []) == ["x"]
    assert merge_models([], ["y"]) == ["y"]


# ---------------------------------------------------------------------------
# provider_has_credentials — presence only, never key material
# ---------------------------------------------------------------------------


def test_has_credentials_env_var(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert provider_has_credentials("nvidia") is False
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-not-real")
    assert provider_has_credentials("nvidia") is True


def test_has_credentials_stored_prefs(monkeypatch: pytest.MonkeyPatch):
    import src.core.inference.provider_config as provider_config

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(
        provider_config,
        "load_provider_credentials",
        lambda pid, config_path=None: {"api_key": "stored-key"},
    )
    assert provider_has_credentials("openai") is True


def test_has_credentials_missing_everything(monkeypatch: pytest.MonkeyPatch):
    import src.core.inference.provider_config as provider_config

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(
        provider_config,
        "load_provider_credentials",
        lambda pid, config_path=None: {},
    )
    assert provider_has_credentials("groq") is False
    assert provider_has_credentials("") is False


# ---------------------------------------------------------------------------
# TTL cache
# ---------------------------------------------------------------------------


def test_discovery_cache_roundtrip_and_expiry():
    clock = {"t": 1000.0}
    remember_discovered_models("nvidia", ["a", "b"], now=lambda: clock["t"])
    assert get_discovered_models("nvidia", now=lambda: clock["t"]) == ["a", "b"]
    clock["t"] += DISCOVERY_CACHE_TTL_SECONDS + 1
    assert get_discovered_models("nvidia", now=lambda: clock["t"]) == []


def test_discovery_cache_sanitizes_stored_ids():
    remember_discovered_models("p", ["ok\x01", "good"])
    assert get_discovered_models("p") == ["good"]


# ---------------------------------------------------------------------------
# should_probe_provider — credential gate for inactive providers
# ---------------------------------------------------------------------------


def test_inactive_non_local_probed_only_with_credentials():
    config = {"type": "nvidia", "active": False, "base_url": "https://integrate.api.nvidia.com/v1"}
    kwargs = {"provider_config": config, "canonical_provider": _canonical}
    assert should_probe_provider(**kwargs) is False
    assert should_probe_provider(**kwargs, has_credentials=True) is True


def test_inactive_local_provider_probed_without_credentials():
    config = {"type": "openai_compat", "active": False, "base_url": "http://127.0.0.1:8080/v1"}
    assert (
        should_probe_provider(
            provider_config=config, canonical_provider=_canonical
        )
        is True
    )


# ---------------------------------------------------------------------------
# run_provider_probe_cycle wiring
# ---------------------------------------------------------------------------


class _Lock:
    def __enter__(self) -> "_Lock":
        return self

    def __exit__(self, *args: Any) -> None:
        pass


class _Logger:
    def info(self, *args: Any, **kwargs: Any) -> None:
        pass


class _Adapter:
    def __init__(self, models: List[str]):
        self._models = models

    def get_models_from_api(self) -> Dict[str, Any]:
        return {"models": list(self._models)}


def _run_cycle(**overrides: Any) -> Dict[str, Any]:
    """Run the probe cycle with inert defaults; return recorded calls."""
    recorded: Dict[str, Any] = {"cached": [], "remembered": [], "published": []}

    def _cache(**kwargs: Any) -> None:
        recorded["cached"].append((kwargs["provider_key"], list(kwargs["models"])))

    def _publish(**kwargs: Any) -> None:
        recorded["published"].append((kwargs["provider_key"], list(kwargs["models"])))

    def _remember(provider_key: str, models: Any) -> None:
        recorded["remembered"].append((provider_key, list(models)))

    params: Dict[str, Any] = {
        "providers": [
            {
                "name": "nvidia",
                "type": "nvidia",
                "active": False,
                "models": ["nvidia/catalog-only"],
            }
        ],
        "providers_map": {"nvidia": _Adapter(["nvidia/live-model"])},
        "provider_models_cache": {},
        "module_models_cache": {},
        "module_models_cache_time": {},
        "model_cache_lock": _Lock(),
        "now": lambda: 1.0,
        "event_bus": None,
        "canonical_provider": _canonical,
        "should_probe_provider_fn": should_probe_provider,
        "determine_explicit_status_fn": lambda adapter: None,
        "probe_adapter_models_fn": lambda **kwargs: [
            str(m)
            for m in kwargs["adapter"].get_models_from_api()["models"]
        ],
        "cache_probed_models_fn": _cache,
        "publish_provider_probe_events_fn": _publish,
        "publish_unknown_provider_status_fn": lambda **kwargs: None,
        "logger": _Logger(),
        "get_loaded_context_length_fn": lambda adapter, model: None,
        "set_active_context_length_fn": lambda ctx, pid: None,
        "is_active_provider_fn": lambda pid, cfg: False,
        "remember_discovered_models_fn": _remember,
    }
    params.update(overrides)
    run_provider_probe_cycle(**params)
    return recorded


def test_cycle_skips_inactive_provider_without_credentials():
    recorded = _run_cycle(has_credentials_fn=lambda pid: False)
    assert recorded["cached"] == []
    assert recorded["remembered"] == []


def test_cycle_probes_inactive_provider_with_credentials():
    recorded = _run_cycle(has_credentials_fn=lambda pid: True)
    # Live model first, catalog model appended; catalog never rewritten.
    assert recorded["cached"] == [("nvidia", ["nvidia/live-model", "nvidia/catalog-only"])]
    assert recorded["remembered"] == [
        ("nvidia", ["nvidia/live-model", "nvidia/catalog-only"])
    ]


def test_cycle_without_credentials_fn_preserves_legacy_gate():
    recorded = _run_cycle()
    assert recorded["cached"] == []


def test_cycle_live_only_when_no_catalog_models():
    recorded = _run_cycle(
        providers=[{"name": "nvidia", "type": "nvidia", "active": False}],
        has_credentials_fn=lambda pid: True,
    )
    assert recorded["cached"] == [("nvidia", ["nvidia/live-model"])]


# ---------------------------------------------------------------------------
# TUI SettingsStore — in-memory model updates
# ---------------------------------------------------------------------------


def test_settings_store_update_provider_models_in_memory(tmp_path):
    from tui.tui_src.ui.settings import SettingsStore

    store = SettingsStore(path=tmp_path / "settings.json")
    store.apply_system_settings(
        {},
        [
            {"name": "nvidia", "type": "nvidia", "models": ["old-model"]},
            {"name": "basalt", "type": "basalt", "models": ["local-model"]},
        ],
    )
    store.update_provider_models("nvidia", ["live-1", "live-2"])
    flat = store.get_all_models_flat()
    nvidia_models = [
        item["model"] for item in flat if item["provider_id"] == "nvidia"
    ]
    assert nvidia_models == ["live-1", "live-2"]
    # Other providers untouched; unknown provider is a no-op.
    assert store.get_models_for_provider("basalt") == ["local-model"]
    store.update_provider_models("unknown-provider", ["x"])
    # No disk write happened.
    assert not (tmp_path / "settings.json").exists()


def test_settings_store_update_provider_models_matches_by_name(tmp_path):
    from tui.tui_src.ui.settings import SettingsStore

    store = SettingsStore(path=tmp_path / "settings.json")
    store.apply_system_settings({}, [{"name": "NVIDIA", "type": "nvidia", "models": []}])
    store.update_provider_models("nvidia", ["m1"])
    assert store.get_models_for_provider("NVIDIA") == ["m1"]

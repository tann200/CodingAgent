"""Pins for the local-engine consolidation (ollama/lm_studio removal).

The bundled catalog's local engines (strata, basalt, litellm, mlx,
llama_server) are typed ``openai_compat`` and resolve through the generic
adapter; the ollama and lm_studio entries and every per-engine adapter
module are removed.  These pins keep the consolidated shape honest:

1. bundled-catalog shape (no removed engines; local entries retyped),
2. retyped-entry resolution + instantiation through the generic adapter,
3. deleted adapter modules stay deleted,
4. provider-family preservation for the retyped entries,
5. generic env absorption (``{NAME}_BASE_URL``/``_URL``/``_API_KEY``/``_MODEL``),
6. canonical-name fall-through for the removed engine aliases.
"""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest

from src.core.inference.provider_config import canonical_provider_name
from src.core.inference.provider_loading import (
    apply_local_env_overrides,
    instantiate_adapter,
    resolve_adapter_class,
)
from src.core.inference.provider_schema import load_providers_file

_LOCAL_ENTRIES = ("strata", "basalt", "litellm", "mlx", "llama_server")
_REMOVED_ADAPTER_MODULES = (
    "ollama_adapter",
    "lm_studio_adapter",
    "basalt_adapter",
    "strata_adapter",
    "mlx_adapter",
    "llama_server_adapter",
    "litellm_adapter",
    "_ollama_discovery",
    "_ollama_format",
)


def _bundled_entries() -> list[dict]:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    return load_providers_file(root / "src" / "config" / "providers.json")


def _entry_by_name(name: str) -> dict:
    for entry in _bundled_entries():
        if str(entry.get("name") or "") == name:
            return entry
    raise AssertionError(f"bundled entry {name!r} not found")


# --- 1. bundled-catalog shape ------------------------------------------------


def test_removed_engines_absent_from_bundled_catalog() -> None:
    names = {str(e.get("name") or "") for e in _bundled_entries()}
    assert "ollama" not in names
    assert "lm_studio" not in names


def test_local_entries_are_typed_openai_compat() -> None:
    entries = _bundled_entries()
    for key, name in (
        ("strata", "strata"),
        ("basalt", "basalt"),
        ("litellm", "LiteLLM"),
        ("mlx", "mlx_lm"),
        ("llama_server", "llama_server"),
    ):
        entry = next((e for e in entries if str(e.get("name") or "") == name), None)
        assert entry is not None, f"bundled entry {name!r} missing"
        assert entry.get("type") == "openai_compat", f"{name} not retyped"
    # basalt remains the active bundled provider
    basalt = _entry_by_name("basalt")
    assert basalt.get("active") is True


# --- 2. retyped-entry resolution + instantiation ------------------------------


def test_openai_compat_type_resolves_to_generic_adapter() -> None:
    from src.core.inference.llm_manager import _camelize

    cls, err = resolve_adapter_class(provider_type="openai_compat", camelize=_camelize)
    assert err is None
    assert cls is not None
    from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter

    assert cls is OpenAICompatibleAdapter


@pytest.mark.parametrize("name", _LOCAL_ENTRIES)
def test_retyped_entry_instantiates_generic_adapter(name: str) -> None:
    from src.core.inference.llm_manager import _camelize

    entry = _entry_by_name(
        {"litellm": "LiteLLM", "mlx": "mlx_lm"}.get(name, name)
    )
    cls, err = resolve_adapter_class(provider_type="openai_compat", camelize=_camelize)
    assert err is None and cls is not None
    adapter, err = instantiate_adapter(
        adapter_cls=cls,
        provider=entry,
        providers_config_path=None,
        normalize_models_for_provider=lambda p: [],
    )
    assert err is None, err
    assert adapter is not None
    assert adapter.base_url == entry.get("base_url")
    assert str(adapter.name) == str(entry.get("name"))


# --- 3. deleted modules stay deleted ------------------------------------------


@pytest.mark.parametrize("module_name", _REMOVED_ADAPTER_MODULES)
def test_removed_adapter_module_not_importable(module_name: str) -> None:
    full = f"src.core.inference.adapters.{module_name}"
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(full)


# --- 4. family preservation ----------------------------------------------------


@pytest.mark.parametrize(
    "provider_name,expected",
    [
        ("strata", "local"),
        ("basalt", "local"),
        ("mlx_lm", "local"),
        ("llama_server", "local"),
        ("litellm", "default"),
    ],
)
def test_family_map_preserves_local_families(provider_name: str, expected: str) -> None:
    from src.core.orchestration.provider_capabilities import _map_provider_family_impl

    assert _map_provider_family_impl(provider_name) == expected


@pytest.mark.parametrize(
    "provider_name,expected",
    [
        ("strata", "local"),
        ("basalt", "local"),
        ("mlx_lm", "local"),
        ("llama_server", "local"),
        ("litellm", "default"),
    ],
)
def test_manager_family_is_name_first(provider_name: str, expected: str) -> None:
    """The consolidated engines share the openai_compat transport type; the
    manager-level family lookup must key on the provider NAME so the type
    string never substring-matches an unrelated family."""
    from src.core.inference.llm_manager import get_provider_manager

    mgr = get_provider_manager()
    adapter = SimpleNamespace(
        provider={"name": provider_name, "type": "openai_compat"},
        name=provider_name,
        supports_native_tools=False,
    )
    caps = mgr.get_provider_capabilities(adapter)
    assert caps.get("provider_family") == expected


# --- 5. generic env absorption -------------------------------------------------


def test_env_absorption_fills_absent_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BASALT_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("BASALT_API_KEY", "test-key")
    monkeypatch.setenv("BASALT_MODEL", "test-model")
    out = apply_local_env_overrides(
        {"name": "basalt", "type": "openai_compat"}, canonical_provider_name
    )
    assert out["base_url"] == "http://127.0.0.1:9999/v1"
    assert out["api_key"] == "test-key"
    assert out["default_model"] == "test-model"


def test_env_absorption_entry_fields_win(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRATA_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("STRATA_MODEL", "env-model")
    out = apply_local_env_overrides(
        {
            "name": "strata",
            "type": "openai_compat",
            "base_url": "http://127.0.0.1:8080/v1",
            "default_model": "entry-model",
        },
        canonical_provider_name,
    )
    assert out["base_url"] == "http://127.0.0.1:8080/v1"
    assert out["default_model"] == "entry-model"


def test_env_absorption_url_alias_and_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LITELLM_URL", "http://127.0.0.1:4001")
    out = apply_local_env_overrides(
        {"name": "LiteLLM", "type": "openai_compat"}, canonical_provider_name
    )
    assert out["base_url"] == "http://127.0.0.1:4001"
    # Non-openai_compat entries are untouched.
    untouched = apply_local_env_overrides(
        {"name": "openai", "type": "openai"}, canonical_provider_name
    )
    assert "base_url" not in untouched


# --- 6. canonical-name fall-through --------------------------------------------


def test_removed_engine_aliases_no_longer_canonicalize() -> None:
    assert canonical_provider_name("lm_studio") == "lm_studio"
    assert canonical_provider_name("LMStudio") == "lmstudio"
    assert canonical_provider_name("ollama") == "ollama"

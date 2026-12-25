from __future__ import annotations


def test_settings_store_normalizes_provider_ids_and_matches_type_aliases() -> None:
    from tui.tui_src.ui.settings import SettingsStore

    store = SettingsStore.__new__(SettingsStore)
    store._data = {}
    store._available_providers = []

    store.apply_system_settings(
        settings_dict={"default_provider": "none"},
        providers=[
            {
                "name": "GitHub Copilot",
                "type": "github_copilot",
                "models": ["gpt-5"],
            },
            {
                "name": "Local Llama Server",
                "type": "llama_server",
                "models": ["qwen2.5-coder"],
            },
        ],
    )

    copilot = store.get_provider_by_id("github_copilot")
    assert copilot is not None
    assert copilot["id"] == "github_copilot"
    assert store.get_provider_by_id("GitHub Copilot") == copilot
    assert store.get_models_for_provider("llama_server") == ["qwen2.5-coder"]


def test_settings_store_flat_models_include_provider_id() -> None:
    from tui.tui_src.ui.settings import SettingsStore

    store = SettingsStore.__new__(SettingsStore)
    store._data = {}
    store._available_providers = []

    store.apply_system_settings(
        settings_dict={},
        providers=[
            {"name": "GitHub Copilot", "type": "github_copilot", "models": ["gpt-5"]}
        ],
    )

    assert store.get_all_models_flat() == [
        {
            "provider_name": "GitHub Copilot",
            "provider_id": "github_copilot",
            "model": "gpt-5",
        }
    ]


def test_settings_store_provider_id_is_name_first_for_consolidated_engines() -> None:
    """Regression pin: the local-engine consolidation retypes strata/basalt/
    litellm/mlx/llama_server to the shared ``openai_compat`` transport type.
    Provider identity must therefore key on NAME (matching the backend's
    ``canonical_provider(name or type)``), not type — otherwise all five
    collapse onto the single id ``openai_compat`` and base-URL edits / role
    routing collide."""
    from tui.tui_src.ui.settings import SettingsStore

    store = SettingsStore.__new__(SettingsStore)
    store._data = {}
    store._available_providers = []

    store.apply_system_settings(
        settings_dict={},
        providers=[
            {"name": "strata", "type": "openai_compat", "models": ["a"]},
            {"name": "basalt", "type": "openai_compat", "models": ["b"]},
            {"name": "llama_server", "type": "openai_compat", "models": []},
            {"name": "mlx_lm", "type": "openai_compat", "models": []},
            {"name": "LiteLLM", "type": "openai_compat", "models": []},
        ],
    )

    ids = [p["id"] for p in store._available_providers]
    # Name-first: each engine keeps its own backend provider key, and the
    # shared transport type is never used as an identity.
    assert ids == ["strata", "basalt", "llama_server", "mlx_lm", "litellm"]
    assert "openai_compat" not in ids
    assert store.get_provider_by_id("strata")["id"] == "strata"
    assert store.get_provider_by_id("basalt")["id"] == "basalt"
    assert store.get_provider_by_id("llama_server")["id"] == "llama_server"
    assert store.get_provider_by_id("mlx_lm")["id"] == "mlx_lm"
    assert store.get_provider_by_id("litellm")["id"] == "litellm"


def test_palette_provider_uses_normalized_provider_id() -> None:
    from tui.tui_src.ui.settings import SettingsStore

    store = SettingsStore.__new__(SettingsStore)
    store._data = {}
    store._available_providers = []
    store.apply_system_settings(
        settings_dict={},
        providers=[{"name": "GitHub Copilot", "type": "github_copilot", "models": ["gpt-5"]}],
    )
    flat = store.get_all_models_flat()
    assert flat[0]["provider_id"] == "github_copilot"

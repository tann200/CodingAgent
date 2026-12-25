from src.core.user_prefs import UserPrefs

# ruff: noqa: E501


def test_user_prefs_save_and_load(tmp_path):
    p = tmp_path / "prefs.json"
    data = {
        "selected_model_provider": "llama_server",
        "providers": {"llama_server": {"api_key": "secret"}},
    }
    prefs = UserPrefs(data=data, path=p)
    prefs.save()
    assert p.exists()
    loaded = UserPrefs.load(path=str(p))
    assert loaded.get_provider_setting("llama_server", "api_key") == "secret"

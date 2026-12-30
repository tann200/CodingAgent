"""TUI-27: at the start, strata, LiteLLM and the others were asked too, though nobody uses them."""
from src.core.inference.provider_manager import ProviderManager


def test_servers_on_this_computer_that_are_not_chosen_are_left_alone(monkeypatch):
    manager = ProviderManager.__new__(ProviderManager)
    manager._providers = {"basalt": 1, "strata": 2, "litellm": 3, "groq": 4}
    entries = [
        {"name": "basalt", "base_url": "http://127.0.0.1:8081/v1"}, {"name": "strata", "base_url": "http://127.0.0.1:8080/v1"},
        {"name": "LiteLLM", "base_url": "http://127.0.0.1:4000"}, {"name": "groq", "base_url": "https://api.groq.com"},
    ]
    monkeypatch.setattr(ProviderManager, "get_active_provider_name", lambda self: "basalt")
    assert set(manager._in_use_or_far_away(entries)) == {"basalt", "groq"}
    monkeypatch.setattr(ProviderManager, "get_active_provider_name", lambda self: "")
    assert len(manager._in_use_or_far_away(entries)) == 4

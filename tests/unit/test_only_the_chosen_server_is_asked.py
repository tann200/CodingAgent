"""TUI-27: at the start, strata, LiteLLM and the others were asked too, though nobody uses them."""
from src.core.inference.provider_probe import to_ask


def test_servers_on_this_computer_that_are_not_chosen_are_left_alone():
    adapters = {"basalt": 1, "strata": 2, "litellm": 3, "groq": 4}
    entries = [
        {"name": "basalt", "base_url": "http://127.0.0.1:8081/v1"}, {"name": "strata", "base_url": "http://127.0.0.1:8080/v1"},
        {"name": "LiteLLM", "base_url": "http://127.0.0.1:4000"}, {"name": "groq", "base_url": "https://api.groq.com"},
    ]
    assert set(to_ask(adapters, entries, "basalt")) == {"basalt", "groq"}
    assert set(to_ask(adapters, entries, "basalt", ["strata"])) == {"basalt", "strata", "groq"}, "the user has just changed it"
    assert len(to_ask(adapters, entries, None)) == 4

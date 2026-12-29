"""TUI-7: any server with the OpenAI protocol can be added, tested, used and removed."""

import json

import pytest
import requests

from src.core.inference import own_providers as own
from src.core.inference.provider_config import apply_user_prefs_to_providers, canonical_provider_name
from src.core.security.key_store import reveal
from src.core.user_prefs import UserPrefs


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    return tmp_path / "prefs.json"


class _Answer:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body


def _server(answers):
    asked = []

    def get(url, **options):
        asked.append((url, options))
        answer = answers.get(url, _Answer(404))
        if isinstance(answer, Exception):
            raise answer
        return answer

    return get, asked


MODELS = _Answer(body={"data": [{"id": "a"}, {"id": "b"}, {"id": "a"}]})


@pytest.mark.parametrize("typed", ["http://box:9000/v1", "box:9000", "http://box:9000/", "http://box:9000/v1/chat/completions"])
def test_the_address_may_be_typed_in_many_ways(typed):
    get, asked = _server({"http://box:9000/v1/models": MODELS})
    answer = own.ask_server(typed, "k", get)
    assert answer.ok and answer.base_url == "http://box:9000/v1" and answer.models == ["a", "b"]
    assert asked[0][1]["headers"] == {"Authorization": "Bearer k"} and asked[0][1]["allow_redirects"] is False


def test_a_server_without_v1():
    get, _ = _server({"http://box:9000/models": MODELS})
    assert own.ask_server("http://box:9000", "", get).base_url == "http://box:9000"


@pytest.mark.parametrize(("answer", "words"), [
    (requests.exceptions.ConnectionError("x"), "Nothing answers"),
    (requests.exceptions.Timeout("x"), "No answer"),
    (_Answer(401), "wants an API key"),
    (_Answer(500), "HTTP 500"),
    (_Answer(200, None), "does not speak"),
    (_Answer(200, {"data": []}), "no model is loaded"),
])
def test_a_problem_is_said_in_words(answer, words):
    get, _ = _server({"http://box/v1/models": answer, "http://box/models": answer})
    result = own.ask_server("http://box", "", get)
    assert not result.ok and words in result.words


@pytest.mark.parametrize("typed", ["", "ftp://x", "http://user:pw@box", "http://box/v1?key=1", "http://a b"])
def test_no_address(typed):
    assert "no address" in own.ask_server(typed, "", lambda *a, **k: pytest.fail("asked")).words


def test_an_added_server_is_a_provider_like_the_others(prefs):
    assert own.save_own("My Box", "http://box/v1", "secret", ["m1", "m2"]) == "my_box"
    listed = apply_user_prefs_to_providers([{"name": "basalt", "type": "openai_compat"}], canonical_provider_name)
    entry = listed[-1]
    assert [p["name"] for p in listed] == ["basalt", "my_box"]
    assert (entry["base_url"], entry["models"], entry["default_model"], entry["api_key"]) == ("http://box/v1", ["m1", "m2"], "m1", "secret")

    # changed under a new name: the key of before stays, the selection follows
    stored = UserPrefs.load()
    stored.selected_model_provider = "my_box"
    stored.save()
    assert own.save_own("box2", "http://box/v1", "", ["m3"], replaces="my_box") == "box2"
    data = json.loads(prefs.read_text())
    assert list(data["providers"]) == ["box2"] and reveal(data["providers"]["box2"]["api_key"]) == "secret" and data["selected_model_provider"] == "box2"
    # another computer does not get the key of this one
    own.save_own("box2", "http://other/v1", "", ["m3"], replaces="box2")
    assert "api_key" not in json.loads(prefs.read_text())["providers"]["box2"]
    own.remove_own("box2")
    data = json.loads(prefs.read_text())
    assert data["providers"] == {} and data["selected_model_provider"] is None


def test_names_that_do_not_work(prefs):
    own.save_own("box", "http://box/v1", "", ["m"])
    for name, words in (("", "Choose a name"), ("a/b", "Choose a name"), ("Basalt", "known server"), ("BOX", "already")):
        with pytest.raises(ValueError, match=words):
            own.save_own(name, "http://x/v1", "", [])
    with pytest.raises(ValueError, match="cannot be removed"):
        own.remove_own("basalt")


def test_the_context_limit_is_used_by_the_agent(prefs):
    from src.core.inference.server_context import working_size

    own.save_context_limit("basalt", "qwen", 16_000)
    entry = apply_user_prefs_to_providers([{"name": "basalt", "type": "openai_compat"}], canonical_provider_name)[0]
    assert working_size("qwen", 100_000, entry["model_context_limits"]) == 16_000
    own.save_context_limit("basalt", "qwen", 0)
    assert json.loads(prefs.read_text())["providers"]["basalt"]["model_context_limits"] == {}


def test_the_agent_gets_an_adapter_with_the_key(prefs):
    from src.core.inference.llm_manager import ProviderManager

    own.save_own("box", "http://127.0.0.1:9/v1", "secret", ["m1"])
    adapter = ProviderManager()._build_adapter_for_provider("box")
    assert adapter.base_url == "http://127.0.0.1:9/v1" and adapter.api_key == "secret" and adapter.default_model == "m1"
    assert "secret" not in repr(adapter)

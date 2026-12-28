"""FA26-68: a run uses the model that the local server really has."""

from types import SimpleNamespace

import pytest

from src.core.inference import llm_manager, server_context
from src.core.inference.served_model import choose, model_for_run
from src.core.inference.thinking_utils import is_reasoning_model

GLIMMER, QWEN = "Muse-Glimmer-1.5-30B", "qwen4-35b-a3b"


@pytest.mark.parametrize("wanted,served,named,model,note", [
    (QWEN, [QWEN, GLIMMER], False, QWEN, ""),
    (QWEN, [GLIMMER], False, GLIMMER, "only one"),
    (QWEN, [GLIMMER, "gemma"], False, QWEN, "Choose one with --model: Muse"),
    ("glimmer", [GLIMMER, QWEN], True, GLIMMER, "Using the model"),
    (GLIMMER.lower(), [GLIMMER], True, GLIMMER, ""),
    ("other", [GLIMMER], True, "other", "does not list"),
    (QWEN, [], False, QWEN, ""),
])
def test_choice(wanted, served, named, model, note):
    chosen, text = choose(wanted, served, named)
    assert chosen == model and (note in text if note else not text)


@pytest.fixture
def server(monkeypatch):
    def start(rows, url="http://127.0.0.1:8080/v1/models"):
        adapter = SimpleNamespace(default_model=QWEN, _models_endpoints=lambda: [url], _headers=dict)
        manager = SimpleNamespace(get_provider=lambda _: adapter, get_active_adapter=lambda: adapter)
        monkeypatch.setattr(llm_manager, "get_provider_manager", lambda: manager)

        def fetch(*_):
            if isinstance(rows, Exception):
                raise rows
            return [{"id": name} for name in rows]

        monkeypatch.setattr(server_context, "_fetch_models", fetch)

    return start


def test_the_loaded_model_is_used(server):
    server([GLIMMER])
    assert model_for_run(None, None)[0] == model_for_run("basalt", "glimmer")[0] == GLIMMER
    server([QWEN])
    assert model_for_run(None, None) == (None, "")


@pytest.mark.parametrize("rows,url", [(OSError(), "http://127.0.0.1:1/v1/models"), ([GLIMMER], "https://api.example.com/v1/models")])
def test_no_answer_or_a_server_on_the_internet_changes_nothing(server, rows, url):
    server(rows, url)
    assert model_for_run("x", None) == (None, "") and model_for_run("x", "y") == ("y", "")


def test_glimmer_thinks_before_it_answers():
    assert is_reasoning_model(GLIMMER)

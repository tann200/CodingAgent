"""FE30-6: the user reads what the server said, and the model is not asked again for nothing."""
import pytest

from src.core.orchestration.graph.nodes.model_errors import failed_call
from src.core.orchestration.this_run import answer_of_a_failed_call


def _http(status, words=None, **more):
    raw = {"meta": {"error": "http_error", "status_code": status}, **({"user_message": words} if words else {}), **more}
    return {"ok": False, "error": words or "http_error", "raw": raw}


@pytest.mark.parametrize("response, streamed, words", [
    (_http(500, "out of memory"), False, "HTTP 500: out of memory"),
    (_http(500, "out of memory"), True, "HTTP 500: out of memory"),
    (_http(503), False, "HTTP 503"),
    ({"ok": False, "error": {"status_code": 401}, "user_message": "bad key", "streamed": True}, True, "HTTP 401: bad key"),
    ({"ok": False, "error": "request_exception"}, False, "the server cannot be reached"),
    ({"ok": False, "error": "circuit_breaker_open:x"}, False, "it failed several times in a row and is left alone for a moment"),
    ({"ok": False, "streamed": True}, True, "the answer broke off"),
    # An answer that could not be read may be better the next time.
    ({"ok": False, "error": "invalid_response_json"}, False, None),
    ({"ok": True}, False, None), ({"choices": []}, True, None), (None, False, None), ("text", True, None),
])
def test_the_words(response, streamed, words):
    assert failed_call(response, streamed) == words


def test_a_context_that_is_too_long_is_still_known_to_the_loop():
    from src.core.orchestration.graph.nodes.frontier_completion import _is_context_overflow

    assert _is_context_overflow(failed_call(_http(400, "too big", context_overflow=True), False))


def test_the_answer_for_the_user_names_the_error():
    state = {"errors": ["llm_call_failed"], "history": [{"role": "user", "content": "x"}], "last_result": {"error": "HTTP 500: out of memory"}}
    assert "HTTP 500: out of memory" in answer_of_a_failed_call(state)

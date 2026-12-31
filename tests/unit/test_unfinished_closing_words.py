"""The last line of an unfinished run says what is missing, in words that a person knows."""

from types import SimpleNamespace

from src.core.orchestration import unfinished


def _words(failures):
    item = {"number": 1, "files": ["a.py"], "failures": failures}
    orchestrator = SimpleNamespace(_current_task_id="t", **{unfinished._NOTE: ("t", item)})
    return unfinished.closing_words(orchestrator, {}, False)


def test_a_run_that_only_has_an_open_question_names_the_question():
    words = _words([{"check": "run", "details": "The run ended with an open security question: sign-in."}])
    assert "Still wrong: The run ended with an open security question: sign-in." in words
    assert "Still wrong: run" not in words


def test_a_failed_check_is_still_named_by_its_name():
    assert "Still wrong: tests; linter." in _words([{"check": "tests", "details": "1 failed"}, {"check": "linter", "details": "E501"}])

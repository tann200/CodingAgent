"""S2: few questions, with proof.

The ticket's done-when, as tests: a fake reviewer that invents a quotation is
caught.  With it the rules of the ticket: at most four questions, the most
damage first; a ``SAFE`` without real code counts as ``OPEN``; text of the
project is foreign — a comment is not proof; a change without areas costs no
call and no token; the open questions go to the model as one request — show
each with a test, then repair it; and the call happens once per step.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, List, Optional

import pytest

from src.core.orchestration.graph import quality_steps
from src.core.orchestration.graph.reviewer import Review
from src.core.security.change_review.areas import Area, Change, areas_of
from src.core.security.change_review.questions import (
    Question,
    ask_about_the_change,
    build_questions_prompt,
    parse_answers,
    questions_of,
)

_REVIEWER = "src.core.orchestration.graph.reviewer"

#: A change with one new route: the area is at line 4, and line 3 is a comment
#: a fake reviewer may try to quote as proof.
APP = (
    "from flask import Flask\n"
    "\n"
    "# security was checked\n"
    '@app.route("/orders/<int:id>")\n'
    "def get_order(id):\n"
    "    return order(id)\n"
)


def _area(path: str, line: int, category: str = "A01 Broken Access Control") -> Area:
    return Area(path, line, f"a new place in `{path}`", category)


def _question(path: str, line: int, category: str = "A01 Broken Access Control") -> Question:
    return Question(_area(path, line, category), f"{path}:{line} is new: a new place.")


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str]) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=True)


def _route_journey(tmp_path: Path) -> SimpleNamespace:
    """A run that changed a route: the change has areas, and the journal is real."""
    (tmp_path / "app.py").write_text(APP, encoding="utf-8")
    return _orch(tmp_path, _snap("app.py", "from flask import Flask\n"))


class _FakeModel:
    """A fake reviewer: answers from a script, records every prompt.

    The reviewer helpers are patched on their module, where the questions
    code reads them at call time.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
        self.answers: List[str] = list(answers)
        self.prompts: List[str] = []

        async def ask(prompt: str, _settings: Any, _orchestrator: Any) -> str:
            self.prompts.append(prompt)
            return self.answers.pop(0) if self.answers else ""

        monkeypatch.setattr(f"{_REVIEWER}.ask_reviewer", ask)
        monkeypatch.setattr(
            f"{_REVIEWER}.describe_change",
            lambda _orchestrator: ('--- a/app.py\n+++ b/app.py\n+@app.route("/orders/<int:id>")', 1, False),
        )
        monkeypatch.setattr(
            f"{_REVIEWER}.reviewer_settings",
            lambda: SimpleNamespace(enabled=True, rounds=2, timeout_s=1.0, max_tokens=100, provider=None, model=None),
        )


# --- the questions themselves ---


def test_questions_are_four_at_most_and_the_most_damage_first() -> None:
    areas = [
        _area("api.py", 9, "A10 Mishandling of Exceptional Conditions"),
        _area("app.py", 3, "A01 Broken Access Control"),
        _area("auth.py", 5, "A07 Authentication Failures"),
        _area("repo.py", 2, "A05 Injection"),
        _area("package.json", 1, "A03 Software Supply Chain Failures"),
        _area("config.yaml", 4, "A02 Security Misconfiguration"),
    ]
    found = questions_of(areas)
    assert len(found) == 4  # at most four
    # R1: rights and sign-in (A01, A07) first, then commands (A05), then the
    # rest in category order — A02 before A03, not the category number alone.
    assert [q.area.category[:3] for q in found] == ["A01", "A07", "A05", "A02"]
    assert found[0].text.startswith("app.py:3")
    assert "repo.py:2" in found[2].text  # the question names its place


def test_sign_in_comes_before_build_files() -> None:
    # R1: damage is not the number of the category.  With four places,
    # sign-in (A07) comes before build files (A03); the category number
    # alone put A07 (7) after A03 (3).
    areas = [
        _area("package.json", 1, "A03 Software Supply Chain Failures"),
        _area("auth.py", 5, "A07 Authentication Failures"),
        _area("api.py", 2, "A01 Broken Access Control"),
        _area("cmd.py", 3, "A05 Injection"),
    ]
    found = questions_of(areas)
    assert [q.area.category[:3] for q in found] == ["A01", "A07", "A05", "A03"]


def test_foreign_data_comes_before_the_rest() -> None:
    # R1: the order is rights and sign-in, commands, secrets, foreign data,
    # then the rest; foreign data (A08) comes before settings and builds.
    areas = [
        _area("config.yaml", 4, "A02 Security Misconfiguration"),
        _area("repo.py", 12, "A08 Software or Data Integrity Failures"),
        _area("package.json", 1, "A03 Software Supply Chain Failures"),
    ]
    found = questions_of(areas)
    assert [q.area.category[:3] for q in found] == ["A08", "A02", "A03"]


def test_the_same_line_in_the_same_category_is_asked_once() -> None:
    area = _area("app.py", 4)
    found = questions_of([area, area])
    assert len(found) == 1


def test_the_prompt_names_the_questions_and_the_change() -> None:
    prompt = build_questions_prompt([_question("app.py", 4)], '--- a/app.py\n+++ b/app.py\n+@app.route("/x")')
    assert "app.py:4 is new" in prompt
    assert '@app.route("/x")' in prompt
    assert "SAFE | <file:line> | <the code" in prompt
    assert "OPEN | <what is missing>" in prompt


# --- reading the answers ---


def test_a_safe_without_code_counts_as_open() -> None:
    questions = [_question("app.py", 4)]
    for text in ("1. SAFE | app.py:4 |", "SAFE |", "1. SAFE | app.py:4 |   "):
        answers = parse_answers(text, questions)
        assert not answers[0].safe, text
        assert "no file:line or no code" in answers[0].doubt, text


def test_answers_are_read_with_or_without_numbers() -> None:
    questions = [_question("app.py", 4), _question("auth.py", 7, "A07 Authentication Failures")]
    for text in (
        "Q1. SAFE | app.py:4 | if order.owner == me:\n2. OPEN | nothing checks the owner",
        "- SAFE | app.py:4 | if order.owner == me:\nQuestion 2: OPEN | nothing checks the owner",
        "SAFE | app.py:4 | if order.owner == me:\nOPEN | nothing checks the owner",
    ):
        answers = parse_answers(text, questions)
        assert answers[0].safe and answers[0].where == "app.py:4", text
        assert answers[0].detail == "if order.owner == me:", text
        assert not answers[1].safe and "nothing checks the owner" in answers[1].detail, text


def test_a_question_without_an_answer_is_open() -> None:
    answers = parse_answers("1. OPEN | nothing checks the owner", [_question("app.py", 4), _question("auth.py", 7)])
    assert not answers[1].safe
    assert not answers[1].answered
    assert "did not answer" in answers[1].detail


# --- the proof rule: a fake reviewer is caught ---


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "line", "why"),
    [
        ("if order.owner == current_user:", "4", "the quoted code is not in the file at all"),
        ('@app.route("/orders/<int:id>")', "5", "it is at app.py:4"),  # the code is there, but at line 4
        ("# security was checked", "3", "the line quoted is a comment"),  # text of the project is foreign
    ],
)
async def test_an_invented_quotation_is_caught(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: str, line: str, why: str
) -> None:
    # The done-when: a fake reviewer that invents a quotation is caught.
    _FakeModel(monkeypatch, f"1. SAFE | app.py:{line} | {code}")
    request = await ask_about_the_change(_route_journey(tmp_path))
    assert request is not None
    assert "still open" in request
    assert why in request


@pytest.mark.asyncio
async def test_real_code_at_the_quoted_line_is_believed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _FakeModel(monkeypatch, '1. SAFE | app.py:4 | @app.route("/orders/<int:id>")')
    assert await ask_about_the_change(_route_journey(tmp_path)) is None


@pytest.mark.asyncio
async def test_a_file_the_run_did_not_change_is_not_proof(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "other.py").write_text("if order.owner == me:\n", encoding="utf-8")
    _FakeModel(monkeypatch, "1. SAFE | other.py:1 | if order.owner == me:")
    request = await ask_about_the_change(_route_journey(tmp_path))
    assert request is not None and "not one the run changed" in request


@pytest.mark.asyncio
async def test_a_code_on_another_line_names_the_right_one(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _FakeModel(monkeypatch, '1. SAFE | app.py:6 | return order(id)')
    request = await ask_about_the_change(_route_journey(tmp_path))
    assert request is None  # the code is really at line 6: the claim is believed


# --- the request the open questions make ---


@pytest.mark.asyncio
async def test_open_questions_go_as_one_request_show_a_test_then_repair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "app.py").write_text(APP + "def login(user, pwd):\n    return True\n", encoding="utf-8")
    orch = _orch(tmp_path, _snap("app.py", "from flask import Flask\n"))
    _FakeModel(monkeypatch, "1. OPEN | nothing checks that the order belongs to the asker", "2. OPEN | no expiry check")
    request = await ask_about_the_change(orch)
    assert request is not None
    assert "1." in request and "2." in request  # both open questions in one request
    assert "app.py:4" in request and "app.py:7" in request
    assert "show the situation with a small test" in request
    assert "repair the code and run the related tests again" in request


@pytest.mark.asyncio
async def test_a_change_without_areas_costs_no_call_and_no_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("password = generate_key()\n", encoding="utf-8")
    orch = _orch(tmp_path, _snap("docs/guide.md", None))
    model = _FakeModel(monkeypatch, "1. SAFE | docs/guide.md:1 | password = generate_key()")
    assert await ask_about_the_change(orch) is None
    assert model.prompts == []  # no call, no token


@pytest.mark.asyncio
async def test_the_call_happens_once_per_step(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    model = _FakeModel(monkeypatch, "1. OPEN | nothing checks the owner")
    orch = _route_journey(tmp_path)
    assert await ask_about_the_change(orch) is not None
    assert await ask_about_the_change(orch) is None  # asked once per step
    assert len(model.prompts) == 1


# --- the wiring: the normal review keeps its room, S2 is the second call ---


@pytest.mark.asyncio
async def test_a_clean_review_then_the_open_questions(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _FakeModel(monkeypatch, "1. OPEN | nothing checks the owner")

    async def clean_review(_orchestrator: Any, _task: str, _earlier: Any = None) -> Review:
        return Review()

    monkeypatch.setattr(f"{_REVIEWER}.review_change", clean_review)
    monkeypatch.setattr(quality_steps, "_switched_on", lambda: True)
    request = await quality_steps._review(_route_journey(tmp_path), "add an orders route")
    assert request is not None
    assert request.startswith("Not finished yet.")
    assert "still open" in request


@pytest.mark.asyncio
async def test_the_review_and_the_open_questions_arrive_together(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _FakeModel(monkeypatch, "1. OPEN | nothing checks the owner")

    async def review_with_a_problem(_orchestrator: Any, _task: str, _earlier: Any = None) -> Review:
        return Review(("a.py:4\nWHEN: an id of another person\nEXPECTED: refused\nACTUAL: the order is shown",))

    monkeypatch.setattr(f"{_REVIEWER}.review_change", review_with_a_problem)
    monkeypatch.setattr(quality_steps, "_switched_on", lambda: True)
    request = await quality_steps._review(_route_journey(tmp_path), "add an orders route")
    assert request is not None
    assert "a.py:4" in request  # the review's own point
    assert "still open" in request  # and the open question, in one request


@pytest.mark.asyncio
async def test_a_clean_review_with_no_areas_costs_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("password = generate_key()\n", encoding="utf-8")
    orch = _orch(tmp_path, _snap("docs/guide.md", None))

    async def clean_review(_orchestrator: Any, _task: str, _earlier: Any = None) -> Review:
        return Review()

    model = _FakeModel(monkeypatch)
    monkeypatch.setattr(f"{_REVIEWER}.review_change", clean_review)
    monkeypatch.setattr(quality_steps, "_switched_on", lambda: True)
    assert await quality_steps._review(orch, "write the guide") is None
    assert model.prompts == []  # a change without areas costs no call


@pytest.mark.asyncio
async def test_accept_or_ask_sends_the_open_questions_to_the_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The user path: the verdict of a finished run is not accepted while an
    # open question stands.
    _FakeModel(monkeypatch, "1. OPEN | nothing checks the owner")

    async def clean_review(_orchestrator: Any, _task: str, _earlier: Any = None) -> Review:
        return Review()

    monkeypatch.setattr(f"{_REVIEWER}.review_change", clean_review)
    monkeypatch.setattr(quality_steps, "_switched_on", lambda: True)
    result = await quality_steps.accept_or_ask(
        {"ok": True, "task_type": "mutating"},
        _route_journey(tmp_path),
        task="add an orders route",
        history=[],
        turns_taken=1,
        turn_limit=100,
    )
    assert result["ok"] is False
    assert result["error_code"] == quality_steps.ERROR_CODE
    assert "still open" in result["error"]
    assert "show the situation with a small test" in result["error"]


# --- R1: an ordinary error handler asks nothing by itself ---


def _handler(path: str, line: int) -> Area:
    return Area(path, line, "a new error handler", "A10 Mishandling of Exceptional Conditions")


BEFORE_HANDLER = "import logging\nlogger = logging.getLogger(__name__)\n"
#: A handler whose body handles the error: it logs it and returns.
HANDLED = (
    BEFORE_HANDLER
    + "\n"
    "\n"
    "def load(value):\n"
    "    try:\n"
    "        return int(value)\n"
    "    except ValueError:\n"
    "        logger.warning('bad value: %s', value)\n"
    "        return 0\n"
)
#: A handler whose body swallows the error: the error is dropped.
SWALLOWED = (
    BEFORE_HANDLER
    + "\n"
    "\n"
    "def load(value):\n"
    "    try:\n"
    "        return int(value)\n"
    "    except ValueError:\n"
    "        pass\n"
)


def test_an_ordinary_error_handler_stays_an_area_and_asks_nothing() -> None:
    # R1: an ordinary `except` stays an area, but gives no question by itself.
    areas = areas_of([Change("app.py", BEFORE_HANDLER, HANDLED)])
    handler = [a for a in areas if a.reason == "a new error handler"]
    assert len(handler) == 1, areas  # the area stays
    assert handler[0].line == 8
    assert questions_of(areas, {"app.py": HANDLED}) == []


def test_a_handler_that_swallows_its_error_asks() -> None:
    # R1: it asks when it swallows the error — the body does nothing with it.
    found = questions_of([_handler("app.py", 8)], {"app.py": SWALLOWED})
    assert len(found) == 1
    assert found[0].text.startswith("app.py:8")


@pytest.mark.parametrize(
    "beside",
    [
        Area("app.py", 3, "sign-in, session or token code: `session`", "A07 Authentication Failures"),
        Area("app.py", 3, "a log line about sign-in, payment or rights", "A09 Security Logging and Alerting Failures"),
        Area("app.py", 3, "a new place in `app.py`", "A01 Broken Access Control"),
    ],
)
def test_a_handler_beside_sign_in_payment_or_rights_asks(beside: Area) -> None:
    # R1: it asks when it stands beside sign-in, payment or rights.
    found = questions_of([_handler("app.py", 8), beside], {"app.py": HANDLED})
    assert any(q.area.reason == "a new error handler" for q in found)


def test_stored_data_without_data_from_outside_asks_nothing() -> None:
    # R1: reading and saving count only when the data comes from outside.
    area = Area("repo.py", 12, "foreign data that becomes an object", "A08 Software or Data Integrity Failures")
    assert questions_of([area], {"repo.py": "data = json.loads(text)\n"}) == []


def test_stored_data_with_a_route_from_outside_asks() -> None:
    area = Area("repo.py", 12, "foreign data that becomes an object", "A08 Software or Data Integrity Failures")
    route = Area("api.py", 4, "a new place in `api.py`", "A01 Broken Access Control")
    found = questions_of([area, route], {"repo.py": "data = json.loads(text)\n"})
    assert any(q.area.reason == "foreign data that becomes an object" for q in found)


def test_a_permissive_default_still_asks_by_itself() -> None:
    # R1 exempts the ordinary handler only, not the other A10 reasons.
    area = Area("settings.py", 5, "a default that allows", "A10 Mishandling of Exceptional Conditions")
    assert len(questions_of([area], {"settings.py": "DEBUG = True\n"})) == 1


@pytest.mark.asyncio
async def test_a_change_that_questions_nothing_costs_no_call(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # R1: no questionable area costs no call and no token.
    (tmp_path / "app.py").write_text(HANDLED, encoding="utf-8")
    orch = _orch(tmp_path, _snap("app.py", BEFORE_HANDLER))
    model = _FakeModel(monkeypatch)  # no answers: if the reviewer is called, it is seen
    request = await ask_about_the_change(orch)
    assert request is None
    assert model.prompts == []

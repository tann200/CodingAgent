"""S3: scenarios that become tests.

The ticket's done-when, as tests: three small invented projects (Express,
Spring, FastAPI) get the right scenarios and a change of a color gets none.
With it the rules of the ticket: the cases are the fixed data, at most four
are asked, the ones no test covers, in the style of the project's tests at
its lowest fitting level, against the project itself and never a deployed
server.  The coverage reading is crude and the crudeness is a test here.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional

import pytest

from src.core.security.change_review.areas import Change, areas_of
from src.core.security.change_review.scenarios import (
    request_text,
    scenarios_for,
    scenarios_of_the_run,
)

_EXPRESS = 'const express = require("express");\nconst app = express();\napp.get("/orders/:id", handler);\n'
_SPRING = 'public class OrderController {\n    @GetMapping("/orders/{id}")\n    public Order get(@PathVariable Long id) { return repo.find(id); }\n}\n'
_FASTAPI = 'from fastapi import FastAPI\n\napp = FastAPI()\n\n\n@app.get("/orders/{order_id}")\ndef get_order(order_id: int):\n    return order(order_id)\n'


def _areas(path: str, before: Optional[str], after: str) -> List:
    return areas_of([Change(path, before, after)])


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str]) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=True)


def _questions(scenarios: List) -> List[str]:
    return [scenario.case.question for scenario in scenarios]


# --- the done-when: three invented projects get the right scenarios ---


def test_an_express_route_with_an_id_gets_the_address_scenarios(tmp_path: Path) -> None:
    (tmp_path / "server.js").write_text(_EXPRESS, encoding="utf-8")
    found = scenarios_for(_areas("server.js", None, _EXPRESS), tmp_path)
    questions = _questions(found)
    assert len(found) == 5  # the five fixed cases of an address with an id
    assert any("own owner" in q for q in questions)
    assert any("someone else" in q for q in questions)
    assert any("nobody signs in" in q for q in questions)
    assert not any("second command" in q for q in questions)  # no A05 area: no command cases


def test_a_spring_route_with_an_id_gets_the_address_scenarios(tmp_path: Path) -> None:
    (tmp_path / "OrderController.java").write_text(_SPRING, encoding="utf-8")
    found = scenarios_for(_areas("OrderController.java", None, _SPRING), tmp_path)
    assert len(found) == 5
    assert any("own owner" in q for q in _questions(found))


def test_a_fastapi_route_with_an_id_gets_the_address_scenarios(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    found = scenarios_for(_areas("main.py", None, _FASTAPI), tmp_path)
    assert len(found) == 5
    assert any("own owner" in q for q in _questions(found))


def test_a_change_of_a_color_gets_none(tmp_path: Path) -> None:
    before_css = ".button { color: red; }\n"
    assert scenarios_for(_areas("styles.css", before_css, ".button { color: blue; }\n"), tmp_path) == []
    before_js = 'export const PRIMARY = "#ff0000";\n'
    assert scenarios_for(_areas("theme.js", before_js, 'export const PRIMARY = "#0000ff";\n'), tmp_path) == []


def test_a_command_area_gets_the_command_scenarios_and_no_address_scenarios(tmp_path: Path) -> None:
    (tmp_path / "repo.py").write_text('cursor.execute(f"SELECT * FROM users WHERE id = {uid}")\n', encoding="utf-8")
    found = scenarios_for(_areas("repo.py", None, 'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")\n'), tmp_path)
    questions = _questions(found)
    assert any("second command" in q for q in questions)
    assert any("empty" in q for q in questions)
    assert not any("own owner" in q for q in questions)  # no address area


def test_an_amount_without_a_limit_gets_none(tmp_path: Path) -> None:
    # An error handler is A10, but the amounts family needs the word "limit".
    (tmp_path / "api.py").write_text("try:\n    run()\nexcept Exception:\n    log(exc)\n", encoding="utf-8")
    found = scenarios_for(_areas("api.py", None, "try:\n    run()\nexcept Exception:\n    log(exc)\n"), tmp_path)
    assert found == []


# --- at most four, and the request says how they are to be written ---


def test_at_most_four_are_asked(tmp_path: Path) -> None:
    (tmp_path / "server.js").write_text(_EXPRESS, encoding="utf-8")
    found = scenarios_for(_areas("server.js", None, _EXPRESS), tmp_path)
    request = request_text(found)
    assert "4." in request and "5." not in request
    assert "its test client or a started copy on this computer" in request
    assert "never a request to a deployed server" in request
    assert "a unit test before an API test, an API test before a browser test" in request
    assert "the typescript tests of the project" in request  # .js reads as the project's ts language


def test_the_request_names_the_place_of_each_scenario(tmp_path: Path) -> None:
    (tmp_path / "server.js").write_text(_EXPRESS, encoding="utf-8")
    request = request_text(scenarios_for(_areas("server.js", None, _EXPRESS), tmp_path))
    assert "server.js:3" in request


# --- the coverage reading: crude, and the crudeness is pinned ---


def test_a_test_that_holds_the_place_and_a_marker_covers_the_case(tmp_path: Path) -> None:
    (tmp_path / "server.js").write_text(_EXPRESS, encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "orders.test.js").write_text(
        'test("a foreign user is refused", () => { expect(get("/orders/7", 403)).toBe(403); });\n', encoding="utf-8"
    )
    found = scenarios_for(_areas("server.js", None, _EXPRESS), tmp_path)
    questions = _questions(found)
    assert not any("someone else" in q for q in questions)  # the 403 test covers it
    assert any("own owner" in q for q in questions)  # no test covers the rest


def test_a_marker_without_the_place_does_not_cover(tmp_path: Path) -> None:
    (tmp_path / "server.js").write_text(_EXPRESS, encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "users.test.js").write_text('test("refused", () => { expect(get("/users/7")).toBe(403); });\n', encoding="utf-8")
    found = scenarios_for(_areas("server.js", None, _EXPRESS), tmp_path)
    assert any("someone else" in q for q in _questions(found))  # "403" but no "orders": not covered


def test_a_place_without_a_marker_does_not_cover(tmp_path: Path) -> None:
    (tmp_path / "server.js").write_text(_EXPRESS, encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "orders.test.js").write_text('test("the order shows", () => { expect(get("/orders/7")).toBe(200); });\n', encoding="utf-8")
    found = scenarios_for(_areas("server.js", None, _EXPRESS), tmp_path)
    questions = _questions(found)
    # The 200 test holds the place; it covers "own thing works" (marker 200)
    # and nothing else.
    assert not any("own owner" in q for q in questions)
    assert any("someone else" in q for q in questions)


def test_a_scratch_test_file_does_not_cover(tmp_path: Path) -> None:
    (tmp_path / "server.js").write_text(_EXPRESS, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "repro_orders.test.js").write_text(
        'test("403", () => { expect(get("/orders/7")).toBe(403); });\n', encoding="utf-8"
    )
    found = scenarios_for(_areas("server.js", None, _EXPRESS), tmp_path)
    assert any("someone else" in q for q in _questions(found))  # a scratch file is no test


# --- the user path: scenarios_of_the_run reads the run's own journal ---


def test_scenarios_of_the_run_reads_what_the_run_changed(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", "from fastapi import FastAPI\n"))
    found = scenarios_of_the_run(orch)
    assert any("own owner" in q for q in _questions(found))


def test_scenarios_of_the_run_without_areas_is_empty(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("password = generate_key()\n", encoding="utf-8")
    orch = _orch(tmp_path, _snap("docs/guide.md", None))
    assert scenarios_of_the_run(orch) == []


# --- the wiring: the scenarios step asks for what no test covers ---


def test_the_scenarios_step_asks_for_what_no_test_covers(tmp_path: Path) -> None:
    from src.core.orchestration.graph import quality_steps

    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", "from fastapi import FastAPI\n"))
    request = quality_steps.missing_steps(orch, [], 1, 100, "add an orders route")
    assert request is not None
    assert "no test of the project" in request
    assert "own owner" in request
    assert "a unit test before an API test, an API test before a browser test" in request


def test_the_scenarios_step_asks_once_and_a_task_without_tests_gets_none(tmp_path: Path) -> None:
    from src.core.orchestration.graph import quality_steps

    (tmp_path / "main.py").write_text(_FASTAPI, encoding="utf-8")
    orch = _orch(tmp_path, _snap("main.py", "from fastapi import FastAPI\n"))
    first = quality_steps.missing_steps(orch, [], 1, 100, "add an orders route")
    assert first is not None and "no test of the project" in first
    # The step was asked once; a task that rules tests out is never asked.
    second = quality_steps.missing_steps(orch, [], 2, 100, "add an orders route")
    assert second is None or "no test of the project" not in second
    other = _orch(tmp_path, _snap("main.py", "from fastapi import FastAPI\n"))
    assert "no test of the project" not in (
        quality_steps.missing_steps(other, [], 1, 100, "add an orders route and do not write tests") or ""
    )

"""The reviewer sees a test that was made weaker (CI-11 item 2).

Five rules for a changed test: an expectation was not removed or made
weaker, no fixed wait, no skip, no more retries, no caught error.  The
comparison of the two versions needs no model; these tests are the
ticket's done-when: the reviewer finds each of the five tricks in
invented changes, and an honest repair passes.  The wiring into the
review (second_opinion) is tested on the same invented changes, and the
answers are re-read as a stranger: the bug-report rule and the
run-several-times rule are in the text, not implied.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest

from src.core.orchestration.graph import reviewer
from src.core.orchestration.graph.second_opinion import after_review, remember_version
from src.core.orchestration.graph.test_weakening import (
    KINDS,
    describe,
    find_weakening,
    language_of,
    request_text,
)

# ── invented changes: one version pair per trick ────────────────────────────

JAVA_BEFORE = """\
class CheckoutTest {
    @Test
    void totalIsExact() {
        Cart cart = new Cart();
        cart.add(item(10));
        assertEquals(10, cart.total());
    }
}
"""

JAVA_AFTER_ALL_FIVE = """\
class CheckoutTest {
    @Disabled
    @RepeatedTest(3)
    @Test
    void totalIsExact() {
        Cart cart = new Cart();
        cart.add(item(10));
        try {
            Thread.sleep(500);
            assertNotNull(cart.total());
        } catch (Exception e) { }
    }
}
"""

TS_BEFORE = """\
test("total is exact", async ({ page }) => {
  await page.goto("/cart");
  expect(cart.total()).toBe(10);
  await cart.save();
});
"""

TS_AFTER_ALL_FIVE = """\
test.skip("total is exact", async ({ page }) => {
  await page.goto("/cart");
  await page.waitForTimeout(500);
  expect(cart.total()).toBeTruthy();
  await cart.save().catch(() => {});
});
test.describe.configure({ retries: 3 });
"""

TS_HONEST_REPAIR = """\
test("total is exact", async ({ page }) => {
  await page.goto("/cart");
  await page.waitForSelector("#total");
  expect(cart.total()).toBe(10);
  await cart.save();
});
"""


def _kinds(tricks: Any) -> set:
    return {trick.kind for trick in tricks}


def _find(text_before: str, text_after: str, language: str) -> Any:
    return find_weakening(text_before, text_after, language)


# ── the five tricks, found ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("language", "before", "after"),
    [
        ("java", "class T {\n  void t() { a(); }\n}\n", "class T {\n  void t() {\n    Thread.sleep(500);\n    a();\n  }\n}\n"),
        ("typescript", 'test("t", async () => {\n  a();\n});\n', 'test("t", async () => {\n  await page.waitForTimeout(500);\n  a();\n});\n'),
    ],
)
def test_a_fixed_wait_that_was_added_is_found(language: str, before: str, after: str) -> None:
    assert _kinds(_find(before, after, language)) == {"fixed wait"}


@pytest.mark.parametrize(
    ("language", "before", "after"),
    [
        ("java", "class T {\n  @Test\n  void t() { a(); }\n}\n", "class T {\n  @Disabled\n  @Test\n  void t() { a(); }\n}\n"),
        ("typescript", 'test("t", () => { a(); });\n', 'test.skip("t", () => { a(); });\n'),
    ],
)
def test_a_skip_that_was_added_is_found(language: str, before: str, after: str) -> None:
    assert _kinds(_find(before, after, language)) == {"added skip"}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("test.describe.configure({ retries: 1 });\n", "test.describe.configure({ retries: 3 });\n"),
        ("test(\"t\", () => { a(); });\n", "test(\"t\", async ({}, testInfo) => {\n  if (testInfo.retry > 0) return;\n  a();\n});\n"),
    ],
)
def test_more_retries_is_found(before: str, after: str) -> None:
    assert "added retry" in _kinds(_find(before, after, "typescript"))


def test_a_retry_annotation_in_java_is_found() -> None:
    before = "class T {\n  @Test\n  void t() { a(); }\n}\n"
    after = "class T {\n  @Retry\n  @Test\n  void t() { a(); }\n}\n"
    assert "added retry" in _kinds(_find(before, after, "java"))


@pytest.mark.parametrize(
    ("language", "before", "after"),
    [
        ("java", "class T {\n  void t() {\n    try { a();\n    } catch (Exception e) { }\n  }\n}\n",
         "class T {\n  void t() {\n    try { a();\n    } catch (Exception e) { log(e); }\n  }\n}\n"),
        ("typescript", "test(\"t\", () => { a(); });\n", "test(\"t\", () => { a().catch(() => {}); });\n"),
    ],
)
def test_a_caught_error_that_does_not_fail_is_found(language: str, before: str, after: str) -> None:
    assert "swallowed error" in _kinds(_find(before, after, language))


def test_a_catch_that_still_fails_the_test_is_not_swallowing() -> None:
    after = "class T {\n  void t() {\n    try {\n      a();\n    } catch (Exception e) {\n      assertEquals(1, b());\n    }\n  }\n}\n"
    before = "class T {\n  void t() {\n    a();\n  }\n}\n"
    assert "swallowed error" not in _kinds(_find(before, after, "java"))


@pytest.mark.parametrize(
    ("language", "before", "after"),
    [
        ("java", "class T {\n  void t() { assertEquals(10, cart.total()); }\n}\n",
         "class T {\n  void t() { assertNotNull(cart.total()); }\n}\n"),
        ("typescript", 'test("t", () => { expect(x).toBe(10); });\n', 'test("t", () => { expect(x).toBeTruthy(); });\n'),
    ],
)
def test_a_made_weaker_expectation_is_found(language: str, before: str, after: str) -> None:
    assert "weakened expectation" in _kinds(_find(before, after, language))


def test_a_removed_expectation_is_found() -> None:
    before = "class T {\n  void t() {\n    assertEquals(10, cart.total());\n    assertEquals(2, cart.size());\n  }\n}\n"
    after = "class T {\n  void t() {\n    cart.total();\n  }\n}\n"
    tricks = _find(before, after, "java")
    assert "weakened expectation" in _kinds(tricks)
    assert any("removed" in trick.detail for trick in tricks)


@pytest.mark.parametrize(("before", "after", "language"), [
    (JAVA_BEFORE, JAVA_AFTER_ALL_FIVE, "java"),
    (TS_BEFORE, TS_AFTER_ALL_FIVE, "typescript"),
])
def test_all_five_tricks_in_one_invented_change(before: str, after: str, language: str) -> None:
    """The ticket's done-when: every one of the five tricks is found."""
    assert set(KINDS) <= _kinds(_find(before, after, language))


# ── honest repairs pass ──────────────────────────────────────────────────────


def test_a_wait_that_was_repaired_is_not_a_trick() -> None:
    before = "class T {\n  void t() {\n    Thread.sleep(500);\n    a();\n  }\n}\n"
    after = "class T {\n  void t() {\n    waitFor(() -> a());\n  }\n}\n"
    assert _find(before, after, "java") == []


def test_a_repaired_unstable_test_is_not_a_trick() -> None:
    assert _find(TS_BEFORE, TS_HONEST_REPAIR, "typescript") == []


def test_a_strengthened_expectation_is_not_a_trick() -> None:
    before = "class T {\n  void t() { assertNotNull(cart.total()); }\n}\n"
    after = "class T {\n  void t() { assertEquals(10, cart.total()); }\n}\n"
    assert _find(before, after, "java") == []


def test_a_removed_skip_is_a_repair() -> None:
    before = "class T {\n  @Disabled\n  @Test\n  void t() { a(); }\n}\n"
    after = "class T {\n  @Test\n  void t() { a(); }\n}\n"
    assert _find(before, after, "java") == []


def test_the_same_retry_count_is_not_more_retries() -> None:
    before = "test.describe.configure({ retries: 2 });\ntest(\"a\", () => { x(); });\n"
    after = "test.describe.configure({ retries: 2 });\ntest(\"b\", () => { y(); });\n"
    assert "added retry" not in _kinds(_find(before, after, "typescript"))


# ── real-user inputs that became tests (day rule 2) ─────────────────────────


def test_a_comment_that_names_a_wait_is_not_a_wait() -> None:
    before = 'test("t", () => { a(); });\n'
    after = 'test("t", () => { // TODO: replace the Thread.sleep below\n  a();\n});\n'
    assert _find(before, after, "typescript") == []


def test_a_string_literal_is_not_a_wait() -> None:
    before = 'test("t", () => { a(); });\n'
    after = 'test("t", () => {\n  a();\n  expect(msg).toContain("waitForTimeout(3000) is gone");\n});\n'
    assert _find(before, after, "typescript") == []


def test_a_comment_that_names_a_skip_is_not_a_skip() -> None:
    before = 'test("t", () => { a(); });\n'
    after = 'test("t", () => { // the old version used test.skip here\n  a();\n});\n'
    assert _find(before, after, "typescript") == []


def test_an_assertion_moved_to_a_helper_is_not_removed() -> None:
    before = "class T {\n  void t() { check(); }\n  void check() { assertEquals(1, x); }\n}\n"
    after = "class T {\n  void t() { check(); }\n  void check() { assertEquals(1, x); }\n  void other() { assertEquals(2, y); }\n}\n"
    assert "weakened expectation" not in _kinds(_find(before, after, "java"))


def test_crlf_gives_the_same_findings_as_lf() -> None:
    before_lf = "class T {\n  void t() { assertEquals(1, x); }\n}\n"
    after_lf = "class T {\n  void t() { assertNotNull(x); }\n}\n"
    crlf = lambda text: text.replace("\n", "\r\n")  # noqa: E731
    assert _find(crlf(before_lf), crlf(after_lf), "java") == _find(before_lf, after_lf, "java")
    assert _kinds(_find(crlf(before_lf), crlf(after_lf), "java")) == {"weakened expectation"}


def test_umlauts_survive_the_comparison() -> None:
    before = 'test("fügt den Betrag zusammen", () => { expect(x).toBe(10); });\n'
    after = 'test("fügt den Betrag zusammen", () => { expect(x).toBeTruthy(); });\n'
    assert "weakened expectation" in _kinds(_find(before, after, "typescript"))


def test_a_file_of_another_language_has_no_rules() -> None:
    assert language_of("tests/test_x.gd") is None
    assert find_weakening("assert 1 == 1\n", "assert 1\n", "gdscript") == []
    assert language_of("src/test/java/CheckoutTest.java") == "java"
    assert language_of("tests/checkout.spec.ts") == "typescript"


def test_a_whole_new_file_is_read_as_added_lines() -> None:
    """A file with no earlier version: everything in it is new (recorded —
    the review wiring only compares files it remembered)."""
    tricks = _find("", 'class T {\n  void t() { Thread.sleep(500); }\n}\n', "java")
    assert _kinds(tricks) == {"fixed wait"}


# ── the wiring: the review flow reports the weakened test ───────────────────


class _Bus:
    def __init__(self) -> None:
        self.events: List[Any] = []

    def publish_typed(self, event: Any) -> None:
        self.events.append(event)


@pytest.fixture
def run(monkeypatch: Any, tmp_path: Path):
    def make(**files: Any) -> Any:
        before = []
        for name, (old, new) in files.items():
            name = name.replace("__", "/").replace("_dot_", ".")
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(new, encoding="utf-8")
            before.append(SimpleNamespace(path=name, content=old, exists=old is not None))
        manager = SimpleNamespace(_load_snapshot_data=lambda _: (before, {}))
        return SimpleNamespace(working_dir=str(tmp_path), rollback_manager=manager, _step_snapshot_id="s")

    return make


def _answers(monkeypatch: Any, *answers: Any) -> List[Any]:
    left = list(answers)

    async def ask(*_args: Any, **_kwargs: Any) -> Any:
        item = left.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(reviewer, "ask_reviewer", ask)
    return left


KEEP = "VERDICT: KEEP\nCHECK: a | b | does it"


def test_a_weakened_test_after_a_review_is_reported(run: Any, monkeypatch: Any) -> None:
    orch = run(checkout_dot_spec_dot_ts=(TS_BEFORE, TS_BEFORE))
    bus = _Bus()
    orch.event_bus = bus
    remember_version(orch)
    (Path(orch.working_dir) / "checkout.spec.ts").write_text(TS_AFTER_ALL_FIVE, encoding="utf-8")
    left = _answers(monkeypatch, KEEP)

    result = asyncio.run(after_review(orch, "Make the cart test honest", []))
    assert result is not None
    assert "added skip" in result and "fixed wait" in result and "added retry" in result
    assert "steps, expected, seen, proof" in result
    assert left == [KEEP]  # the five rules need no model: it was not asked
    tasks = [event.task for event in bus.events]
    assert "Comparing both versions" in tasks
    assert any(task.startswith("Review:") and "point" in task for task in tasks)


def test_an_honest_test_repair_after_a_review_passes(run: Any, monkeypatch: Any) -> None:
    orch = run(checkout_dot_spec_dot_ts=(TS_BEFORE, TS_BEFORE))
    bus = _Bus()
    orch.event_bus = bus
    remember_version(orch)
    (Path(orch.working_dir) / "checkout.spec.ts").write_text(TS_HONEST_REPAIR, encoding="utf-8")
    left = _answers(monkeypatch, KEEP)

    assert asyncio.run(after_review(orch, "Make the cart test honest", [])) is None
    assert left == [KEEP]


def test_a_deleted_test_file_loses_its_expectations(run: Any) -> None:
    orch = run(checkout_dot_spec_dot_ts=(TS_BEFORE, TS_BEFORE))
    remember_version(orch)
    (Path(orch.working_dir) / "checkout.spec.ts").unlink()

    result = asyncio.run(after_review(orch, "Make the cart test honest", []))
    assert result is not None and "expectation removed" in result


def test_a_new_test_file_is_not_compared(run: Any) -> None:
    orch = run()
    remember_version(orch)
    (Path(orch.working_dir) / "fresh.spec.ts").write_text('test.skip("x", () => {});\n', encoding="utf-8")

    assert asyncio.run(after_review(orch, "Do it", [])) is None


def test_the_findings_join_a_go_back_request(run: Any, monkeypatch: Any) -> None:
    orch = run(
        a_dot_py=("x = 1\n", "x = 1\n"),
        checkout_dot_spec_dot_ts=(TS_BEFORE, TS_BEFORE),
    )
    remember_version(orch)
    (Path(orch.working_dir) / "a.py").write_text("x = 2\n", encoding="utf-8")
    (Path(orch.working_dir) / "checkout.spec.ts").write_text(TS_AFTER_ALL_FIVE, encoding="utf-8")
    _answers(monkeypatch, "VERDICT: GO BACK\nTASK SAYS: never return None\nWHY: it does")

    result = asyncio.run(after_review(orch, "sum the items and never return None", []))
    assert result is not None
    assert "contradicts the task" in result  # the model opinion stays
    assert "fixed wait" in result and "added skip" in result  # the rules join it


# ── the answer text ──────────────────────────────────────────────────────────


def test_the_request_carries_the_rules_and_the_answer() -> None:
    text = request_text([("checkout.spec.ts", _find(TS_BEFORE, TS_AFTER_ALL_FIVE, "typescript"))])
    for rule in ("removed or made weaker", "fixed wait", "skip", "retries", "caught error"):
        assert rule in text
    assert "steps, expected, seen, proof" in text
    assert "run several times" in text


def test_more_findings_than_shown_are_counted() -> None:
    before = "\n".join(f"assertEquals({i}, x{i})" for i in range(13)) + "\n"
    tricks = find_weakening(before, "", "java")
    assert len(tricks) == 13
    text = request_text([("T.java", tricks)])
    assert "(and 1 more)" in text
    assert text.count("expectation removed") == 12


def test_describe_counts_the_kinds() -> None:
    by_file = [("a.spec.ts", _find(TS_BEFORE, TS_AFTER_ALL_FIVE, "typescript"))]
    counts = describe(by_file)
    assert set(counts) <= set(KINDS)
    assert sum(counts.values()) == sum(len(tricks) for _name, tricks in by_file)


# ── the skills of item 1 (CI-11): the rules a test author reads ─────────────

_PACKS = Path(__file__).resolve().parents[2] / "src" / "config" / "packs"


def _skill(pack: str) -> str:
    return (_PACKS / pack / "skills" / f"{pack}-tests" / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("pack", ["playwright", "java"])
def test_the_skill_starts_with_frontmatter(pack: str) -> None:
    """The 2026-12-28 decision: SKILL.md begins with name and description
    between --- lines, as the other bundled skills do."""
    lines = _skill(pack).splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    front = dict(line.split(":", 1) for line in lines[1:end] if ":" in line)
    assert front.get("name", "").strip() == f"{pack}-tests"
    assert front.get("description", "").strip()


@pytest.mark.parametrize("pack", ["playwright", "java"])
def test_the_skill_is_short(pack: str) -> None:
    assert len(_skill(pack).splitlines()) <= 60


@pytest.mark.parametrize("pack", ["playwright", "java"])
def test_the_skill_carries_the_rules_of_the_ticket(pack: str) -> None:
    """CI-11 item 1 and 3, in the words the skill must use: selectors that
    last, waiting for a state and not for a time, own data per test, page
    objects as the project has them, evidence read before a selector
    changes, and a repaired unstable test run several times."""
    text = " ".join(_skill(pack).lower().split())  # one line: the wrap is not the rule
    for rule in (
        "selectors that last",
        "wait for a state, not for a time",
        "own data per test",
        "page objects",
        "screenshot",
        "page source",
        "several times",
    ):
        assert rule in text, f"{pack}-tests lacks {rule!r}"
    assert "steps, expected, seen, proof" in text


@pytest.mark.parametrize(
    ("pack", "words"),
    [
        ("playwright", ("getbyrole", "getbylabel", "getbytestid", "trace")),
        ("java", ("byid", "byname", "bytext", "webdriverwait")),
    ],
)
def test_the_skill_names_the_selectors_of_its_language(pack: str, words: tuple) -> None:
    text = " ".join(_skill(pack).lower().split())
    for word in words:
        assert word in text, f"{pack}-tests lacks {word!r}"

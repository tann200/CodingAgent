"""N2 (CI-2): ``group_failures`` groups failed and broken cases by cause.

The example (``tests/fixtures/ci``) has four failures.  Grouping must give
three groups:

* refused connection at two addresses (``login works`` 10.0.0.5:8443 and
  ``address is saved`` 10.0.0.7:8443) — one cause, ``surroundings`` filled;
* 41.5 instead of 42 (``total is right``);
* 17.25 instead of 18 (``total with discount``).

The key keeps the expected and received values of an assertion, so the two
wrong amounts stay two causes, while addresses, ports, UUIDs, hex ids,
times, dates, paths and numbers of four or more digits are replaced, so the
refused connection at two addresses stays one cause.

The first line of a trace is compared when the message has no first line,
and lines in ``node_modules``, ``java.``, ``jdk.``, ``org.junit``,
``org.testng``, ``com.codeborne.selenide`` or ``site-packages`` and
code-frame display lines are never used.  Measured on the fixtures: the
first line of a Playwright code-frame trace differs per test even for one
cause (``login works`` starts with a context line, ``address is saved``
ends with the error line), so a code-frame line is display, not cause;
when a message exists, its first line is the key.

The generic ``Error:`` / ``Exception:`` prefix carries no cause: the
Allure forms keep it and the JUnit form drops it for the same failure, so
both forms must give the same groups.  A specific type (``TypeError``,
``java.net.ConnectException``) stays part of the key.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import List

from src.core.ci.failure_groups import Group, group_failures
from src.core.ci.report_files import TestCase, read_report

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ci"


def _failed(path: Path) -> List[TestCase]:
    report = read_report(path)
    return [case for case in report.cases if case.status in ("failed", "broken")]


def _shape(groups: List[Group]):
    """A comparable picture of the grouping: order, members, surroundings."""
    return tuple(
        (group.cause, tuple(sorted(case.name for case in group.cases)), tuple(group.surroundings))
        for group in groups
    )


def _invented(
    name: str,
    message: str,
    trace: str = "",
    start_ms: int = 1_700_000_000_000,
    suite: str = "inv.spec.ts",
) -> TestCase:
    return TestCase(
        name=name,
        full_name=f"{suite} › {name}",
        suite=suite,
        status="failed",
        message=message,
        trace=trace,
        duration_ms=5,
        start_ms=start_ms,
        labels={},
        history_id=None,
        tries=1,
        unstable=False,
        attachments=(),
    )


SELENIDE_TRACE = (
    "Element not found\n"
    "\tat com.codeborne.selenide.impl.WebElementSource.checkCondition(WebElementSource.java:125)\n"
    "\tat com.codeborne.selenide.commands.Should.should(Should.java:43)\n"
    "\tat org.junit.runners.ModelHarness.run(ModelHarness.java:9)\n"
    "\tat java.base/java.lang.Thread.run(Thread.java:1583)\n"
)


def test_the_example_gives_three_groups() -> None:
    for path in (FIXTURES / "allure3-results", FIXTURES / "allure3-report", FIXTURES / "allure2-report"):
        cases = _failed(path)
        assert len(cases) == 4, path
        groups = group_failures(cases)
        assert len(groups) == 3, (path, [g.cause for g in groups])
        members = {frozenset(case.name for case in group.cases): group for group in groups}
        refused = members[frozenset({"login works", "address is saved"})]
        assert len(refused.cases) == 2
        assert refused.surroundings, refused.surroundings  # a hint, not a verdict
        assert any("refused" in word for word in refused.surroundings)
        amounts = members[frozenset({"total is right"})]
        discounts = members[frozenset({"total with discount"})]
        assert len(amounts.cases) == 1 and len(discounts.cases) == 1
        # 41.5 instead of 42, and 17.25 instead of 18, are two causes.
        amount_case = amounts.cases[0]
        assert "Expected: 42" in (amount_case.message or "")
        assert "Received: 41.5" in (amount_case.message or "")
        discount_case = discounts.cases[0]
        assert "Expected: 18" in (discount_case.message or "")
        assert "Received: 17.25" in (discount_case.message or "")
        assert not amounts.surroundings and not discounts.surroundings
        # The cause is the first line of a message, at most 200 characters.
        for group in groups:
            assert len(group.cause) <= 200
            assert "\n" not in group.cause
        assert refused.cause.startswith(("Error: connect ECONNREFUSED", "connect ECONNREFUSED"))


def test_the_junit_form_gives_the_same_three_groups() -> None:
    cases = _failed(FIXTURES / "junit.xml")
    assert len(cases) == 4
    groups = group_failures(cases)
    assert len(groups) == 3, [g.cause for g in groups]
    members = {frozenset(case.name for case in group.cases) for group in groups}
    assert members == {
        frozenset({"login works", "address is saved"}),
        frozenset({"total is right"}),
        frozenset({"total with discount"}),
    }
    refused = next(group for group in groups if len(group.cases) == 2)
    assert refused.surroundings


def test_the_groups_and_order_survive_a_shuffle() -> None:
    cases = _failed(FIXTURES / "allure3-results")
    expected = _shape(group_failures(cases))
    for seed in range(20):
        shuffled = list(cases)
        random.Random(seed).shuffle(shuffled)
        assert _shape(group_failures(shuffled)) == expected, seed


def test_two_hundred_selenide_failures_at_one_selector_are_one_group() -> None:
    cases = [
        _invented(
            f"selenide test {i}",
            "Error: Element not found by selector '#checkout-total'",
            SELENIDE_TRACE,
            start_ms=1_700_000_000_000 + i,
        )
        for i in range(200)
    ]
    groups = group_failures(cases)
    assert len(groups) == 1, [g.cause for g in groups]
    assert len(groups[0].cases) == 200
    # Another selector is another group; the larger group comes first.
    cases += [
        _invented(
            f"other selector test {i}",
            "Error: Element not found by selector '#order-total'",
            SELENIDE_TRACE,
            start_ms=1_700_000_000_100 + i,
        )
        for i in range(50)
    ]
    groups = group_failures(cases)
    assert len(groups) == 2, [g.cause for g in groups]
    assert len(groups[0].cases) == 200 and len(groups[1].cases) == 50
    assert "#checkout-total" in groups[0].cause
    assert "#order-total" in groups[1].cause
    # Shuffled, the same.
    shuffled = list(cases)
    random.Random(7).shuffle(shuffled)
    assert _shape(group_failures(shuffled)) == _shape(groups)


def test_only_failed_and_broken_cases_are_grouped() -> None:
    good = _invented("a passed one", "Error: boom")
    good = TestCase(**{**good.__dict__, "status": "passed"})
    skipped = TestCase(**{**good.__dict__, "name": "skipped one", "status": "skipped"})
    broken = _invented("broken one", "Error: boom")
    broken = TestCase(**{**good.__dict__, "name": "broken one", "status": "broken"})
    groups = group_failures([good, skipped, broken])
    assert len(groups) == 1
    assert [case.name for case in groups[0].cases] == ["broken one"]
    assert group_failures([]) == []
    assert group_failures([good, skipped]) == []


def test_changing_parts_do_not_split_a_group() -> None:
    first = _invented(
        "one",
        "Error: connect ECONNREFUSED 10.0.0.5:8443 at 12:30:45 on 2026-12-29 "
        "(run 550e8400-e29b-41d4-a716-446655440000) in /home/user/shop/a.ts:12:34 after 12345ms",
    )
    second = _invented(
        "two",
        "Error: connect ECONNREFUSED 192.168.0.9:9000 at 06:01:02 on 2027-01-03 "
        "(run 9f1c2b3a-4d5e-4f60-8a71-b2c3d4e5f607) in C:\\work\\other\\b.ts:99:1 after 6789012ms",
        start_ms=1,
    )
    groups = group_failures([first, second])
    assert len(groups) == 1, [g.cause for g in groups]
    assert len(groups[0].cases) == 2


def test_different_amounts_are_different_causes() -> None:
    cases = [
        _invented("a", "Error: expect(received).toBe(expected)\n\nExpected: 42\nReceived: 41.5"),
        _invented("b", "Error: expect(received).toBe(expected)\n\nExpected: 43\nReceived: 41.5", start_ms=2),
        _invented("c", "Error: expect(received).toBe(expected)\n\nExpected: 42\nReceived: 41.6", start_ms=3),
        _invented("d", "Error: expect(received).toBe(expected)\n\nExpected: 42\nReceived: 41.5", start_ms=4),
    ]
    groups = group_failures(cases)
    # a and d are one cause (same values, wherever in the tests); b and c are separate.
    assert len(groups) == 3, [g.cause for g in groups]
    sizes = sorted(len(group.cases) for group in groups)
    assert sizes == [1, 1, 2]


def test_the_largest_group_comes_first_then_the_earliest_start() -> None:
    small = [_invented(f"s{i}", "Error: small problem", start_ms=10 + i) for i in range(2)]
    big_late = [_invented(f"b{i}", "Error: beta problem", start_ms=500 + i) for i in range(3)]
    big_early = [_invented(f"a{i}", "Error: alpha problem", start_ms=1 + i) for i in range(3)]
    groups = group_failures(small + big_late + big_early)
    causes = [group.cause for group in groups]
    assert causes == ["Error: alpha problem", "Error: beta problem", "Error: small problem"]
    assert [len(group.cases) for group in groups] == [3, 3, 2]
    # The two equal-sized groups are ordered by their earliest start.
    assert groups[0].cases[0].start_ms == 1
    assert groups[1].cases[0].start_ms == 500


def test_surroundings_are_hints_from_the_known_words() -> None:
    cases = [
        _invented("refused", "Error: connect ECONNREFUSED 10.0.0.5:8443"),
        _invented("reset", "Error: read ECONNRESET by the peer", start_ms=2),
        _invented("host", "Error: getaddrinfo ENOTFOUND api.shop.internal", start_ms=3),
        _invented("timeout", "Error: connect ETIMEDOUT 10.0.0.5:8443", start_ms=4),
        _invented("memory", "Error: JavaScript heap out of memory", start_ms=5),
        _invented("session", "Error: session not created: remote end closed", start_ms=6),
        _invented("g502", "Error: HTTP 502 Bad Gateway from the edge", start_ms=7),
        _invented("g503", "Error: 503 Service Unavailable", start_ms=8),
        _invented("g504", "Error: 504 Gateway Timeout", start_ms=9),
        _invented("plain", "Error: something else entirely", start_ms=10),
    ]
    groups = group_failures(cases)
    assert len(groups) == 10
    by_name = {case.name: group for group in groups for case in group.cases}
    assert by_name["refused"].surroundings == ("refused or reset connection",)
    assert by_name["reset"].surroundings == ("refused or reset connection",)
    assert by_name["host"].surroundings == ("unknown host",)
    assert by_name["timeout"].surroundings == ("connection time limit",)
    assert by_name["memory"].surroundings == ("out of memory",)
    assert by_name["session"].surroundings == ("session not created",)
    assert by_name["g502"].surroundings == ("HTTP 502",)
    assert by_name["g503"].surroundings == ("HTTP 503",)
    assert by_name["g504"].surroundings == ("HTTP 504",)
    assert by_name["plain"].surroundings == ()


def test_a_case_without_a_message_groups_by_its_trace() -> None:
    first = _invented("no message one", "", trace="Traceback:\n  File \"/app/tests/test_a.py\", line 12, in run\nValueError: bad total")
    second = _invented("no message two", "", trace="Traceback:\n  File \"/app/tests/test_b.py\", line 12, in run\nValueError: bad total", start_ms=2)
    groups = group_failures([first, second])
    # The message is absent, so the first trace line carries the key.  The
    # two lines differ only by the path, and paths are replaced, so the two
    # cases are one group.
    assert len(groups) == 1, [g.cause for g in groups]
    assert len(groups[0].cases) == 2


def test_the_cause_is_truncated_to_200_characters() -> None:
    long_message = "Error: " + "x" * 500
    groups = group_failures([_invented("long", long_message)])
    assert len(groups[0].cause) <= 200
    assert groups[0].cause.startswith("Error: " + "x" * 100)


# --------------------------------------------------------------------------
# D1 (CI-2 second round): the review found these wrong. Each test below is
# one row of the ticket; the night tests above must keep passing.
# --------------------------------------------------------------------------


def test_a_refused_connection_at_two_hosts_is_one_cause() -> None:
    # Row 4: "Connection refused: shop-db:5432" and
    # "Connection refused: auth.local:8443" are one cause, not two.
    cases = [
        _invented("one", "Connection refused: shop-db:5432"),
        _invented("two", "Connection refused: auth.local:8443", start_ms=2),
    ]
    groups = group_failures(cases)
    assert len(groups) == 1, [g.cause for g in groups]
    assert len(groups[0].cases) == 2
    assert "<addr>" in groups[0].cause


def test_an_unknown_host_is_one_cause_wherever_it_happens() -> None:
    # Row 5: getaddrinfo ENOTFOUND api.shop.ee and ... pay.shop.ee are one
    # cause, and the hint word is "unknown host".
    cases = [
        _invented("one", "getaddrinfo ENOTFOUND api.shop.ee"),
        _invented("two", "getaddrinfo ENOTFOUND pay.shop.ee", start_ms=2),
    ]
    groups = group_failures(cases)
    assert len(groups) == 1, [g.cause for g in groups]
    assert groups[0].surroundings == ("unknown host",)


def _net_error_case(name: str, code: str, url: str, start_ms: int) -> TestCase:
    return _invented(
        name,
        f"page.goto: net::{code} at {url}",
        trace=f"    at run (http://localhost:3000/x)\n  1 | page.goto('{url}')\n",
        start_ms=start_ms,
    )


def test_playwright_net_errors_are_one_cause_with_the_right_hint() -> None:
    # Row 6: the same net:: error at two URLs of one host is one cause,
    # with the surroundings hint of the error code.
    expected = {
        "ERR_CONNECTION_REFUSED": ("refused or reset connection",),
        "ERR_NAME_NOT_RESOLVED": ("unknown host",),
        "ERR_CONNECTION_RESET": ("refused or reset connection",),
        "ERR_CONNECTION_TIMED_OUT": ("connection time limit",),
    }
    for code, hint in expected.items():
        cases = [
            _net_error_case("one", code, "http://localhost:3000/a", 1),
            _net_error_case("two", code, "http://localhost:3000/b?x=1", 2),
        ]
        groups = group_failures(cases)
        assert len(groups) == 1, (code, [g.cause for g in groups])
        assert len(groups[0].cases) == 2
        assert groups[0].surroundings == hint, (code, groups[0].surroundings)


def test_the_locator_belongs_to_the_key() -> None:
    # Row 7: locator.click Timeout with waiting for locator('#pay') and
    # with locator('#login') in the call log are two causes; the cause
    # names the locator.
    def click_failure(locator: str, start_ms: int) -> TestCase:
        return _invented(
            f"click {locator}",
            "locator.click: Timeout 30000ms exceeded.\n"
            "=========================== logs ===========================\n"
            f"waiting for locator('{locator}')\n",
            start_ms=start_ms,
        )

    groups = group_failures([click_failure("#pay", 1), click_failure("#login", 2)])
    assert len(groups) == 2, [g.cause for g in groups]
    causes = " ".join(group.cause for group in groups)
    assert "locator('#pay')" in causes and "locator('#login')" in causes
    # The same locator is one cause.
    same = group_failures([click_failure("#pay", 1), click_failure("#pay", 2)])
    assert len(same) == 1

    # Row 8: expect(locator).toBeVisible() failed with Locator: locator('#a')
    # and locator('#b') are two causes.
    def visible_failure(locator: str, start_ms: int) -> TestCase:
        return _invented(
            f"visible {locator}",
            "expect(locator).toBeVisible() failed\n"
            f"Locator: locator('{locator}')\n",
            start_ms=start_ms,
        )

    groups = group_failures([visible_failure("#a", 1), visible_failure("#b", 2)])
    assert len(groups) == 2, [g.cause for g in groups]
    causes = " ".join(group.cause for group in groups)
    assert "locator('#a')" in causes and "locator('#b')" in causes


def test_break_crlf_and_lf_are_the_same_cause() -> None:
    # A Windows user's report carries \r\n; the same text with \n is the
    # same cause.
    cases = [
        _invented("one", "TimeoutError: slow down\r\nsecond line"),
        _invented("two", "TimeoutError: slow down\nsecond line", start_ms=2),
    ]
    groups = group_failures(cases)
    assert len(groups) == 1, [g.cause for g in groups]
    assert "\r" not in groups[0].cause


def test_break_three_address_styles_are_one_cause() -> None:
    # An IPv4, a localhost and a long host name with a port: one cause.
    cases = [
        _invented("one", "Connection refused: 127.0.0.1:5432"),
        _invented("two", "Connection refused: localhost:5432", start_ms=2),
        _invented("three", "Connection refused: db.shop.internal:5432", start_ms=3),
    ]
    groups = group_failures(cases)
    assert len(groups) == 1, [g.cause for g in groups]
    assert groups[0].surroundings == ("refused or reset connection",)


def test_break_a_double_quoted_locator_is_the_same_locator() -> None:
    # Playwright prints both quote styles; one locator is one cause and
    # the cause names it.
    def click_failure(quote_open: str, quote_close: str, start_ms: int) -> TestCase:
        return _invented(
            f"click {start_ms}",
            "locator.click: Timeout 30000ms exceeded.\n"
            f"waiting for locator({quote_open}#pay{quote_close})\n",
            start_ms=start_ms,
        )

    groups = group_failures([click_failure("'", "'", 1), click_failure('"', '"', 2)])
    assert len(groups) == 1, [g.cause for g in groups]
    assert "locator('#pay')" in groups[0].cause


def test_break_a_windows_path_and_a_linux_path_are_one_cause() -> None:
    # The same failure on two runners shows two path shapes; one cause.
    cases = [
        _invented("one", "Error: cannot open C:\\Users\\shop\\config.json"),
        _invented("two", "Error: cannot open /home/shop/config.json", start_ms=2),
    ]
    groups = group_failures(cases)
    assert len(groups) == 1, [g.cause for g in groups]
    assert groups[0].cause == "Error: cannot open <path>"


def test_break_a_colour_in_a_trace_groups_by_the_clean_line() -> None:
    # A case with no message groups by its trace; the colour codes are
    # not part of it.
    first = _invented("no message one", "", trace="\x1b[31mValueError: bad total\x1b[39m")
    second = _invented("no message two", "", trace="ValueError: bad total", start_ms=2)
    groups = group_failures([first, second])
    assert len(groups) == 1, [g.cause for g in groups]
    assert groups[0].cause == "ValueError: bad total"


def test_the_cause_is_the_key_not_the_text_of_the_first_case() -> None:
    # Also: the cause that is shown is the text of the key, not the raw
    # text of the first case.
    cases = [
        _invented("one", "Error: connect ECONNREFUSED 10.0.0.5:8443 at 12:30:45"),
        _invented("two", "Error: connect ECONNREFUSED 10.0.0.7:8443 at 06:01:02", start_ms=2),
    ]
    groups = group_failures(cases)
    assert len(groups) == 1
    assert groups[0].cause == "Error: connect ECONNREFUSED <addr> at <time>"


def test_a_long_message_does_not_cut_the_locator() -> None:
    # Rule 3: a real person must see the whole locator, even when the
    # first line is long; the locator is the part that says what to do.
    first_line = "Timeout " + "y" * 185
    case = _invented(
        "long click",
        first_line + "\nwaiting for locator('#pay-button')\n",
    )
    groups = group_failures([case])
    assert len(groups) == 1
    assert len(groups[0].cause) <= 200
    assert groups[0].cause.endswith("locator('#pay-button')"), groups[0].cause


def test_colours_do_not_split_a_group(tmp_path: Path) -> None:
    # Row 9, the grouping half: a coloured TimeoutError and the same
    # without colours are one cause. The cases come from the reader, so
    # their text carries no colour codes at all.
    import json

    colored = {
        "uuid": "00000000-0000-0000-0000-000000000003",
        "name": "colored",
        "fullName": "s \u203a colored",
        "historyId": "h1",
        "status": "failed",
        "statusDetails": {"message": "\x1b[31mTimeoutError\x1b[39m: slow down", "trace": "t1"},
        "parameters": [],
        "labels": [{"name": "suite", "value": "s"}],
        "attachments": [],
        "steps": [],
        "start": 1,
        "stop": 2,
    }
    plain = {**colored, "uuid": "00000000-0000-0000-0000-000000000004", "name": "plain", "historyId": "h2", "statusDetails": {"message": "TimeoutError: slow down", "trace": "t2"}, "start": 3, "stop": 4}
    (tmp_path / "a-result.json").write_text(json.dumps(colored), encoding="utf-8")
    (tmp_path / "b-result.json").write_text(json.dumps(plain), encoding="utf-8")
    from src.core.ci.report_files import read_report

    cases = [case for case in read_report(tmp_path).cases if case.status == "failed"]
    groups = group_failures(cases)
    assert len(groups) == 1, [g.cause for g in groups]
    assert len(groups[0].cases) == 2
    assert "\x1b" not in groups[0].cause

"""Group failed test cases by their cause (N2, CI-2; second round D1).

``group_failures(cases)`` keeps the ``failed`` and ``broken`` cases and puts
together the ones that share a cause.  The key of a case is:

* the type of the error — a specific type such as ``TypeError`` or
  ``java.net.ConnectException`` stays in the key; the generic ``Error:``
  and ``Exception:`` prefixes are dropped, because the Allure forms keep
  them and the JUnit form drops them for the same failure;
* the first line of the message with changing parts replaced: URLs down
  to their authority, hosts and ports, addresses and ports, the host of
  an ``ENOTFOUND``, UUIDs, hex ids, times, dates, paths and numbers of
  four and more digits.  An assertion keeps its expected and received
  values, so two different wrong amounts are two causes, while a
  connection refused at two addresses is one cause;
* the locators of the case — ``waiting for locator('#pay')`` and
  ``Locator: locator('#a')`` belong to the key, so a timeout at one
  locator and at another are two causes (D1 rows 7 and 8);
* when the message has no first line, the first line of the trace that is
  not in ``node_modules``, ``java.``, ``jdk.``, ``org.junit``,
  ``org.testng``, ``com.codeborne.selenide`` or ``site-packages`` and not
  a code-frame display line.  Measured on the fixtures in
  ``tests/fixtures/ci``: the first line of a Playwright code-frame trace
  differs per test even for one cause, so a display line is never the
  key; when a message exists, its first line is the key.

The cause that is shown is the text of the key — the normalised first
line — not the raw text of the first case; a group with locators names
the locator in it (D1).  Terminal colour codes are removed from every
text before comparing or showing (D1 row 9).

``surroundings`` are hint words (a refused or reset connection, an unknown
host, a connection time limit, out of memory, a session not created, HTTP
502, 503 or 504), not a verdict; the ``net::ERR_`` codes of Playwright
count as their equivalent word.  Groups come largest first, then by the
earliest start; the order does not depend on the order of the input.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Tuple, Union

from src.core.ci.report_files import TestCase, _no_ansi

#: A cause is the first line of a message, at most this many characters.
MAX_CAUSE_LENGTH = 200

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_DATE_RE = re.compile(
    r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b"
)
#: A URL down to its authority: the path and the query change per test
#: (D1 row 6); the host and the port are the changing part already.
_URL_RE = re.compile(r"\b(?:https?|ws|wss)://[^\s/?#]+(?:[/?#][^\s]*)?")
#: A host:port whose host carries a letter, so a time like 12:30 is not
#: taken for one (D1 row 4); the trailing lookahead leaves a longer
#: "file.ts:12:34" run to the path rule, as the night measured.
_HOSTPORT_RE = re.compile(r"\b(?=[\w.-]*[A-Za-z])[\w-]+(?:\.[\w-]+)*:\d{2,5}\b(?!:\d)")
_ADDR_RE = re.compile(
    r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{2,5})?\b"
    r"|" + _HOSTPORT_RE.pattern + r"|\blocalhost\b(?::\d{2,5})?\b"
)
#: The host of an unknown-host error is the changing part (D1 row 5).
_ENOTFOUND_RE = re.compile(r"\b(getaddrinfo\s+)?ENOTFOUND\s+\S+", re.IGNORECASE)
_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:)?(?:[\\/][\w.\-+@%]+)+(?::\d{1,4}(?::\d{1,4})?)?"
)
_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?\b")
_HEX_RE = re.compile(r"\b(?=[0-9a-fA-F]{8,}\b)(?=[0-9a-fA-F]*[a-fA-F])(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{8,}\b")
#: No trailing word boundary: "12345ms" and "6789012ms" must both become
#: "<n>ms"; the digits end at the unit letter, and a longer run of digits
#: is consumed whole by the greedy quantifier.
_BIG_NUM_RE = re.compile(r"\b\d{4,}(?:\.\d+)?")
#: The locator a click or a visibility check waited for (D1 rows 7, 8).
_LOCATOR_RE = re.compile(r"(?:waiting for|Locator:)\s*locator\(['\"]([^'\"]+)['\"]\)")


def _url_authority(match: re.Match) -> str:
    """A URL down to its authority, so /a and /b?x=1 are one cause."""
    scheme, rest = match.group(0).split("://", 1)
    return scheme + "://" + re.split(r"[/?#]", rest, maxsplit=1)[0]


def _enotfound_host(match: re.Match) -> str:
    """Keep the error text, replace the host it could not resolve."""
    prefix = match.group(1) or ""
    return prefix + "ENOTFOUND <host>"


#: Changing parts, in the order they are replaced; the first match wins.
_Replacement = Union[str, Callable[[re.Match], str]]
_REPLACEMENTS: Tuple[Tuple[re.Pattern, _Replacement], ...] = (
    (_UUID_RE, "<uuid>"),
    (_DATE_RE, "<date>"),
    (_URL_RE, _url_authority),
    (_ENOTFOUND_RE, _enotfound_host),
    (_ADDR_RE, "<addr>"),
    (_PATH_RE, "<path>"),
    (_TIME_RE, "<time>"),
    (_HEX_RE, "<hex>"),
    (_BIG_NUM_RE, "<n>"),
)

_TYPE_RE = re.compile(r"^([A-Za-z][\w$.]{0,60})\s*:\s(.*)$")
_GENERIC_TYPES = frozenset({"error", "exception"})

_EXPECTED_RE = re.compile(r"expected\s*:\s*([^\n]+)", re.IGNORECASE)
_RECEIVED_RE = re.compile(r"received\s*:\s*([^\n]+)", re.IGNORECASE)

_TRACE_SKIP = (
    "node_modules",
    "java.",
    "jdk.",
    "org.junit",
    "org.testng",
    "com.codeborne.selenide",
    "site-packages",
)
#: Code-frame display lines: "  3 | ...", "> 5 | ...", "    |   ^", "Traceback:".
_DISPLAY_LINE_RE = re.compile(r"^\s*>?\s*\d+\s*\||^\s*\||^Traceback:$")

#: The hint words of the ticket, in a fixed order; a hint, not a verdict.
#: The net:: codes of Playwright count as their equivalent word (D1 row 6).
_HINTS: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "refused or reset connection",
        re.compile(r"econnrefused|econnreset|err_connection_refused|err_connection_reset|connection(?:\s+was)?\s+refused|connection\s+reset", re.IGNORECASE),
    ),
    (
        "unknown host",
        re.compile(r"enotfound|err_name_not_resolved|unknown\s+host|name\s+not\s+resolved|getaddrinfo", re.IGNORECASE),
    ),
    (
        "connection time limit",
        re.compile(r"etimedout|err_connection_timed_out|connection\s+time[d]?\s*out|connect\s+time[d]?\s*out|timed?\s*out\s+connecting|connect(?:ion)?\s+time(?:r)?out", re.IGNORECASE),
    ),
    (
        "out of memory",
        re.compile(r"out of memory|enomem|heap allocation failed|javascript heap", re.IGNORECASE),
    ),
    (
        "session not created",
        re.compile(r"session not created|unable to create(?:\s+a)?\s+session", re.IGNORECASE),
    ),
    (
        "HTTP 502",
        re.compile(r"bad\s+gateway|http\s*502|status\s*502|code\s*502|502\s*bad\s*gateway", re.IGNORECASE),
    ),
    (
        "HTTP 503",
        re.compile(r"service\s+unavailable|http\s*503|status\s*503|code\s*503|503\s*service\s*unavailable", re.IGNORECASE),
    ),
    (
        "HTTP 504",
        re.compile(r"gateway\s+time-?out|http\s*504|status\s*504|code\s*504|504\s*gateway", re.IGNORECASE),
    ),
)

_FAILING_STATUSES = frozenset({"failed", "broken"})


@dataclass(frozen=True)
class Group:
    """One cause of failure, with the cases that have it and the hint words."""

    __test__ = False  # pytest must not collect this dataclass as a test class

    cause: str
    cases: Tuple[TestCase, ...]
    surroundings: Tuple[str, ...]


def _normalize(text: str) -> str:
    """Replace the changing parts of one line so equal causes stay equal."""
    text = _no_ansi(text)
    for pattern, replacement in _REPLACEMENTS:
        text = pattern.sub(replacement, text)
    return text


def _split_type(first_line: str) -> Tuple[str, str]:
    """Split "SomeError: rest" into its type and its rest.

    The generic ``Error`` and ``Exception`` prefixes carry no cause: the
    Allure forms keep them and the JUnit form drops them for one failure.
    """
    match = _TYPE_RE.match(first_line)
    if match is None:
        return "", first_line
    prefix, rest = match.group(1), match.group(2)
    if prefix.lower() in _GENERIC_TYPES:
        return "", rest
    return prefix, rest


def _assertion_values(case: TestCase) -> Tuple[str, ...]:
    """The expected and received values of an assertion, normalised."""
    text = _no_ansi(f"{case.message or ''}\n{case.trace or ''}")
    found = set()
    for match in _EXPECTED_RE.finditer(text):
        found.add("expected:" + _normalize(match.group(1).strip()))
    for match in _RECEIVED_RE.finditer(text):
        found.add("received:" + _normalize(match.group(1).strip()))
    return tuple(sorted(found))


def _locators(text: str) -> Tuple[str, ...]:
    """The locators a failure waited for, sorted (D1 rows 7 and 8)."""
    return tuple(sorted({match.group(1) for match in _LOCATOR_RE.finditer(text)}))


def _first_key_trace_line(trace: Optional[str]) -> str:
    """The first trace line that can carry a cause, or an empty string."""
    for raw_line in _no_ansi(trace or "").splitlines():
        line = raw_line.strip()
        if not line or _DISPLAY_LINE_RE.match(line):
            continue
        if any(marker in line for marker in _TRACE_SKIP):
            continue
        return line
    return ""


def _key(case: TestCase) -> Tuple[str, str, Tuple[str, ...], Tuple[str, ...]]:
    """The grouping key: type, normalised line, assertion values, locators."""
    message = _no_ansi(case.message or "")
    lines = [line.strip() for line in message.splitlines() if line.strip()]
    values = _assertion_values(case)
    locators = _locators(message + "\n" + _no_ansi(case.trace or ""))
    if lines:
        error_type, body = _split_type(lines[0])
        return (error_type, _normalize(body), values, locators)
    return ("", _normalize(_first_key_trace_line(case.trace)), values, locators)


def _hint_source(case: TestCase) -> str:
    """The message plus the trace lines that can carry a cause.

    Code-frame display lines are skipped: a fixture measured on
    ``tests/fixtures/ci`` shows an assertion case whose trace shows a
    neighbouring test's ``ECONNREFUSED`` line, and that neighbour is not
    the cause of this case.
    """
    parts = [_no_ansi(case.message or "")]
    for line in _no_ansi(case.trace or "").splitlines():
        stripped = line.strip()
        if not stripped or _DISPLAY_LINE_RE.match(stripped):
            continue
        parts.append(stripped)
    return "\n".join(parts)


def _surroundings(cases: Tuple[TestCase, ...]) -> Tuple[str, ...]:
    """The hint words found in the messages and traces of the group."""
    text = "\n".join(_hint_source(case) for case in cases)
    return tuple(word for word, pattern in _HINTS if pattern.search(text))


def _cause(ordered: Tuple[TestCase, ...], locators: Tuple[str, ...]) -> str:
    """The text of the key: the normalised first line, at most 200
    characters, and the locator of the group when it has one (D1)."""
    text = ""
    for case in ordered:
        for line in _no_ansi(case.message or "").splitlines():
            if line.strip():
                text = _normalize(line.strip())[:MAX_CAUSE_LENGTH]
                break
        if text:
            break
    if not text:
        for case in ordered:
            for line in _no_ansi(case.trace or "").splitlines():
                if line.strip():
                    text = _normalize(line.strip())[:MAX_CAUSE_LENGTH]
                    break
            if text:
                break
    for locator in locators:
        named = f"locator('{locator}')"
        if named not in text:
            # The locator is the part that says what to do, so it is
            # never cut: the message text gives way first (rule 3).
            room = max(MAX_CAUSE_LENGTH - len(named) - 1, 0)
            text = (text[:room].rstrip() + " " + named).strip()
        break
    return text


def _member_order(case: TestCase) -> Tuple[bool, int, str, str]:
    return (case.start_ms is None, case.start_ms or 0, case.full_name, case.name)


def group_failures(cases: Iterable[TestCase]) -> List[Group]:
    """Group the failed and broken cases by their cause.

    The largest group comes first, then the earliest start; the order and
    the groups do not depend on the order of the input.
    """
    by_key: Dict[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]], List[TestCase]] = {}
    for case in cases:
        if case.status in _FAILING_STATUSES:
            by_key.setdefault(_key(case), []).append(case)
    ranked: List[Tuple[int, Tuple[bool, int], str, Tuple, Group]] = []
    for key, members in by_key.items():
        ordered = tuple(sorted(members, key=_member_order))
        earliest = min(_member_order(case)[:2] for case in ordered)
        cause = _cause(ordered, key[3])
        group = Group(cause=cause, cases=ordered, surroundings=_surroundings(ordered))
        ranked.append((len(ordered), earliest, cause, key, group))
    ranked.sort(key=lambda item: (-item[0], item[1], item[2], str(item[3])))
    return [item[4] for item in ranked]


__all__ = ["Group", "group_failures"]

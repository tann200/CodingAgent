"""One reader for the four shapes a CI test run arrives in (N1, CI-1).

``read_report(path)`` accepts a folder, a single file or a zip and recognises
the kind by what is in it, not by its name:

* ``*-result.json`` anywhere — raw Allure results, one file per try;
* ``data/test-results/*.json`` — a finished Allure 3 report;
* ``data/test-cases/*.json`` — a finished Allure 2 report;
* JUnit XML whose root is ``testsuite`` or ``testsuites``.

A single JSON file is recognised by its shape, so a finished Allure 2 or 3
file that is given alone is read as what it is (D1).

Several tries of one test become one case with the result of the last try.
The identity of a case includes its parameters and, for JUnit, the suite it
ran in; the ``Retry`` parameter of Playwright and parameters marked
``excluded`` do not (D1).  In JUnit only the ``rerunFailure``,
``flakyFailure``, ``rerunError`` and ``flakyError`` children are tries.

A file that cannot be read is listed in ``unreadable`` and never stops the
rest — including a file whose JSON is nested deeper than the parser can go.
Attachments are named, never opened; no link is followed out of the folder;
text is decoded as utf-8 with ``errors="replace"`` and terminal colour codes
are removed from every text of a case; XML with a ``<!DOCTYPE`` or
``<!ENTITY`` is refused before parsing.  A file in a folder has the same
20 MB per-file limit as a file in a zip.
"""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, List, Mapping, Optional, Tuple

#: Zip limits, counted by what is really read (the plan's trap list).
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_FILES = 50_000

_KIND_RAW = "raw"
_KIND_ALLURE3 = "allure3"
_KIND_ALLURE2 = "allure2"
_KIND_JUNIT = "junit"
_KIND_MIXED = "mixed"
_KIND_EMPTY = "empty"

_STATUS = {"passed": "passed", "failed": "failed", "broken": "broken", "skipped": "skipped"}
_DRIVE = re.compile(r"^[A-Za-z]:")
_ATTACHMENT_LINE = re.compile(r"\[\[ATTACHMENT\|([^\]\r\n]+)\]\]")
#: Terminal colour codes (CSI sequences and lone escapes), D1 row 9.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x1b")

#: The retry parameter of Playwright does not belong to the identity of a
#: case, and neither does a parameter marked ``excluded`` (D1 row 1).
_RETRY_PARAMETER = "Retry"


def _no_ansi(text: str) -> str:
    """Remove terminal colour codes so equal causes stay equal."""
    return _ANSI_RE.sub("", text)


@dataclass(frozen=True)
class Attachment:
    """A named attachment of a case; its content is never opened."""

    name: str
    type: str
    path: str


@dataclass(frozen=True)
class TestCase:
    """One test of one run, with the result of its last try."""

    __test__ = False  # pytest must not collect this dataclass as a test class

    name: str
    full_name: str
    suite: str
    status: str  # failed, broken, passed, skipped or unknown
    message: Optional[str]
    trace: Optional[str]
    duration_ms: Optional[int]
    start_ms: Optional[int]
    labels: dict
    history_id: Optional[str]
    tries: int
    unstable: bool  # passed after a failed try
    attachments: Tuple[Attachment, ...]
    #: Earlier results of this test that the report itself records (the
    #: Allure ``history`` array), oldest first.  Empty when the report
    #: keeps no history (CI-6 uses it to tell a new failure from an old
    #: one without a series of builds).
    history_statuses: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Report:
    """What a reader found: the kind, the cases, and what it could not read."""

    kind: str
    cases: Tuple[TestCase, ...]
    unreadable: Tuple[str, ...]
    total_files: int


class _Unreadable(Exception):
    """A candidate file that cannot be read as a report file."""


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _opt(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if text else None


def _status(value: Any) -> str:
    if value is None:
        return "unknown"
    return _STATUS.get(str(value).strip().lower(), "unknown")


def _int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _millis(start: Any, stop: Any, duration: Any = None) -> Optional[int]:
    given = _int(duration)
    if given is not None:
        return given
    first, last = _int(start), _int(stop)
    if first is not None and last is not None:
        return max(last - first, 0)
    return None


def _labels_dict(items: Any) -> dict:
    """Allure ``labels`` lists become a dict of lists, without colours."""
    labels: dict = {}
    if not isinstance(items, list):
        return labels
    for item in items:
        if isinstance(item, Mapping):
            name = item.get("name")
            if isinstance(name, str) and name:
                value = item.get("value")
                labels.setdefault(_no_ansi(name), []).append(
                    "" if value is None else _no_ansi(str(value))
                )
    return labels


def _suite_of(labels: Mapping) -> str:
    values = labels.get("suite")
    return str(values[0]) if values else ""


def _history_statuses(data: Any) -> Tuple[str, ...]:
    """The Allure ``history`` array becomes the earlier results, oldest first.

    A finished Allure report records the earlier results of a test in its
    ``history`` array; CI-6 reads them to tell a new failure from an old
    one without a series of builds.  Allure lists them newest first, so
    they are reversed into a timeline; only statuses that are known are
    kept (CI-6).  ``()`` when the report keeps no history.
    """
    raw = data.get("history") if isinstance(data, Mapping) else None
    if not isinstance(raw, list):
        return ()
    found: List[str] = []
    for item in raw:
        if isinstance(item, Mapping):
            status = _status(item.get("status"))
            if status != "unknown":
                found.append(status)
    found.reverse()
    return tuple(found)


def _identity_params(data: Any) -> Tuple[Tuple[str, str], ...]:
    """The parameters that belong to the identity of a case, sorted (D1).

    Parameters are part of what a case is: ``currency=EUR`` and
    ``currency=USD`` are two cases.  The ``Retry`` parameter of Playwright
    and parameters marked ``excluded`` do not belong: they mark tries and
    filtered values, not different tests.
    """
    raw = data.get("parameters") if isinstance(data, Mapping) else None
    if not isinstance(raw, list):
        return ()
    found: List[Tuple[str, str]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or "")
        if not name or name == _RETRY_PARAMETER:
            continue
        if item.get("excluded") is True:
            continue
        value = item.get("value")
        found.append((name, "" if value is None else str(value)))
    return tuple(sorted(found))


def _attachments_of_list(items: Any, prefix: str = "") -> List[Attachment]:
    found: List[Attachment] = []
    if not isinstance(items, list):
        return found
    for item in items:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or "")
        source = str(item.get("source") or "")
        if name or source:
            found.append(Attachment(name, str(item.get("type") or ""), prefix + source))
    return found


def _attachments_of_steps(steps: Any, prefix: str = "") -> List[Attachment]:
    found: List[Attachment] = []
    if not isinstance(steps, list):
        return found
    for step in steps:
        if isinstance(step, Mapping):
            found.extend(_attachments_of_list(step.get("attachments"), prefix))
            found.extend(_attachments_of_steps(step.get("steps"), prefix))
    return found


def _attachments_of_allure3(items: Any) -> List[Attachment]:
    found: List[Attachment] = []
    if not isinstance(items, list):
        return found
    for item in items:
        if not isinstance(item, Mapping):
            continue
        link = item.get("link")
        if not isinstance(link, Mapping):
            continue
        name = str(link.get("name") or "")
        original = str(link.get("originalFileName") or "")
        kind = str(link.get("contentType") or item.get("type") or "")
        path = "data/attachments/" + original if original else ""
        if name or path:
            found.append(Attachment(name, kind, path))
    return found


def _unstable(final_status: str, other_statuses: List[str]) -> bool:
    return final_status == "passed" and any(s in ("failed", "broken") for s in other_statuses)


def _case(
    name: str,
    full_name: str,
    suite: str,
    status: str,
    message: Optional[str],
    trace: Optional[str],
    duration_ms: Optional[int],
    start_ms: Optional[int],
    labels: dict,
    history_id: Optional[str],
    tries: int,
    unstable: bool,
    attachments: List[Attachment],
    history_statuses: Tuple[str, ...] = (),
) -> TestCase:
    """One case; no text of it keeps a terminal colour code (D1 row 9)."""
    return TestCase(
        name=_no_ansi(name),
        full_name=_no_ansi(full_name),
        suite=_no_ansi(suite),
        status=status,
        message=_no_ansi(message) if message is not None else None,
        trace=_no_ansi(trace) if trace is not None else None,
        duration_ms=duration_ms,
        start_ms=start_ms,
        labels=labels,
        history_id=_no_ansi(history_id) if history_id is not None else None,
        tries=tries,
        unstable=unstable,
        attachments=tuple(
            Attachment(_no_ansi(item.name), _no_ansi(item.type), _no_ansi(item.path))
            for item in attachments
        ),
        history_statuses=tuple(
            _status(value) for value in history_statuses if _status(value) != "unknown"
        ),
    )


# --------------------------------------------------------------------------
# One parsed report file, before tries are merged.
# --------------------------------------------------------------------------


class _Attempt:
    __slots__ = ("case", "group", "final", "retry")

    def __init__(self, case: TestCase, group: object, final: bool, retry: bool) -> None:
        self.case = case
        self.group = group
        self.final = final
        self.retry = retry


def _parse_raw(data: Any, path: str) -> _Attempt:
    if not isinstance(data, Mapping) or "name" not in data or "status" not in data:
        raise _Unreadable(path)
    labels = _labels_dict(data.get("labels"))
    raw_details = data.get("statusDetails")
    details = raw_details if isinstance(raw_details, Mapping) else {}
    attachments = _attachments_of_list(data.get("attachments"))
    attachments += _attachments_of_steps(data.get("steps"))
    start = _int(data.get("start"))
    case = _case(
        name=str(data.get("name") or ""),
        full_name=str(data.get("fullName") or data.get("name") or ""),
        suite=_suite_of(labels),
        status=_status(data.get("status")),
        message=_opt(details.get("message")),
        trace=_opt(details.get("trace")),
        duration_ms=_millis(data.get("start"), data.get("stop")),
        start_ms=start,
        labels=labels,
        history_id=_opt(data.get("historyId")),
        tries=1,
        unstable=False,
        attachments=attachments,
        history_statuses=_history_statuses(data),
    )
    group = (case.history_id or case.full_name, _identity_params(data))
    return _Attempt(case, group, final=True, retry=False)


def _parse_allure3(data: Any, path: str) -> _Attempt:
    if not isinstance(data, Mapping) or "name" not in data or "status" not in data:
        raise _Unreadable(path)
    labels = _labels_dict(data.get("labels"))
    raw_error = data.get("error")
    error = raw_error if isinstance(raw_error, Mapping) else {}
    raw_test_case = data.get("testCase")
    test_case = raw_test_case if isinstance(raw_test_case, Mapping) else {}
    start = _int(data.get("start"))
    case = _case(
        name=str(data.get("name") or ""),
        full_name=str(data.get("fullName") or data.get("name") or ""),
        suite=_suite_of(labels),
        status=_status(data.get("status")),
        message=_opt(error.get("message")),
        trace=_opt(error.get("trace")),
        duration_ms=_millis(data.get("start"), data.get("stop"), data.get("duration")),
        start_ms=start,
        labels=labels,
        history_id=_opt(test_case.get("externalId")),
        tries=1,
        unstable=False,
        attachments=_attachments_of_allure3(data.get("attachments")),
        history_statuses=_history_statuses(data),
    )
    group = (
        _opt(data.get("testCaseHash"))
        or _opt(data.get("retryHash"))
        or case.full_name,
        _identity_params(data),
    )
    is_retry = bool(data.get("isRetry"))
    return _Attempt(case, group, final=not is_retry, retry=is_retry)


def _parse_allure2(data: Any, path: str) -> _Attempt:
    if not isinstance(data, Mapping) or "name" not in data or "status" not in data:
        raise _Unreadable(path)
    labels = _labels_dict(data.get("labels"))
    raw_timing = data.get("time")
    timing = raw_timing if isinstance(raw_timing, Mapping) else {}
    raw_stage = data.get("testStage")
    stage = raw_stage if isinstance(raw_stage, Mapping) else {}
    attachments = _attachments_of_list(stage.get("attachments"), "data/attachments/")
    attachments += _attachments_of_steps(stage.get("steps"), "data/attachments/")
    start = _int(timing.get("start"))
    case = _case(
        name=str(data.get("name") or ""),
        full_name=str(data.get("fullName") or data.get("name") or ""),
        suite=_suite_of(labels),
        status=_status(data.get("status")),
        message=_opt(data.get("statusMessage")),
        trace=_opt(data.get("statusTrace")),
        duration_ms=_millis(timing.get("start"), timing.get("stop"), timing.get("duration")),
        start_ms=start,
        labels=labels,
        history_id=None,
        tries=1,
        unstable=False,
        attachments=attachments,
        history_statuses=_history_statuses(data),
    )
    is_hidden = bool(data.get("hidden"))
    return _Attempt(case, (case.full_name, _identity_params(data)), final=not is_hidden, retry=is_hidden)


def _junit_message_and_trace(element: Optional[ElementTree.Element]) -> Tuple[Optional[str], Optional[str]]:
    if element is None:
        return None, None
    return _opt(element.get("message")), _opt("".join(element.itertext()))


def _parse_junit(data: Any, path: str) -> List[_Attempt]:
    """Parse one JUnit document; ``None`` means it is not JUnit at all."""
    root = data
    if not isinstance(root.tag, str):
        return []
    if root.tag == "testsuites":
        suites = [element for element in root.iter("testsuite")]
    elif root.tag == "testsuite":
        suites = [root]
    else:
        return []
    attempts: List[_Attempt] = []
    for suite in suites:
        suite_name = str(suite.get("name") or "")
        suite_host = str(suite.get("hostname") or "")
        for element in suite.iter("testcase"):
            attempts.append(_junit_case(element, suite_name, suite_host))
    return attempts


def _junit_case(element: ElementTree.Element, suite_name: str, suite_host: str) -> _Attempt:
    name_attribute = str(element.get("name") or "")
    class_name = str(element.get("classname") or "")
    name = name_attribute.rsplit("\u203a", 1)[-1].strip() if "\u203a" in name_attribute else name_attribute
    full_name = f"{class_name} \u203a {name_attribute}" if class_name else name_attribute
    error = element.find("error")
    failure = element.find("failure")
    skipped = element.find("skipped")
    if error is not None:
        status = "broken"
    elif failure is not None:
        status = "failed"
    elif skipped is not None:
        status = "skipped"
    else:
        status = "passed"
    marker = error if error is not None else failure
    message, trace = _junit_message_and_trace(marker)
    if marker is None and skipped is not None:
        message, trace = _junit_message_and_trace(skipped)
    # Only these four children are tries of the element (D1 row 2).
    reruns = sum(
        1
        for tag in ("rerunFailure", "flakyFailure", "rerunError", "flakyError")
        if element.find(tag) is not None
    )
    duration = None
    raw_time = element.get("time")
    if raw_time:
        try:
            duration = int(float(raw_time) * 1000)
        except ValueError:
            duration = None
    attachments: List[Attachment] = []
    system_out = element.find("system-out")
    if system_out is not None and system_out.text:
        for match in _ATTACHMENT_LINE.finditer(system_out.text):
            reported = match.group(1).strip()
            base = reported.rsplit("/", 1)[-1]
            suffix = base.rsplit(".", 1)[-1] if "." in base else ""
            attachments.append(Attachment(base, suffix, reported))
    case = _case(
        name=name,
        full_name=full_name,
        suite=suite_name or class_name,
        status=status,
        message=message,
        trace=trace,
        duration_ms=duration,
        start_ms=None,
        labels={},
        history_id=None,
        tries=1 + reruns,
        unstable=status == "passed" and reruns > 0,
        attachments=attachments,
    )
    # The suite the test ran in belongs to its identity (D1 row 2): the
    # same class and name in two suites are two cases.
    return _Attempt(
        case, (suite_name, suite_host, class_name, name_attribute), final=True, retry=False
    )


# --------------------------------------------------------------------------
# Merging the tries of one test into one case.
# --------------------------------------------------------------------------


def _merge(attempts: List[_Attempt]) -> List[TestCase]:
    groups: dict = {}
    for attempt in attempts:
        groups.setdefault(attempt.group, []).append(attempt)
    merged: List[TestCase] = []
    for members in groups.values():
        finals = [member for member in members if member.final]
        pool = finals or members
        pool.sort(key=lambda member: (member.case.start_ms is None, member.case.start_ms or 0))
        final = pool[-1]
        others = [member.case.status for member in members if member is not final]
        case = final.case
        # JUnit try markers (D1 row 2): the rerunFailure, flakyFailure,
        # rerunError and flakyError children of one element are extra
        # tries of it, on top of the elements of the group.
        extra = sum(max(member.case.tries - 1, 0) for member in members)
        merged.append(
            _case(
                name=case.name,
                full_name=case.full_name,
                suite=case.suite,
                status=case.status,
                message=case.message,
                trace=case.trace,
                duration_ms=case.duration_ms,
                start_ms=case.start_ms,
                labels=case.labels,
                history_id=case.history_id,
                tries=len(members) + extra,
                unstable=_unstable(case.status, others)
                or (case.status == "passed" and extra > 0),
                attachments=case.attachments,
                history_statuses=case.history_statuses,
            )
        )
    merged.sort(key=lambda item: (item.full_name, item.name, item.start_ms or 0))
    return merged


# --------------------------------------------------------------------------
# Reading files, folders and zips.
# --------------------------------------------------------------------------


def _is_inside(target: Path, root: Path) -> bool:
    try:
        target.relative_to(root)
        return True
    except ValueError:
        return False


def _walk_files(root: Path) -> Iterator[Path]:
    """Every file under *root*; no link is followed out of it, cycles end."""
    resolved = root.resolve()
    seen = {resolved}
    stack: List[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            path = Path(entry.path)
            try:
                if entry.is_symlink():
                    if not _is_inside(path.resolve(), resolved):
                        continue
                    if path.is_dir():
                        real = path.resolve()
                        if real not in seen:
                            seen.add(real)
                            stack.append(path)
                    elif path.is_file():
                        yield path
                elif entry.is_dir():
                    stack.append(path)
                elif entry.is_file():
                    yield path
            except OSError:
                continue


def _kind_of_json(relative_parts: List[str], name: str) -> Optional[str]:
    if name.endswith("-result.json"):
        return _KIND_RAW
    joined = "/" + "/".join([*relative_parts, name])
    if "/data/test-results/" in joined:
        return _KIND_ALLURE3
    if "/data/test-cases/" in joined:
        return _KIND_ALLURE2
    return None


def _kind_of_content(data: Any) -> Optional[str]:
    """The kind of one JSON result by its shape (D1: a finished Allure 2
    or 3 file that is given alone is read as what it is)."""
    if not isinstance(data, Mapping) or "name" not in data or "status" not in data:
        return None
    if "testCase" in data or "testCaseHash" in data or "isRetry" in data or "retryHash" in data:
        return _KIND_ALLURE3
    if "testStage" in data or "statusMessage" in data or "statusTrace" in data or "uid" in data:
        return _KIND_ALLURE2
    return _KIND_RAW


def _parse_json(data: Any, kind: str, path: str) -> List[_Attempt]:
    if kind == _KIND_RAW:
        return [_parse_raw(data, path)]
    if kind == _KIND_ALLURE3:
        return [_parse_allure3(data, path)]
    return [_parse_allure2(data, path)]


def _read_json_file(path: Path, kind: str) -> List[_Attempt]:
    try:
        data = json.loads(_text(path.read_bytes()))
    except (OSError, ValueError, RecursionError) as exc:
        raise _Unreadable(str(path)) from exc
    return _parse_json(data, kind, str(path))


def _read_xml_file(path: Path) -> Optional[List[_Attempt]]:
    """``None``: not a JUnit document; ``_Unreadable``: one that is broken."""
    try:
        text = _text(path.read_bytes())
    except OSError as exc:
        raise _Unreadable(str(path)) from exc
    lowered = text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise _Unreadable(str(path))
    try:
        root = ElementTree.fromstring(text)  # noqa: S314 -- <!DOCTYPE and <!ENTITY refused above; defusedxml would be a new package
    except (ElementTree.ParseError, ValueError, RecursionError) as exc:
        raise _Unreadable(str(path)) from exc
    attempts = _parse_junit(root, str(path))
    return attempts or None


def _display(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _read_folder(root: Path) -> Report:
    unreadable: List[str] = []
    total = 0
    by_kind: dict = {}
    for path in _walk_files(root):
        name = path.name
        relative = _display(root, path)
        parts = Path(relative).parts
        lower = name.lower()
        if lower.endswith(".xml"):
            kind: Optional[str] = _KIND_JUNIT
        elif lower.endswith(".json"):
            kind = _kind_of_json(list(parts[:-1]), name)
        else:
            kind = None
        if kind is None:
            continue
        total += 1
        # A file in a folder has the same per-file limit as in a zip (D1).
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        if size > MAX_FILE_BYTES:
            unreadable.append(relative)
            continue
        if kind == _KIND_JUNIT:
            try:
                attempts = _read_xml_file(path)
            except _Unreadable:
                unreadable.append(relative)
                continue
            if attempts:
                by_kind.setdefault(_KIND_JUNIT, []).extend(attempts)
        else:
            try:
                attempts = _read_json_file(path, kind)
            except _Unreadable:
                unreadable.append(relative)
                continue
            by_kind.setdefault(kind, []).extend(attempts)
    return _report(by_kind, unreadable, total)


def _report(by_kind: dict, unreadable: List[str], total: int) -> Report:
    kinds = sorted(by_kind)
    if not kinds:
        return Report(kind=_KIND_EMPTY, cases=(), unreadable=tuple(unreadable), total_files=total)
    kind = kinds[0] if len(kinds) == 1 else _KIND_MIXED
    cases: List[TestCase] = []
    for name in kinds:
        cases.extend(_merge(by_kind[name]))
    return Report(kind=kind, cases=tuple(cases), unreadable=tuple(sorted(unreadable)), total_files=total)


def _refused_zip_name(name: str) -> bool:
    if name.startswith("/") or _DRIVE.match(name):
        return True
    return any(part == ".." for part in name.split("/"))


def _read_zip(path: Path) -> Report:
    unreadable: List[str] = []
    by_kind: dict = {}
    total = 0
    budget = 0
    counted = 0
    with zipfile.ZipFile(path) as archive:
        for info in sorted(archive.infolist(), key=lambda item: item.filename):
            name = info.filename.replace("\\", "/")
            if _refused_zip_name(name):
                unreadable.append(name)
                continue
            parts = name.split("/")
            lower = name.lower()
            if lower.endswith(".xml"):
                kind: Optional[str] = _KIND_JUNIT
            elif lower.endswith(".json"):
                kind = _kind_of_json(parts[:-1], parts[-1])
            else:
                kind = None
            if kind is None:
                continue
            counted += 1
            if counted > MAX_FILES:
                unreadable.append(name)
                continue
            # A file is read only when the total budget can still hold it;
            # what counts afterwards is what was really read.
            if budget + min(info.file_size, MAX_FILE_BYTES) > MAX_TOTAL_BYTES:
                unreadable.append(name)
                continue
            try:
                with archive.open(info) as handle:
                    raw = handle.read(MAX_FILE_BYTES + 1)
            except (OSError, zipfile.BadZipFile, RuntimeError):
                unreadable.append(name)
                continue
            budget += len(raw)
            if len(raw) > MAX_FILE_BYTES:
                unreadable.append(name)
                continue
            text = _text(raw)
            try:
                if kind == _KIND_JUNIT:
                    lowered = text.lower()
                    if "<!doctype" in lowered or "<!entity" in lowered:
                        raise _Unreadable(name)
                    parsed = ElementTree.fromstring(text)  # noqa: S314 -- DOCTYPE/ENTITY refused above
                    attempts = _parse_junit(parsed, name)
                    if not attempts:
                        continue
                elif kind == _KIND_RAW:
                    attempts = [_parse_raw(json.loads(text), name)]
                elif kind == _KIND_ALLURE3:
                    attempts = [_parse_allure3(json.loads(text), name)]
                else:
                    attempts = [_parse_allure2(json.loads(text), name)]
            except (ValueError, _Unreadable, ElementTree.ParseError, RecursionError):
                unreadable.append(name)
                continue
            total += 1
            by_kind.setdefault(kind, []).extend(attempts)
    # Files that were refused still count as seen report files.
    return _report(by_kind, unreadable, total + len(unreadable))


def read_report(path: str | Path) -> Report:
    """Read the test report at *path*: a folder, a single file or a zip."""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(str(target))
    if target.is_file() and zipfile.is_zipfile(target):
        return _read_zip(target)
    if target.is_file():
        name = target.name.lower()
        if name.endswith(".xml"):
            try:
                attempts = _read_xml_file(target)
            except _Unreadable:
                return Report(kind=_KIND_EMPTY, cases=(), unreadable=(str(target),), total_files=1)
            if attempts is None:
                return Report(kind=_KIND_EMPTY, cases=(), unreadable=(str(target),), total_files=1)
            report = _report({_KIND_JUNIT: attempts}, [], 1)
            return report
        if name.endswith(".json"):
            # A finished Allure 2 or 3 file given alone is read as what it
            # is (D1), so the kind comes from the shape of the data.
            try:
                data = json.loads(_text(target.read_bytes()))
                kind = _kind_of_content(data)
                if kind is None:
                    raise _Unreadable(str(target))
                attempts = _parse_json(data, kind, str(target))
            except (OSError, ValueError, RecursionError, _Unreadable):
                return Report(kind=_KIND_EMPTY, cases=(), unreadable=(str(target),), total_files=1)
            return _report({kind: attempts}, [], 1)
        return Report(kind=_KIND_EMPTY, cases=(), unreadable=(str(target),), total_files=1)
    if target.is_dir():
        return _read_folder(target)
    raise FileNotFoundError(str(target))


__all__ = ["Attachment", "Report", "TestCase", "read_report"]

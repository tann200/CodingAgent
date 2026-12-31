"""Changed lines a coverage report says were never reached (N6, Q5).

A coverage report that is there and newer than the change answers one
question: which lines were counted and never reached?  Compared with the
lines this run changed, the `uncovered` step names at most five places,
those with a condition first (``untried_conditions`` knows them).  Not
found is "no answer", never "not covered".  No coverage run is ever
started and no percentage is ever named.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from src.core.orchestration.graph.untried_conditions import (
    Condition,
    _ORDER,
    added_lines,
    find_conditions,
    is_source,
)

#: Path in the report -> line -> was it ever reached.
Lines = Dict[str, Dict[int, bool]]

#: The reports looked for, by name, in the folders where tools put them.
_FOLDERS = ("", "coverage", ".coverage", "cover", "htmlcov", "target/site/jacoco")
_FORMATS: Tuple[Tuple[str, Callable[[str], Optional[Lines]]], ...] = ()  # set below

_MAX_BYTES = 20 * 1024 * 1024  # files over 20 MB are left
#: At most five places are named, conditions first.
_MOST = 5


# --- reading one report; None: unreadable or refused ---


def _note(found: Lines, path: str, number: int, reached: bool) -> None:
    """A report can count a line many times (one block for each package or test): one hit is enough."""
    lines = found.setdefault(path, {})
    lines[number] = lines.get(number, False) or reached


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xml_root(text: str) -> Optional[ET.Element]:
    """JaCoCo and Cobertura start with a plain ``<!DOCTYPE ...>`` line: cut
    that one line out, then read.  A DOCTYPE with ``<!ENTITY`` or a ``[`` is
    refused, as ``_read_xml_file`` in report_files does with every DOCTYPE —
    that function itself is not called, because it refuses every DOCTYPE."""
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    index = 0
    while index < len(lines) and lines[index].lstrip().startswith("<?xml"):
        index += 1
    if index < len(lines) and lines[index].lstrip().lower().startswith("<!doctype"):
        collected: List[str] = []
        while index < len(lines):
            line = lines[index]
            index += 1
            collected.append(line)
            if ">" in line:
                break
        doctype = " ".join(collected).lower()
        if "<!entity" in doctype or "[" in doctype:
            return None
    body = "\n".join(lines[index:])
    if not body.strip():
        return None
    try:
        return ET.fromstring(body)  # noqa: S314 -- the DOCTYPE was cut above; defusedxml would be a new package
    except (ET.ParseError, ValueError, RecursionError):
        return None


def _lcov(text: str) -> Optional[Lines]:
    """``SF:<path>`` records with ``DA:<line>,<count>``; count 0: never reached."""
    found: Lines = {}
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("SF:"):
            current = line[3:].strip()
        elif line.startswith("DA:") and current:
            parts = line[3:].split(",")
            try:
                number, count = int(parts[0]), int(parts[1])
            except (ValueError, IndexError):
                continue
            _note(found, current, number, count > 0)
        elif line == "end_of_record":
            current = ""
    return found


def _cobertura(text: str) -> Optional[Lines]:
    root = _xml_root(text)
    if root is None:
        return None
    found: Lines = {}
    for element in root.iter():
        if _local(element.tag) != "class":
            continue
        filename = (element.get("filename") or "").strip()
        if not filename:
            continue
        for line in element.iter():
            if _local(line.tag) != "line":
                continue
            try:
                number = int(line.get("number") or "")
                hits = int(line.get("hits") or "0")
            except ValueError:
                continue
            _note(found, filename, number, hits > 0)
    return found


def _jacoco(text: str) -> Optional[Lines]:
    """A package name instead of a path: ``com/example`` + ``App.java``."""
    root = _xml_root(text)
    if root is None:
        return None
    found: Lines = {}
    for package in root.iter():
        if _local(package.tag) != "package":
            continue
        package_name = (package.get("name") or "").strip().strip("/")
        for source in package:
            if _local(source.tag) != "sourcefile":
                continue
            name = (source.get("name") or "").strip()
            if not name:
                continue
            path = f"{package_name}/{name}" if package_name else name
            for line in source:
                if _local(line.tag) != "line":
                    continue
                try:
                    number = int(line.get("nr") or "")
                    covered = int(line.get("ci") or "0")
                except ValueError:
                    continue
                _note(found, path, number, covered > 0)
    return found


_GO_BLOCK = re.compile(r"^(?P<path>.+):(?P<start>\d+)\.\d+,(?P<end>\d+)\.\d+\s+\d+\s+(?P<count>\d+)\s*$")


def _go(text: str) -> Optional[Lines]:
    """Blocks of a cover profile. ``if x {`` ends one block and begins the next: a line that any block reached was reached."""
    found: Lines = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("mode:"):
            continue
        match = _GO_BLOCK.match(line)
        if match is None:
            continue
        start, end, reached = int(match.group("start")), int(match.group("end")), int(match.group("count")) > 0
        for number in range(start, min(end, start + 100_000) + 1):
            _note(found, match.group("path"), number, reached)
    return found


def _coverage_json(text: str) -> Optional[Lines]:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return None
    found: Lines = {}
    for path, info in files.items():
        if not isinstance(info, dict):
            continue
        missing = info.get("missing_lines")
        if not isinstance(missing, list):
            continue
        executed = info.get("executed_lines")
        for numbers, reached in ((missing, False), (executed if isinstance(executed, list) else [], True)):
            for number in numbers:
                if isinstance(number, int) and not isinstance(number, bool):
                    _note(found, str(path), number, reached)
    return found


_FORMATS = (
    ("lcov.info", _lcov),
    ("coverage.xml", _cobertura),
    ("jacoco.xml", _jacoco),
    ("coverage.out", _go),
    ("coverage.json", _coverage_json),
)


# --- what is there, and is it newer than the change ---


def _newest_change(root: Path, changed: Sequence[Tuple[str, Optional[str]]]) -> float:
    newest = 0.0
    for name, _before in changed:
        try:
            newest = max(newest, (root / name).stat().st_mtime)
        except OSError:
            continue
    return newest


def _collect(root: Path, changed: Sequence[Tuple[str, Optional[str]]]) -> Lines:
    """Report path -> its lines, from every report that is there,
    readable, within the size limit, and newer than the changed files.  A
    report older than the change says nothing, so it is not read at all."""
    newest = _newest_change(root, changed)
    merged: Lines = {}
    for name, parser in _FORMATS:
        for folder in _FOLDERS:
            path = root / folder / name if folder else root / name
            try:
                if not path.is_file() or path.stat().st_mtime <= newest:
                    continue
                if path.stat().st_size > _MAX_BYTES:
                    continue  # files over 20 MB are left
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            parsed = parser(text)
            if not parsed:
                continue
            for entry, lines in parsed.items():
                for number, reached in lines.items():
                    _note(merged, entry, number, reached)
    return merged


# --- the comparison with the lines this run changed ---


def _is_meant(root: Path, entry: str, name: str) -> bool:
    """A report can say ``app.py`` for ``web/app.py``: that is an answer only when there is one such file."""
    entry = entry.replace("\\", "/")
    if entry == name or entry.endswith("/" + name):
        return True
    if not name.endswith("/" + entry):
        return False
    from src.core.indexing.project_files import project_files

    return sum(1 for other in project_files(root) if other == entry or other.endswith("/" + entry)) == 1


@dataclass(frozen=True)
class _Place:
    """A changed line a report says was never reached."""

    path: str
    line: int
    condition: Optional[Condition]


def _place_first(place: _Place) -> Tuple[int, int, str, int]:
    if place.condition is not None:
        return (0, _ORDER.get(place.condition.kind, 9), place.path, place.line)
    return (1, 0, place.path, place.line)


def uncovered_request(root: Path, changed: Sequence[Tuple[str, Optional[str]]]) -> Optional[str]:
    """The `uncovered` step: which changed lines were counted and never reached.

    ``None`` when there is nothing to say — no report, an old report, a file
    the report does not name, or no changed line among them that was never
    reached.  Never raises: a step must not stop a finished run.
    """
    try:
        root = Path(root)
        merged = _collect(root, changed)
        if not merged:
            return None
        places: List[_Place] = []
        for name, before in changed:
            if not is_source(name):
                continue
            path = root / name
            if not path.is_file():
                continue
            after = path.read_text(encoding="utf-8", errors="replace")
            added = added_lines(before or "", after)
            if not added:
                continue
            seen: Lines = {}
            for entry, lines in merged.items():
                if _is_meant(root, entry, name):
                    for number, reached in lines.items():
                        _note(seen, name, number, reached)
            # Not found is "no answer", never "not covered".
            hits = added & {number for number, reached in seen.get(name, {}).items() if not reached}
            if not hits:
                continue
            conditions = {c.line: c for c in find_conditions(name, before or "", after)}
            for line in sorted(hits):
                places.append(_Place(name, line, conditions.get(line)))
        if not places:
            return None
        places.sort(key=_place_first)
        bullets = [
            place.condition.describe() if place.condition is not None else f"- {place.path}:{place.line}"
            for place in places[:_MOST]
        ]
        return (
            "Changed lines that a coverage report newer than your change says were never reached:\n"
            + "\n".join(bullets)
            + "\nWrite a test that reaches each one, or say why it needs no test."
        )
    except Exception:
        return None


__all__ = ["uncovered_request"]

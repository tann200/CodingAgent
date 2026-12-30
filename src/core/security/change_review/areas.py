"""S1: what does the change touch?

The areas of the change, read from its own added lines without a model: a new
route, a request to an address that comes from outside, a server setting, a
new package or build step, a password or key, text that becomes a command,
sign-in code, foreign data that becomes an object, a log line about sign-in
or payment, a new error handler.  Each area carries the file, the line, the
reason and the OWASP Top 10:2025 category of its row.

An area is not a finding: it says where the change touches, so that S2 can
ask the reviewer about it.  A06 Insecure Design cannot be seen in lines and
is no row here — it becomes a question for the owner in S4, never a
"passed".  Tests, documents, examples, generated files and scratch files
have no areas; a change of style or text has none either, because no row
matches it.  Comments and docstrings are prose: a line that only mentions
a password in prose is not a password.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Sequence, Set

from src.core.orchestration.graph.test_weakening import language_of
from src.core.orchestration.graph.untried_conditions import (
    _MADE,
    _SOURCE_SUFFIXES,
    added_lines,
    files_of_the_run,
    is_scratch,
    is_test,
)
from src.core.security.change_review.patterns import CATEGORY, ROWS, is_build_file, reasons_for, strip_comment

#: Documents and examples carry no areas.
_DOC_SUFFIXES = frozenset({".md", ".rst", ".txt", ".adoc", ".markdown"})
#: Server settings live in them: a port, a debug flag, a CORS origin.
_CONFIG_SUFFIXES = frozenset({".yaml", ".yml", ".toml", ".ini", ".cfg", ".env", ".conf"})
_DOCS_DIR = re.compile(r"(?i)(^|/)(docs?|examples?|samples?|guides?)/")
#: A hidden directory is not the change: ``.github``, ``.vscode``, ``.idea``.
_DOT = re.compile(r"(^|/)\.")
#: A Dockerfile carries no suffix but its ports and settings are row 3.
_DOCKERFILE = re.compile(r"(?i)(^|/)Dockerfile(\.\w+)?$")


def _docstring_lines(lines: Sequence[str]) -> Set[int]:
    """The 1-based numbers of the lines inside triple-quoted strings: prose,
    not code.  A crude toggle — a line holding ``\"\"\"`` or ``'''`` is prose,
    and the inside state flips with the parity of the quotes it holds.  A
    line that only mentions a secret in prose is not a secret."""
    prose: Set[int] = set()
    inside = False
    for number, line in enumerate(lines, 1):
        if inside or '"""' in line or "'''" in line:
            prose.add(number)
        if (line.count('"""') + line.count("'''")) % 2:
            inside = not inside
    return prose


def _is_prose_string_line(text: str) -> bool:
    """Whether the line is a string on its own — a message or a docstring
    fragment — and not code.  A dict entry ``"auth": view`` is code, a string
    joined to a variable is code; a line that holds nothing but a string is
    prose, and prose carries no area."""
    stripped = text.strip()
    if not stripped:
        return False
    prefix = re.match(r"[bBrRfFuU]{0,2}", stripped)
    body = stripped[prefix.end():] if prefix is not None else stripped
    if not body or body[0] not in "\"'":
        return False
    quote = body[0]
    end = body.find(quote, 1)
    if end < 0:
        return True  # an unterminated fragment: prose
    return not body[end + 1:].strip()


@dataclass(frozen=True)
class Change:
    """One file of a run: its path, its text before the run (``None``: it is
    new), and its text now."""

    path: str
    before: Optional[str]
    after: str


@dataclass(frozen=True)
class Area:
    """One place the change touches: the file, the line, the reason and the
    OWASP Top 10:2025 category of the row that saw it."""

    path: str
    line: int
    reason: str
    category: str

    def describe(self) -> str:
        return f"- {self.path}:{self.line} {self.reason} ({self.category})"


def _is_area_file(name: str, suffix: str) -> bool:
    """Whether *name* is code the areas are read from: not a test, a
    document, an example, a generated file, a hidden directory or a scratch
    file.  Configuration files are read too — a port or a debug flag is row
    3 — and so is a Dockerfile, which carries no suffix."""
    if is_test(name) or is_scratch(name):
        return False
    if suffix in _DOC_SUFFIXES or _DOCS_DIR.search(name) or _MADE.search(name) or _DOT.search(name):
        return False
    return suffix in _SOURCE_SUFFIXES or suffix in _CONFIG_SUFFIXES or bool(_DOCKERFILE.search(name))


def _build_areas(change: Change) -> List[Area]:
    """Row 4: a new package or build step.  A wholly new file is one area at
    its first real line; a changed file is an area at each added line that is
    not a comment or a blank."""
    name = change.path.replace("\\", "/")
    category = CATEGORY["build"]
    file_name = name.rsplit("/", 1)[-1]
    if change.before is None:
        for number, line in enumerate(change.after.splitlines(), 1):
            stripped = line.strip()
            if stripped and stripped[0] not in "#/" and not stripped.startswith("<!--"):
                return [Area(name, number, f"a new package or build file: `{file_name}`", category)]
        return []
    added = added_lines(change.before, change.after)
    lines = change.after.splitlines()
    found: List[Area] = []
    for number in sorted(added):
        if number > len(lines):
            continue
        for reason in reasons_for("build", lines[number - 1], "", name):
            found.append(Area(name, number, reason, category))
    return found


def _areas_of_change(change: Change) -> List[Area]:
    name = change.path.replace("\\", "/")
    suffix = Path(name).suffix.lower()
    if is_build_file(name):
        return _build_areas(change)
    if not _is_area_file(name, suffix):
        return []
    if _DOCKERFILE.search(name):
        suffix = ".dockerfile"  # a Dockerfile carries no suffix; its comments start with ``#``
    added = added_lines(change.before or "", change.after)
    if not added:
        return []
    lines = change.after.splitlines()
    prose = _docstring_lines(lines)
    language = language_of(name) or ""
    found: List[Area] = []
    for number in sorted(added):
        if number > len(lines) or number in prose:
            continue
        text = strip_comment(lines[number - 1], suffix)
        if not text.strip() or _is_prose_string_line(text):
            continue
        for row, category in ROWS:
            for reason in reasons_for(row, text, language, name):
                found.append(Area(name, number, reason, category))
    return found


def areas_of(changes: Sequence[Change]) -> List[Area]:
    """The areas the change touches, without a model: only from added lines
    and changed files.  Not a finding, only an area."""
    areas: List[Area] = []
    for change in changes:
        areas += _areas_of_change(change)
    areas.sort(key=lambda area: (area.path, area.line, area.category, area.reason))
    return areas


def areas_of_the_run(orchestrator: Any) -> List[Area]:
    """The areas of the run's own change, read from its journal: the files
    the step snapshotted, compared with their state before the run."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    changes: List[Change] = []
    for name, before in files_of_the_run(orchestrator):
        path = root / name
        if not path.is_file():
            continue
        try:
            after = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        changes.append(Change(name, before, after))
    return areas_of(changes)


__all__ = ["Area", "Change", "areas_of", "areas_of_the_run"]

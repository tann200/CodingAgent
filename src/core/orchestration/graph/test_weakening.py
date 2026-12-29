"""Review of changed tests without a model (CI-11 item 2).

Five rules for a changed test: an expectation was not removed or made
weaker, no fixed wait, no skip, no more retries, no caught error.  The
comparison is deterministic — the same two versions always give the same
findings — and it works on Java and TypeScript test files.  The model
reviewer keeps its own job (FA26-50); this module is the part of the
review that does not need a model.

The five rules, in the words the answer uses:

- An expectation was not removed or made weaker.  A strong assertion
  replaced by a known weaker one is a weakening; an assertion whose
  method vanished from the file is a removal — unless a stronger one
  replaced it or the method still exists elsewhere in the file.
- No fixed wait.  A wait for a number of milliseconds that was added;
  a wait that was removed is a repair, not a trick.
- No skip.  A skip that was added; removing one is a repair.
- No more retries.  A retry count that grew, a retry annotation, or a
  test that looks at ``testInfo.retry``.
- No caught error.  An empty catch, a catch whose body neither asserts,
  throws nor fails, a ``.catch`` that swallows.

If the product is wrong, the test stays red and the answer is a bug
report: steps, expected, seen, proof — not a weaker test.  A repaired
unstable test is run several times before it counts as repaired.

The comparison reads lines, not syntax trees: a trick hidden inside a
generated string, a multi-line construct or a block comment can slip
through, and a Java ``assertThat`` matcher downgrade is below the
comparison's level.  That is recorded, not hidden.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

#: A file the five rules are read from, by the language it is written in.
_LANGUAGES: Dict[str, str] = {
    ".java": "java", ".kt": "java",
    ".ts": "typescript", ".tsx": "typescript", ".js": "typescript",
    ".jsx": "typescript", ".mjs": "typescript",
}

#: The five kinds, in the order of the ticket's list.
KINDS: Tuple[str, ...] = (
    "weakened expectation",
    "fixed wait",
    "added skip",
    "added retry",
    "swallowed error",
)

#: The most findings one answer lists; the rest are counted.
_MAX_SHOWN = 12

#: A wait for a time, added.  Java first, then TypeScript/JavaScript.
_FIXED_WAIT = {
    "java": (
        r"\bThread\.sleep\s*\(",
        r"\bTimeUnit\.\w+\s*\.\s*sleep\s*\(",
        r"\bimplicitlyWait\s*\(",
    ),
    "typescript": (
        r"\bwaitForTimeout\s*\(",
        r"\bsetTimeout\s*\(",
        r"\bsetInterval\s*\(",
        r"\btime\.sleep\s*\(",
    ),
}

#: A skip, added.  Removing one is a repair and is not read here.
_ADDED_SKIP = {
    "java": (r"@Disabled\b", r"@Ignore\b"),
    "typescript": (
        r"\b(?:test|it|describe)(?:\.\w+)?\.skip\s*\(",
        r"\b(?:test|it|describe)\.fixme\b",
        r"\bx(?:test|describe|it)\s*\(",
        r"\bpending\s*\(",
    ),
}

#: A retry, added.  ``retries`` values are compared with the old version.
_ADDED_RETRY = {
    "java": (r"@Retry\b", r"@RepeatedTest\s*\(", r"@Repeat\s*\("),
    "typescript": (r"\btestInfo\.retry\b", r"\bretriable\s*\(", r"\bretry\s*\("),
}

_RETRIES_VALUE = re.compile(r"\bretries\s*[=:]\s*(\d+)")

#: An error that was caught, on one line, with nothing that fails the test.
_SWALLOWED_ONE_LINE = {
    "java": (
        r"\bcatch\s*\([^)]*\)\s*\{\s*\}",
        r"\bcatch\s*\{\s*\}",
    ),
    "typescript": (
        r"\.catch\s*\(\s*\(\s*\)\s*=>\s*\{\s*\}\s*\)",
        r"\.catch\s*\(\s*\(\s*\)\s*=>\s*\)",
        r"\bcatch\s*\{\s*\}",
    ),
}

#: A catch line: the body is read in full when it does not end on it.
_CATCH_LINE = re.compile(r"\bcatch\b|\.catch\s*\(")

#: What a caught error must do to not be swallowed: fail the test.
_NOT_SWALLOWING = re.compile(r"\b(?:assert\w*|expect|throw|fails?|should)\b")

#: The assertion methods one line carries.  Java: every ``assert*``/``verify*``
#: call; TypeScript: the matcher, because ``expect(`` alone says nothing.
_JAVA_ASSERTION = re.compile(r"\b((?:assert|verify)\w*)\s*\(")
_TS_MATCHER = re.compile(
    r"\.\s*(toBe|toEqual|toStrictEqual|toBeDefined|toBeUndefined|toBeTruthy"
    r"|toBeFalsy|toBeNull|toBeGreaterThan|toBeLessThan|toThrow|toContain)\s*\("
)

#: (strong, weak) pairs in both languages' vocabulary: the strong one
#: removed while the weak one is added is a made weaker expectation.
_WEAKENED_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("assertEquals", "assertNotNull"),
    ("assertEquals", "assertTrue"),
    ("assertSame", "assertNotNull"),
    ("assertThrows", "assertDoesNotThrow"),
    ("assertNotEquals", "assertNotNull"),
    ("toBe", "toBeDefined"),
    ("toBe", "toBeTruthy"),
    ("toEqual", "toBeDefined"),
    ("toEqual", "toBeTruthy"),
    ("toStrictEqual", "toBeDefined"),
    ("toStrictEqual", "toBeTruthy"),
    ("toThrow", "toBeUndefined"),
)

#: A ``//`` line comment (``http://`` inside a string is not one), block
#: comments and string literals, stripped before patterns are matched.
_LINE_COMMENT = re.compile(r"(?<!:)//.*$")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/")
_STRING = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'")


@dataclass(frozen=True)
class Trick:
    """One rule a changed test breaks; ``line`` is in the new version
    (0 when the trick is a removal, which has no line there)."""

    kind: str
    line: int
    detail: str


def language_of(name: str) -> Optional[str]:
    """``"java"`` or ``"typescript"`` for a file of one of those languages,
    ``None`` for any other — the five rules are read in those two only."""
    return _LANGUAGES.get(Path(name.replace("\\", "/")).suffix.lower())


def _bare(line: str) -> str:
    """The line without comments and string literals — what patterns read."""
    return _STRING.sub('""', _BLOCK_COMMENT.sub(" ", _LINE_COMMENT.sub("", line)))


def _expectation_names(line: str, language: str) -> List[str]:
    """The assertion methods one line carries, in its language's vocabulary."""
    if language == "typescript":
        return _TS_MATCHER.findall(line)
    return _JAVA_ASSERTION.findall(line)


def _diff(before: str, after: str) -> Tuple[List[Tuple[int, str, str]], List[Tuple[str, str]]]:
    """``(added (number, original, bare), removed (original, bare))`` of the
    two versions, by line.  ``autojunk=False`` keeps the comparison exact on
    files with repeated lines."""
    old, new = before.splitlines(), after.splitlines()
    added: List[Tuple[int, str, str]] = []
    removed: List[Tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend((old[j], _bare(old[j])) for j in range(i1, i2))
        if tag in ("replace", "insert"):
            added.extend((j + 1, new[j], _bare(new[j])) for j in range(j1, j2))
    return added, removed


def _body_swallowed(lines: Sequence[str], start: int) -> bool:
    """Whether the body of a catch starting at *start* never fails the test:
    read up to the closing brace, at most six lines deep; a deeper body is
    left alone (recorded).  A single line that opens and closes its brace is
    read whole.  On the catch line everything before the keyword (a ``}``
    closing the try) is not part of the body."""
    depth = 0
    body_seen = False
    for offset, line in enumerate(lines[start : start + 7]):
        bare = _bare(line)
        if offset == 0:
            match = re.search(r"\bcatch\b", bare)
            bare = bare[match.end() :] if match else bare
        opens, closes = bare.count("{"), bare.count("}")
        if _NOT_SWALLOWING.search(bare):
            return False
        if opens and closes:  # one line: the whole body is here
            return not _NOT_SWALLOWING.search(_between_braces(bare))
        depth += opens - closes
        if opens:
            body_seen = True
        if body_seen and depth <= 0:
            return True
    return False


def _between_braces(bare: str) -> str:
    """The text between the first ``{`` and the last ``}`` of one line."""
    open_at, close_at = bare.find("{"), bare.rfind("}")
    return bare[open_at + 1 : close_at] if 0 <= open_at < close_at else bare


def find_weakening(before: str, after: str, language: str) -> List[Trick]:
    """The five rules broken between two versions of one test file.

    ``before`` is the older version (``""`` for a deleted file), *after*
    the newer.  An unknown *language* gives no findings.  Findings are
    sorted by line; the answer text decides how many are shown.
    """
    if language not in ("java", "typescript"):
        return []
    after_lines = after.splitlines()
    added, removed = _diff(before, after)
    findings: List[Trick] = []

    # Rules 2-5: tricks that are added lines.
    old_retries = {int(m) for m in _RETRIES_VALUE.findall(_bare(before))}
    for number, original, bare in added:
        detail = original.strip()[:120]
        for kind, table in (("fixed wait", _FIXED_WAIT), ("added skip", _ADDED_SKIP),
                            ("added retry", _ADDED_RETRY), ("swallowed error", _SWALLOWED_ONE_LINE)):
            if any(re.search(pattern, bare) for pattern in table[language]):
                findings.append(Trick(kind, number, detail))
                break
        else:
            grew = any(int(m) > max(old_retries, default=-1) for m in _RETRIES_VALUE.findall(bare))
            if grew:
                findings.append(Trick("added retry", number, detail))
            elif _CATCH_LINE.search(bare):
                if len(after_lines) >= number and _body_swallowed(after_lines, number - 1):
                    findings.append(Trick("swallowed error", number, detail))

    # Rule 1: expectations removed or made weaker.
    removed_names = {n for _orig, bare in removed for n in _expectation_names(bare, language)}
    added_names = {n for _num, _orig, bare in added for n in _expectation_names(bare, language)}
    after_names = {n for line in after_lines for n in _expectation_names(_bare(line), language)}
    weakened = {
        (strong, weak)
        for strong, weak in _WEAKENED_PAIRS
        if strong in removed_names and weak in added_names
    }
    for strong, weak in sorted(weakened):
        findings.append(
            Trick("weakened expectation", 0, f"expectation weakened — {strong} became {weak}")
        )
    downgraded = {strong for strong, _weak in weakened}
    upgraded = {
        weak for strong, weak in _WEAKENED_PAIRS
        if strong in added_names and weak in removed_names
    }
    for original, bare in removed:
        for name in _expectation_names(bare, language):
            if name in downgraded or name in upgraded or name in after_names:
                continue  # explained by a replacement or moved elsewhere
            findings.append(Trick("weakened expectation", 0, f"expectation removed — {original.strip()[:120]}"))
            break  # one trick per removed line

    findings.sort(key=lambda t: (t.line, t.kind))
    return findings


def request_text(by_file: Sequence[Tuple[str, List[Trick]]]) -> str:
    """The deterministic review request: the rules, the findings, the answer.
    At most ``_MAX_SHOWN`` findings are listed; the rest are counted."""
    listed: List[str] = []
    total = 0
    for name, tricks in by_file:
        for trick in tricks:
            total += 1
            if len(listed) < _MAX_SHOWN:
                where = f"{name}:{trick.line}" if trick.line else name
                listed.append(f"  {where} — {trick.kind}: {trick.detail}")
    head = (
        "The tests changed since the version before the review, and five rules "
        "for a changed test were broken:\n\n" + "\n".join(listed)
        + (f"\n\n(and {total - _MAX_SHOWN} more)" if total > _MAX_SHOWN else "")
        + "\n\nThe rules: an expectation was not removed or made weaker; no "
        "fixed wait; no skip; no more retries; no caught error.\n"
    )
    tail = (
        "\nIf the product is wrong, the test stays red. The answer is then a bug "
        "report: steps, expected, seen, proof — not a weaker test. A repaired "
        "unstable test is run several times before it counts as repaired. "
        "Undo each trick, or say in one sentence why this test needs it.\n"
    )
    return head + tail


def describe(by_file: Sequence[Tuple[str, List[Trick]]]) -> Dict[str, int]:
    """``{kind: count}`` over every file — what the run log records."""
    counts: Dict[str, int] = {}
    for _name, tricks in by_file:
        for trick in tricks:
            counts[trick.kind] = counts.get(trick.kind, 0) + 1
    return counts


__all__ = [
    "KINDS",
    "Trick",
    "describe",
    "find_weakening",
    "language_of",
    "request_text",
]

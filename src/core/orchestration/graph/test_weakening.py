"""Review of changed tests without a model (CI-11 item 2).

Five rules for a changed test: an expectation was not removed or made
weaker, no fixed wait, no skip, no more retries, no caught error.  The
comparison is deterministic — the same two versions always give the same
findings — and it works on Java, Kotlin, TypeScript, JavaScript, Python,
C# and Go test files.  The model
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
through, and so can another expected value: whether 41 instead of 42 is right
is a question for the task and the reviewer.  That is recorded, not hidden.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from src.core.orchestration.graph.untried_conditions import is_scratch, is_test

#: A file the five rules are read from, by the language it is written in.
_LANGUAGES: Dict[str, str] = {
    ".java": "java", ".kt": "java",
    ".ts": "typescript", ".tsx": "typescript", ".js": "typescript",
    ".jsx": "typescript", ".mjs": "typescript",
    ".py": "python", ".cs": "csharp", ".go": "go",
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
    "java": (r"(?<![\w.])sleep\s*\(\s*[\d_]", r"\b(?:Thread|Selenide)\.sleep\s*\(", r"\bTimeUnit\.\w+\s*\.\s*sleep\s*\(", r"\bimplicitlyWait\s*\("),
    "typescript": (r"\bwaitForTimeout\s*\(", r"\bsetTimeout\s*\(", r"\bsetInterval\s*\(", r"\btime\.sleep\s*\(", r"\bcy\.wait\s*\(\s*\d"),
    "python": (r"\btime\.sleep\s*\(", r"\basyncio\.sleep\s*\(\s*(?!0\s*\))", r"\bwait_for_timeout\s*\("),
    "csharp": (r"\bThread\.Sleep\s*\(", r"\bTask\.Delay\s*\(", r"\bWaitForTimeoutAsync\s*\("),
    "go": (r"\btime\.Sleep\s*\(",),
}

#: A skip, added, or a mark that leaves all other tests out.  Removing one is a repair and is not read here.
_ADDED_SKIP = {
    "java": (r"@Disabled\b", r"@Ignore\b", r"\bassume(?:True|False|That)\s*\("),
    "typescript": (
        r"\b(?:test|it|describe)(?:\.\w+)?\.(?:skip|only)\s*\(",
        r"\b(?:test|it|describe)\.(?:fixme|fail|todo)\b",
        r"\bx(?:test|describe|it)\s*\(",
        r"\b(?:fdescribe|fit)\s*\(",
        r"\bpending\s*\(",
    ),
    "python": (r"\bmark\.(?:skip|skipif|xfail)\b", r"\bpytest\.(?:skip|xfail)\s*\(", r"\bskip(?:Test|If|Unless)?\s*\(", r"\bexpectedFailure\b"),
    "csharp": (r"\bSkip\s*=", r"\[Ignore\b", r"\bAssert\.(?:Ignore|Inconclusive|Pass)\s*\("),
    "go": (r"\bt\.Skip(?:f|Now)?\s*\(", r"^\s*//go:build\s+ignore"),
}

#: A retry, added.  ``retries`` values are compared with the old version.
_ADDED_RETRY = {
    "java": (r"@Retry\b", r"@RetryingTest\b", r"\bretryAnalyzer\b", r"@RepeatedTest\s*\(", r"@Repeat\s*\("),
    "typescript": (r"\btestInfo\.retry\b", r"\bretriable\s*\(", r"\bretry\s*\(", r"\bretryTimes\s*\("),
    "python": (r"\bmark\.flaky\b", r"@(?:flaky|retry)\b"),
    "csharp": (r"\[Retry\b", r"\[RetryFact\b"),
    "go": (),
}

_RETRIES_VALUE = re.compile(r"\b(?:retries|reruns)\s*[=:]\s*(\d+)")
#: Where a test begins, in any of the languages.
_TEST_START = re.compile(r"@(?:Parameterized)?Test\b|\[(?:Fact|Theory|Test|TestCase|TestMethod)\b|^\s*(?:async\s+)?def test|^func Test|\b(?:test|it)(?:\.\w+)?\s*\(\s*['\"`]", re.M)
#: The time that a check may wait: ``{ timeout: 5000 }``, ``Duration.ofSeconds(4)``.
_TIMEOUT_VALUE = re.compile(r"(?i)\btimeout\w*\s*[=:(]\s*(\d[\d_]*)|\bDuration\.of(?:Seconds|Millis)\s*\(\s*(\d[\d_]*)")

#: An error that was caught, on one line, with nothing that fails the test.
_SWALLOWED_ONE_LINE: Dict[str, Tuple[str, ...]] = {
    "java": (r"\bcatch\s*\([^)]*\)\s*\{\s*\}", r"\bcatch\s*\{\s*\}"),
    "typescript": (
        r"\.catch\s*\(\s*\(\s*\w*\s*\)\s*=>\s*(?:\{\s*\}|null|undefined|false|true)\s*\)",
        r"\.catch\s*\(\s*\(\s*\)\s*=>\s*\)",
        r"\bcatch\s*(?:\([^)]*\)\s*)?\{\s*\}",
    ),
    "python": (r"\bexcept\b[^:]*:\s*(?:pass|\.\.\.)\s*$", r"\bsuppress\s*\("),
    "csharp": (r"\bcatch\s*(?:\([^)]*\)\s*)?\{\s*\}",),
    "go": (),
}

#: A catch line: the body is read in full when it does not end on it.
_CATCH_LINE = re.compile(r"\bcatch\b|\.catch\s*\(")

#: What a caught error must do to not be swallowed: fail the test.
_NOT_SWALLOWING = re.compile(r"\b(?:assert\w*|expect|throw|fails?|should)\b")

#: What one line checks: the last name that a pattern finds is the kind of the check.
_CHECKS = {
    "java": re.compile(
        r"(?<![\w.])(?:Assert(?:ions)?\.)?((?:assert|verify)(?!That\b)\w*)\s*\("
        r"|\.\s*((?:is|has|contains|matches|starts|ends|does)\w*|should(?:Not)?(?:Have|Be)?(?:Size)?)\s*\((?=.*)"),
    "typescript": re.compile(r"\.\s*(to[A-Z]\w*|should)\s*\(|\b(?:assert|t)\.(\w+)\s*\(|(?<![\w.])(assert)\s*\("),
    "python": re.compile(r"^\s*(assert)\b|\bself\.(assert\w+|fail\w*)\s*\(|\bpytest\.(raises)\s*\(|\.\s*(assert_\w+|to_[a-z_]+)\s*\("),
    "csharp": re.compile(r"\bAssert\.(\w+)\s*(?:<[^>]*>)?\s*\(|\.\s*(Should|To[A-Z]\w*Async)\s*\("),
    "go": re.compile(r"\bt\.(Errorf?|Fatalf?|Fail(?:Now)?)\s*\(|\b(?:assert|require)\.(\w+)\s*\("),
}
#: A line is only a check when it says so: ``.isEmpty()`` alone is ordinary code.
_IS_CHECK = {
    "java": re.compile(r"\b(?:assert|verify)\w*\s*\(|\.\s*should\w*\s*\("),
    "typescript": re.compile(r"\bexpect\b|\bassert\b|\.should\s*\(|\bt\.(?:is|deepEqual|true|false|throws)\b"),
    "python": re.compile(r"\bassert|\bself\.fail|\bpytest\.raises\b|\bexpect\s*\("),
    "csharp": re.compile(r"\bAssert\b|\.Should\s*\(|\bExpect\s*\("),
    "go": re.compile(r"\bt\.(?:Error|Fatal|Fail)|\b(?:assert|require)\."),
}
#: Checks that a wrong value passes too: something is there, is not empty, does not fail.
_LOOSE = re.compile(
    r"(?i)not_?null|\bnotNil\b|\bNotNil\b|not_?empty|toBeDefined|toBeTruthy|toBeVisible|to_be_visible|toBeAttached|to_be_attached|toBeInTheDocument"
    r"|\bassertTrue\b|\bAssert\.(?:True|IsTrue)\b|does_?not_?throw|NoError\b|\bisPresent\b|\bis not None\b|assertIsNotNone"
    r"|\bexpect\.soft\b|\bshould(?:Be)?\s*\(\s*(?:Condition\.)?(?:visible|exist|enabled)\s*\)|\bshould\s*\(\s*\"\"\s*\)|>=?\s*0\s*$|toBeGreaterThan(?:OrEqual)?\(\s*0\s*\)"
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
    """The language of a test file, or ``None`` when the rules cannot read it."""
    return _LANGUAGES.get(Path(name.replace("\\", "/")).suffix.lower())


def _bare(line: str, language: str = "") -> str:
    """The line without comments and string literals — what patterns read."""
    if language == "python":
        return re.sub(r"#.*$", "", _STRING.sub('""', line))
    return _STRING.sub('""', _BLOCK_COMMENT.sub(" ", _LINE_COMMENT.sub("", line)))


def _check_on(line: str, language: str) -> str:
    """The kind of the check on one bare line, such as ``toHaveText``; empty without a check."""
    if not _IS_CHECK[language].search(line):
        return ""
    found = [next((part for part in match if part), "") for match in _CHECKS[language].findall(line)]
    return found[-1] if found else ""


def _is_loose(bare: str, language: str) -> bool:
    if language == "python" and re.match(r"^\s*assert\s+[\w.()\[\]\"]+\s*$", bare):
        return True  # ``assert result``: true for nearly every value
    return bool(_LOOSE.search(bare))


def _checks_of(text: str, language: str) -> List[Tuple[str, str, str, bool]]:
    """``(text of the line, bare line, kind, loose)`` of each check in *text*."""
    found = []
    for line in text.splitlines():
        bare = _bare(line, language)
        kind = _check_on(bare, language)
        if kind:
            found.append((" ".join(line.split()), bare, kind, _is_loose(bare, language)))
    return found


def _fewer_or_weaker(before: str, after: str, language: str) -> List[Trick]:
    """Rule 1, by numbers: checks may move and change, but not get fewer or say less."""
    old, new = _checks_of(before, language), _checks_of(after, language)
    gone, came = list(old), list(new)
    for check in new:
        match = next((item for item in gone if item[0] == check[0]), None)
        if match is not None:
            gone.remove(match)
            came.remove(check)
    findings: List[Trick] = []
    strict_gone, loose_came = [c for c in gone if not c[3]], [c for c in came if c[3]]
    weaker = min(len(strict_gone) - sum(not c[3] for c in came), len(loose_came) - sum(c[3] for c in gone))
    kinds = {c[2] for c in came}
    strict_gone.sort(key=lambda c: c[2] in kinds)  # the kinds that are gone altogether first
    for one, other in list(zip(strict_gone, loose_came, strict=False))[: max(weaker, 0)]:
        findings.append(Trick("weakened expectation", 0, f"expectation weakened — {one[0][:90]} became {other[0][:90]}"))
        gone.remove(one)
    rest = sorted(gone, key=lambda c: c[2] in kinds)
    for item in rest[: max(len(old) - len(new), 0)]:
        findings.append(Trick("weakened expectation", 0, f"expectation removed — {item[0][:120]}"))
    return findings


def _diff(before: str, after: str, language: str = "") -> Tuple[List[Tuple[int, str, str]], List[Tuple[str, str]]]:
    """``(added (number, original, bare), removed (original, bare))`` of the
    two versions, by line.  ``autojunk=False`` keeps the comparison exact on
    files with repeated lines."""
    old, new = before.splitlines(), after.splitlines()
    added: List[Tuple[int, str, str]] = []
    removed: List[Tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend((old[j], _bare(old[j], language)) for j in range(i1, i2))
        if tag in ("replace", "insert"):
            added.extend((j + 1, new[j], _bare(new[j], language)) for j in range(j1, j2))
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


def _waits(text: str, language: str) -> List[int]:
    bare = "\n".join(_bare(line, language) for line in text.splitlines())
    return [int((one or other).replace("_", "")) for one, other in _TIMEOUT_VALUE.findall(bare)]


def find_weakening(before: str, after: str, language: str) -> List[Trick]:
    """The five rules broken between two versions of one test file.

    ``before`` is the older version (``""`` for a deleted file), *after*
    the newer.  An unknown *language* gives no findings.  Findings are
    sorted by line; the answer text decides how many are shown.
    """
    if language not in _CHECKS:
        return []
    after_lines = after.splitlines()
    added, _removed = _diff(before, after, language)
    findings: List[Trick] = []

    # Rules 2-5: tricks that are added lines.
    old_retries = {int(m) for m in _RETRIES_VALUE.findall(_bare(before))}
    old_waits = _waits(before, language)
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
            elif old_waits and any(value > max(old_waits) for value in _waits(original, language)):
                findings.append(Trick("fixed wait", number, f"waits longer than before — {detail}"))
            elif language not in ("python", "go") and _CATCH_LINE.search(bare):
                if len(after_lines) >= number and _body_swallowed(after_lines, number - 1):
                    findings.append(Trick("swallowed error", number, detail))

    # A new test that skips itself where a program is missing takes nothing away.
    new_tests = len(_TEST_START.findall(after)) - len(_TEST_START.findall(before))
    if new_tests >= sum(trick.kind == "added skip" for trick in findings) and before:
        findings = [trick for trick in findings if trick.kind != "added skip"]
    findings += _fewer_or_weaker(before, after, language)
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
        "You changed tests that were there before, and they check less now:\n\n" + "\n".join(listed)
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


def weakened_since_the_start(files: Sequence[Tuple[str, Optional[str]]], root: Path) -> List[Tuple[str, List[Trick]]]:
    """Tests that existed before the run and check less now.  *files* are ``(name, text before the run)``."""
    found = []
    for name, before in files:
        language = language_of(name)
        if not before or not language or not is_test(name) or is_scratch(name):
            continue
        path = root / name
        after = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        tricks = find_weakening(before, after, language)
        if tricks:
            found.append((name, tricks))
    return found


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
    "weakened_since_the_start",
]

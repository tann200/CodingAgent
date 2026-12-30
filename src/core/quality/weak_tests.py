"""Q2: tests that prove little.

A test the run **added** can pass and still prove nothing.  Six ways are read
here, without a model, over the tests of the run: no check at all; only loose
checks; the expected value computed by the function under test; a fixed wait;
a dependence on the current time, a random number or the network; and the
thing under test itself replaced by a mock.  At most three, the worst first,
through the step ``code``.

The patterns of ``test_weakening.py`` are reused: what counts as a check, what
a loose check is, where a test begins, a fixed wait.  Python is read with the
ast; Java, TypeScript, C# and Go are read line by line, because their test
files have no tree to walk.  Two limits are said, not hidden: dependence on
the order of tests is not read (without running the suite twice, no pattern
can tell it from shared state), and a time or network value is only a finding
when it reaches a check line — a test that merely builds its fixture from the
clock is left alone, on purpose.

Standalone of any model.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from src.core.orchestration.graph.test_weakening import (
    _BLOCK_COMMENT,
    _FIXED_WAIT,
    _IS_CHECK,
    _LINE_COMMENT,
    _LOOSE,
    _TEST_START,
    _bare,
    language_of,
)
from src.core.orchestration.graph.untried_conditions import files_of_the_run, is_scratch, is_test

#: The six ways, worst first: a test with no check proves nothing; a mock of
#: the thing under test proves the mock; an expected value from the function
#: under test proves the function agrees with itself; then the flaky
#: dependence, the loose check, the fixed wait.
KINDS: Tuple[str, ...] = (
    "no check at all",
    "the thing under test is replaced by a mock",
    "the expected value is computed by the function under test",
    "depends on the time, a random number or the network",
    "only loose checks",
    "a fixed wait",
)
_ORDER = {kind: number for number, kind in enumerate(KINDS)}

#: The most findings one step lists.
_MOST = 3

_TIME = {
    "java": r"\bInstant\.now\s*\(|\bLocal(?:Date|Time|DateTime)\.now\s*\(|\bSystem\.currentTimeMillis\s*\(",
    "typescript": r"\bDate\.now\s*\(|\bnew\s+Date\s*\(",
    "python": r"\bdatetime\.now\s*\(|\bdate\.today\s*\(|\btime\.(?:time|monotonic)\s*\(",
    "csharp": r"\bDateTime\.(?:Now|UtcNow|Today)\b|\bDateTimeOffset\.Now\b",
    "go": r"\btime\.Now\s*\(",
}
_RANDOM = {
    "java": r"\bMath\.random\s*\(|\bnew\s+Random\s*\(|\bUUID\.randomUUID\s*\(",
    "typescript": r"\bMath\.random\s*\(|\brandomUUID\s*\(|\bcrypto\.random\w*\s*\(",
    "python": r"\brandom\.(?:random|randint|choice|shuffle|sample|uniform)\s*\(|\buuid\.\w+\s*\(",
    "csharp": r"\bnew\s+Random\s*\(|\bRandom\.Shared\b|\bGuid\.NewGuid\s*\(",
    "go": r"\brand\.\w+\s*\(",
}
_SEEDED = re.compile(r"\bseed(?:ed)?\s*[=(]|\bSetSeed\s*\(|\brand\.Seed\b", re.IGNORECASE)
_NETWORK = {
    "java": r"\bRestTemplate\b|\bWebClient\b|\bOkHttp\w*\b|\bHttpURLConnection\b|\bnew\s+Socket\s*\(",
    "typescript": r"\bfetch\s*\(|\baxios\b|\bXMLHttpRequest\b|\bhttps?\.get\s*\(",
    "python": r"\brequests\.(?:get|post|put|delete|head|request)\s*\(|\burlopen\s*\(|\bhttpx\.\w+\s*\(|\baiohttp\.\w+\s*\(|\bsocket\.\w+\s*\(",
    "csharp": r"\bHttpClient\b|\bWebClient\b|\.(?:GetAsync|GetStringAsync|PostAsync)\s*\(",
    "go": r"\bhttp\.(?:Get|Post|NewRequest)\s*\(|\bnet\.Dial\w*\s*\(",
}
#: A clock the test controls itself: not a dependence on the world.
_TIME_CONTROL = re.compile(
    r"\bfreezegun\b|\bfreeze_time\b|\btime_machine\b|\bmonkeypatch\.setattr\s*\([^)]*\b(?:time|datetime)\b",
    re.IGNORECASE,
)
#: A test whose contract is "the code does not raise" or "nothing happens":
#: the harness is the check, so it is not "no check at all".  Read over raw
#: lines — comments and test names, not bare code.
_RAISES_GUARD = re.compile(
    r"(?i)\b(?:must|should|does|will)[\s_]+not[\s_]+(?:raise|throw)\b"
    r"|\bno[\s_]+(?:exception|crash|error)\b"
    r"|\bnot\s+crash(?:es|ed)?\b"
    r"|\bwithout\s+(?:raising|throwing)\b"
    r"|\bnot\s+an?\s+error\b"
    r"|\braises\s+\w*Error\b"
    r"|\b(?:importable|loadable)\b",
)
_RAISES_GUARD_NAME = re.compile(
    r"(?i)no_?op|no_?crash|no_?exception|doe?s?_?not_?raise|is_?silent|silent_?on"
    r"|no_?error|without_?error|handles",
)
#: ``assert result`` — a bare name, attribute or index — is true for nearly
#: every value; ``assert result.startswith(x)`` is a real check, the call is
#: the comparison, so the bare-assert reading takes names without calls.
_BARE_ASSERT_LOOSE = re.compile(r"^\s*assert\s+[\w.\[\]\"']+\s*$")
#: A strong comparison beside a weak one is a real check: the strong half can
#: fail.  ``assert res is not None and "x" in str(res)`` is not loose; so is
#: ``assert (res is not None) is expected`` — the ``is not None`` is an operand
#: of a real comparison, not the check itself — and ``is False``/``isinstance``
#: are checks a wrong value can fail.
_STRONG_COMPARISON = re.compile(
    r"==|!=|\bin\b|\bisEqualTo\b|\btoEqual\b|\.equals\b"
    r"|\bisinstance\b"
    r"|\bis\s+(?:not\s+)?(?:True|False)\b"
    r"|\bis\s+(?!None\b|True\b|False\b|not\b)\w+"
    r"|\bis\s+not\s+(?!None\b)\w+",
    re.IGNORECASE,
)
#: A check delegated to a helper whose name says so: ``self._check_file(...)``
#: checks, although the test body holds no ``assert``.
_CHECK_CALL = re.compile(r"(?i)\b\w*(?:check|assert|expect|verify|raises)\w*\s*\(")
#: What mocks the thing under test: the type of the test file, or its module.
#: A mock field or a ``jest.mock`` call sits beside the tests, not inside
#: them, so this is read over the whole file.
_MOCK_TYPE = {
    "java": r"\bMockito\.(?:mock|mockStatic|spy)\s*\(\s*(\w+)|\bmock\s*\(\s*(\w+)\.class\b"
            r"|@(?:Mock|Spy)\b[^\n]*?\b(\w+)\s+\w+\s*[;=]|@(?:Mock|Spy)\b\s*\n\s*\b(\w+)\s+\w+\s*[;=]",
    "typescript": r"\b(?:jest|vi)\.mock\s*\(\s*['\"]([^'\"]+)['\"]\s*\)",
    "csharp": r"\bSubstitute\.For<(\w+)>|\bnew\s+Mock<(\w+)>|\bMock<(\w+)>",
}
#: An assignment ``var = value``, with any type prefix Java, C# or Go put
#: before the variable; ``==`` is a comparison, not an assignment.
_ASSIGNED = re.compile(r"^\s*(?:(?:[\w.<>\[\]]+)\s+)*?(\w+)\s*=(?!=)\s*(.+?)\s*$")
#: How far above a check the computed value may be assigned and still be
#: "the expected value of the check": ``expected = compute()`` beside
#: ``assert compute() == expected`` is a tautology; a value captured ten
#: lines above, before the operation, is a before/after comparison.
_NEAR = 3
#: A comparison between two operands, for the tautology reading.
_COMPARE_OP = re.compile(
    r"={2,3}|!={1,2}|<=|>=|\bis\s+not\b|\bis\b|\bin\s+not\b|\bin\b"
    r"|\.\s*(?:isEqualTo|toEqual|Equal|ToBe|toBe|to_equal)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Weakness:
    """One test that proves little; ``line`` is where the test begins."""

    path: str
    line: int
    kind: str
    detail: str


def _line_at(offsets: Sequence[int], position: int) -> int:
    """The 1-based line of a character position."""
    low, high = 0, len(offsets) - 1
    while low < high:
        middle = (low + high + 1) // 2
        if offsets[middle] <= position:
            low = middle
        else:
            high = middle - 1
    return low + 1


def _blocks(text: str) -> List[Tuple[int, int]]:
    """``(start, end)`` line numbers of each test, up to the next one."""
    lines = text.splitlines()
    offsets: List[int] = []
    total = 0
    for line in lines:
        offsets.append(total)
        total += len(line) + 1
    starts = [match.start() for match in _TEST_START.finditer(text)]
    spans: List[Tuple[int, int]] = []
    for index, start in enumerate(starts):
        end = len(lines) if index + 1 >= len(starts) else _line_at(offsets, starts[index + 1]) - 1
        spans.append((_line_at(offsets, start), end))
    return spans


def _under_test_name(name: str) -> str:
    """The class or module a test file is about: ``CalcTests.cs`` → ``Calc``,
    ``total.test.js`` → ``total``, ``test_calc.py`` → ``calc``."""
    stem = Path(name.replace("\\", "/")).stem
    stem = re.sub(r"(?i)\.(?:test|spec)$", "", stem)
    stem = re.sub(r"(?i)[_.]?(?:Tests?|Spec(?:ification)?|Suite)$", "", stem)
    return stem


def _joined(bare_lines: Sequence[str], offset: int, limit: int = 8) -> str:
    """The statement at *offset*, joined with the lines that follow while its
    brackets are unbalanced: ``assert foo(`` plus its arguments is one check,
    not three lines."""
    parts = [bare_lines[offset]]
    depth = sum(line.count("(") + line.count("[") - line.count(")") - line.count("]") for line in parts)
    following = offset + 1
    while depth > 0 and following < len(bare_lines) and following - offset < limit:
        parts.append(bare_lines[following])
        depth += bare_lines[following].count("(") + bare_lines[following].count("[") \
            - bare_lines[following].count(")") - bare_lines[following].count("]")
        following += 1
    return " ".join(line.strip() for line in parts)


def _comma_parts(bare_line: str, start: int) -> List[str]:
    """The comma-separated parts inside the call that opens at *start*."""
    depth = 0
    parts: List[str] = []
    current: List[str] = []
    for index in range(start, len(bare_line)):
        char = bare_line[index]
        if char == "(":
            depth += 1
            if depth == 1:
                continue
        elif char == ")":
            depth -= 1
            if depth == 0:
                parts.append("".join(current))
                break
        elif char == "," and depth == 1:
            parts.append("".join(current))
            current = []
            continue
        if depth >= 1:
            current.append(char)
    return [part.strip() for part in parts if part.strip()]


def _sides(bare_line: str) -> List[List[str]]:
    """Candidate ways of splitting a check line into the operands it
    compares.  A comparison ``a == b`` splits at the operator; a check call
    ``assertEquals(a, b)`` splits at its top-level commas; ``Assert.Equal(a,
    b)`` has both shapes, so both candidates are offered.  A value only
    counts as "computed by the function under test" when the check puts it
    on one side and the call on the other; a variable that is merely an
    argument of the call is not."""
    splits: List[List[str]] = []
    match = _COMPARE_OP.search(bare_line)
    if match:
        splits.append([bare_line[: match.start()].strip(), bare_line[match.end():].strip()])
    start = bare_line.find("(")
    if start >= 0:
        parts = _comma_parts(bare_line, start)
        if len(parts) >= 2:
            splits.append(parts)
    if not splits:
        splits.append([bare_line.strip()])
    return splits


def _call_texts(bare_line: str) -> List[str]:
    """The full text of every top-level call on the line, receiver and
    brackets included: the tautology reading compares call texts, so
    ``total(1, 2)`` and ``total(3, 4)`` are not the same computation, and a
    call nested inside another is not the value's own computation —
    ``cmd = build(Path("x"))`` compares with ``str(Path("x"))`` is not the
    function agreeing with itself."""
    texts: List[str] = []
    covered_until = -1
    for match in re.finditer(r"(?<!\w)(\w+(?:\.\w+)*)\s*\(", bare_line):
        if match.start() <= covered_until:
            continue
        depth = 0
        index = match.end() - 1
        while index < len(bare_line):
            char = bare_line[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    texts.append(bare_line[match.start():index + 1])
                    covered_until = index
                    break
            index += 1
    return texts


def _raw_line(line: str, language: str) -> str:
    """The line without comments but with its strings: the tautology reading
    compares call texts, and ``f("a")`` and ``f("b")`` are different calls —
    a reading over string-blanked lines would call them the same."""
    if language == "python":
        return re.sub(r"#.*$", "", line)
    return _LINE_COMMENT.sub("", _BLOCK_COMMENT.sub(" ", line))


def _all_call_texts(line_text: str) -> List[str]:
    """The full text of every call on the line, nested ones included: the
    self-comparison reading looks for the same call twice, and the check
    wrapper (``assertEquals(f(1), f(1))``) is not the compared value — the
    two ``f(1)`` are."""
    texts: List[str] = []
    for match in re.finditer(r"\b(\w+)\s*\(", line_text):
        depth = 0
        index = match.end() - 1
        while index < len(line_text):
            char = line_text[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    texts.append(line_text[match.start():index + 1])
                    break
            index += 1
    return texts


def _has_call_between(bare: Sequence[str], low: int, high: int) -> bool:
    """True when a line strictly between *low* and *high* calls something.
    An operation between the assignment and the check makes the comparison a
    before/after reading — ``before = f(); op(); assert f() == before`` —
    not a tautology: the value the check compares with was computed at
    another time, and a bug in ``f`` can still fail it."""
    start, end = sorted((low, high))
    return any(re.search(r"\w+\s*\(", bare[index]) for index in range(start + 1, end))


def _has_other_call(line_text: str, call: str) -> bool:
    """True when *line_text* holds a call that is not *call*.  An operation on
    the check line itself — ``assert world.finish(steps)["ok"] and
    len(world.prompts) == count`` — is work done after the capture, so the
    comparison is a before/after reading, not the function agreeing with
    itself."""
    return any(text != call for text in _call_texts(line_text))


def _is_loose_line(bare: str, language: str) -> bool:
    """Whether one bare check line passes for nearly every value.

    ``assert result`` — a bare name — is loose; ``assert result.startswith(x)``
    is a real check, so the bare-assert reading takes names without calls.
    A weak match beside a strong comparison is a real check too — the strong
    half can fail.  The rest is ``_LOOSE`` of ``test_weakening.py``, as it is.
    """
    if language == "python" and _BARE_ASSERT_LOOSE.match(bare):
        return True
    return bool(_LOOSE.search(bare)) and not _STRONG_COMPARISON.search(bare)


def _assignments(bare_lines: Sequence[str]) -> List[Tuple[str, str, int]]:
    """``(variable, right-hand side, line index)`` for every ``var = value``
    on a line the test body sits at: the bracket depth after the first line,
    or depth zero.  A deeper line is a continuation — a keyword argument,
    not an assignment; so is a line that ends in a comma, which is an
    argument or a list item even when the depth reading puts it at the body.
    A TypeScript test body sits one bracket deeper than the ``test(`` line it
    starts with; a Python body sits at the depth of its ``def`` line; this
    reads both without naming the language."""
    found: List[Tuple[str, str, int]] = []
    depth = 0
    base: Optional[int] = None
    for index, line in enumerate(bare_lines):
        at_body = base is not None and (depth == 0 or depth == base)
        depth += line.count("(") - line.count(")")
        if base is None:
            base = depth
        if at_body and not line.rstrip().endswith(","):
            match = _ASSIGNED.match(line)
            if match:
                found.append((match.group(1), match.group(2), index))
    return found


def _assigned_from(bare_lines: Sequence[str], patterns: Tuple[Optional[str], ...]) -> Dict[str, str]:
    """``{variable: pattern}`` for every ``var = value`` whose value matches
    one of *patterns* — the values a test takes from the outside world."""
    found: Dict[str, str] = {}
    for var, rhs, _ in _assignments(bare_lines):
        for pattern in patterns:
            if pattern and re.search(pattern, rhs):
                found[var] = pattern
                break
    return found


def _python_weaknesses(text: str, name: str) -> List[Weakness]:
    found: List[Weakness] = []
    lines = text.splitlines()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return found
    imported: Dict[str, str] = {}  # symbol -> the module it was imported from
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imported[alias.name] = node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported[alias.name.split(".")[0]] = alias.name
    # A helper whose name does not say "check" but whose body asserts: a test
    # that delegates its check to one checks, too.
    helpers_with_checks: Set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        unparsed = ast.unparse(node)
        if "assert" in unparsed or "raises(" in unparsed:
            helpers_with_checks.add(node.name)
    subject = re.sub(r"^test_", "", _under_test_name(name))
    seeded = bool(_SEEDED.search(text))  # a module-level seed governs every test here
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorators = [ast.unparse(decorator) for decorator in node.decorator_list]
        if any("fixture" in d for d in decorators):
            continue  # a fixture named test_* builds; it does not check
        if not (node.name.startswith("test") or any("pytest.mark" in d for d in decorators)):
            continue
        begin = min([node.lineno] + [d.lineno for d in node.decorator_list if isinstance(d, ast.Call)] or [node.lineno])
        end = node.end_lineno or node.lineno
        raw_block = lines[begin - 1 : end]
        bare_lines = [_bare(line, "python") for line in raw_block]
        block = "\n".join(bare_lines)
        outside = _assigned_from(bare_lines, (_TIME["python"], _RANDOM["python"], _NETWORK["python"]))
        checks = [
            number for number in range(begin, end + 1)
            if _IS_CHECK["python"].search(bare_lines[number - begin])
        ]
        line = node.lineno
        guarded = any(_RAISES_GUARD.search(raw) for raw in raw_block) or bool(_RAISES_GUARD_NAME.search(node.name))
        delegated = any(
            _CHECK_CALL.search(bare_line)
            or any(re.search(rf"\b{re.escape(helper)}\s*\(", bare_line) for helper in helpers_with_checks)
            for bare_line in bare_lines
        )
        if not checks and not guarded and not delegated:
            found.append(Weakness(name, line, KINDS[0], f"`{node.name}` runs the code and checks nothing"))
        elif checks and all(_is_loose_line(_joined(bare_lines, number - begin), "python") for number in checks):
            found.append(Weakness(name, line, KINDS[4], f"`{node.name}` checks nothing a wrong value could fail"))
        # The expected value computed by the function under test: the same
        # call on both sides, or a value assigned from a call just above the
        # check that the check compares with that very call.  Read over raw
        # lines — strings kept — because ``f("a")`` and ``f("b")`` are
        # different computations.  A test is weak only when *every* check is
        # such a self-agreement: a check that compares with anything else
        # proves something, and the test proves something with it.
        raw_lines = [_raw_line(raw, "python") for raw in raw_block]
        assigned_calls: Dict[str, List[Tuple[str, int]]] = {}
        for var, rhs, index in _assignments(bare_lines):
            raw_match = _ASSIGNED.match(raw_lines[index])
            for call in _call_texts(raw_match.group(2) if raw_match else rhs):
                assigned_calls.setdefault(var, []).append((call, index))
        tautologies: Dict[int, str] = {}
        for assert_node in ast.walk(node):
            if isinstance(assert_node, ast.Assert) and isinstance(assert_node.test, ast.Compare):
                test = assert_node.test
                if test.comparators and ast.dump(test.left) == ast.dump(test.comparators[0]):
                    tautologies.setdefault(
                        assert_node.lineno - begin, "both sides of the check are the same call"
                    )
        check_offsets = [number - begin for number in checks]
        for check_index in check_offsets:
            joined_raw = _joined(raw_lines, check_index)
            for sides in _sides(joined_raw):
                for var, calls in assigned_calls.items():
                    var_side = next(
                        (side_index for side_index, side in enumerate(sides)
                         if re.search(rf"\b{re.escape(var)}\b", side)),
                        None,
                    )
                    if var_side is None:
                        continue
                    same_call = next(
                        (call for call, assigned_index in calls
                         if abs(check_index - assigned_index) <= _NEAR
                         and not _has_call_between(raw_lines, assigned_index, check_index)
                         and not _has_other_call(joined_raw, call)
                         and any(call in side for side_index, side in enumerate(sides) if side_index != var_side)),
                        "",
                    )
                    if same_call:
                        tautologies.setdefault(
                            check_index,
                            f"`{var}` is the result of `{same_call}`, which the check compares with",
                        )
                        break
                if check_index in tautologies:
                    break
        if checks and all(offset in tautologies for offset in check_offsets):
            found.append(Weakness(name, line, KINDS[2], tautologies[min(tautologies)]))
        # The thing under test replaced by a mock.
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not decorator.args:
                continue
            target = decorator.args[0]
            if not (isinstance(target, ast.Constant) and isinstance(target.value, str)):
                continue
            func = decorator.func
            patched = (
                isinstance(func, ast.Name) and func.id == "patch"
            ) or (
                isinstance(func, ast.Attribute) and func.attr == "patch"
                and isinstance(func.value, ast.Name) and func.value.id == "mock"
            )
            if not patched:
                continue
            module, _, symbol = target.value.rpartition(".")
            from_module = imported.get(symbol, "")
            if (symbol and from_module and from_module == module) or (symbol and symbol == subject):
                found.append(Weakness(name, line, KINDS[1], f"`{target.value}` replaces the very code the test is about"))
                break
        # The rest is read over the bare lines of the block.
        for pattern in _FIXED_WAIT["python"]:
            if re.search(pattern, block):
                found.append(Weakness(name, line, KINDS[5], "a fixed wait: the test sleeps for a time that is not its result"))
                break
        if not seeded and not _TIME_CONTROL.search(block):
            for pattern in (_TIME["python"], _RANDOM["python"], _NETWORK["python"]):
                if not pattern:
                    continue
                reaches_check = any(
                    re.search(pattern, bare_lines[number - begin])
                    or any(re.search(rf"\b{re.escape(var)}\b", bare_lines[number - begin]) for var in outside)
                    for number in checks
                )
                if reaches_check:
                    found.append(Weakness(name, line, KINDS[3], "the result depends on something outside the test"))
                    break
    return found


def _mock_finding(text: str, language: str, subject: str) -> Tuple[int, str]:
    """``(line, detail)`` when the file mocks the very thing under test.  The
    raw text is read: a ``jest.mock`` path is a string, and strings are what
    ``_bare`` removes.  A mock field or a module mock sits beside the tests,
    so the whole file is read, not one block."""
    pattern = _MOCK_TYPE.get(language)
    if not pattern or not subject:
        return 0, ""
    for match in re.finditer(pattern, text):
        mocked = next((group for group in match.groups() if group), "")
        if not mocked:
            continue
        base = Path(mocked.replace("\\", "/")).stem if language == "typescript" else mocked
        base = re.sub(r"(?i)\.(?:test|spec)$", "", base)
        if base.lower() == subject.lower():
            line = text.count("\n", 0, match.start()) + 1
            return line, f"`{mocked}` is mocked: the test proves the mock, not the code"
    return 0, ""


def _generic_weaknesses(text: str, name: str, language: str) -> List[Weakness]:
    """Java, TypeScript, C# and Go: the blocks of ``test_weakening``, read line by line."""
    found: List[Weakness] = []
    lines = text.splitlines()
    subject = _under_test_name(name)
    seeded = bool(_SEEDED.search(text))  # a module-level seed governs every test here
    mock_line, mock_detail = _mock_finding(text, language, subject)
    if mock_detail:
        found.append(Weakness(name, mock_line, KINDS[1], mock_detail))
    for begin, end in _blocks(text):
        raw_block = lines[begin - 1 : end]
        bare = [_bare(line, language) for line in raw_block]
        block = "\n".join(bare)
        time_control = bool(_TIME_CONTROL.search(block))
        outside = _assigned_from(bare, (_TIME.get(language), _RANDOM.get(language), _NETWORK.get(language)))
        check_offsets = [offset for offset, line in enumerate(bare) if _IS_CHECK[language].search(line)]
        guarded = any(_RAISES_GUARD.search(raw) for raw in raw_block) \
            or bool(_RAISES_GUARD_NAME.search("\n".join(raw_block[:3])))
        delegated = any(_CHECK_CALL.search(line) for line in bare)
        if not check_offsets and not guarded and not delegated:
            found.append(Weakness(name, begin, KINDS[0], "the test runs and checks nothing"))
        elif check_offsets and all(
            _is_loose_line(_joined(bare, offset), language) for offset in check_offsets
        ):
            found.append(Weakness(name, begin, KINDS[4], "every check passes for nearly every value"))
        # The expected value computed by the function under test.  As in the
        # Python reading: raw lines, top-level calls, interference from work
        # on the check line, and a test is weak only when every check is a
        # self-agreement.
        raw_lines = [_raw_line(raw, language) for raw in raw_block]
        assigned_calls: Dict[str, List[Tuple[str, int]]] = {}
        for var, rhs, index in _assignments(bare):
            raw_match = _ASSIGNED.match(raw_lines[index])
            for call in _call_texts(raw_match.group(2) if raw_match else rhs):
                assigned_calls.setdefault(var, []).append((call, index))
        tautologies: Dict[int, str] = {}
        for offset in check_offsets:
            raw_line = raw_lines[offset]
            texts = _all_call_texts(raw_line)
            self_call = next((text for text in set(texts) if texts.count(text) >= 2), "")
            if self_call:
                tautologies.setdefault(offset, f"`{self_call}` is compared with itself")
                continue
            for sides in _sides(raw_line):
                for var, calls in assigned_calls.items():
                    var_side = next(
                        (side_index for side_index, side in enumerate(sides)
                         if re.search(rf"\b{re.escape(var)}\b", side)),
                        None,
                    )
                    if var_side is None:
                        continue
                    same_call = next(
                        (call for call, assigned_index in calls
                         if abs(offset - assigned_index) <= _NEAR
                         and not _has_call_between(raw_lines, assigned_index, offset)
                         and not _has_other_call(raw_line, call)
                         and any(call in side for side_index, side in enumerate(sides) if side_index != var_side)),
                        "",
                    )
                    if same_call:
                        tautologies.setdefault(
                            offset,
                            f"`{var}` is the result of `{same_call}`, which the check compares with",
                        )
                        break
                if offset in tautologies:
                    break
        if check_offsets and all(offset in tautologies for offset in check_offsets):
            found.append(Weakness(name, begin, KINDS[2], tautologies[min(tautologies)]))
        for pattern in _FIXED_WAIT.get(language, ()):
            if re.search(pattern, block):
                found.append(Weakness(name, begin, KINDS[5], "a fixed wait: the test sleeps for a time that is not its result"))
                break
        if not seeded and not time_control:
            for outside_pattern in (_TIME.get(language), _RANDOM.get(language), _NETWORK.get(language)):
                if not outside_pattern:
                    continue
                reaches_check = any(
                    re.search(outside_pattern, bare[offset])
                    or any(re.search(rf"\b{re.escape(var)}\b", bare[offset]) for var in outside)
                    for offset in check_offsets
                )
                if reaches_check:
                    found.append(Weakness(name, begin, KINDS[3], "the result depends on something outside the test"))
                    break
    return found


def weak_test_findings(text: str, name: str) -> List[Weakness]:
    """The ways *name* — a test file — proves little, worst first."""
    language = language_of(name)
    if language is None:
        return []
    found = _python_weaknesses(text, name) if language == "python" else _generic_weaknesses(text, name, language)
    found.sort(key=lambda weakness: (_ORDER[weakness.kind], weakness.path, weakness.line))
    return found


def weak_test_problems(orchestrator: Any) -> List[str]:
    """The findings of the tests this run **added**, worst first, at most three."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    found: List[Weakness] = []
    for name, before in files_of_the_run(orchestrator):
        if not (before is None and is_test(name) and not is_scratch(name)):
            continue
        path = root / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found += weak_test_findings(text, name)
    found.sort(key=lambda weakness: (_ORDER[weakness.kind], weakness.path, weakness.line))
    return [f"- {w.path}:{w.line} {w.kind}: {w.detail}" for w in found[:_MOST]]


__all__ = ["KINDS", "Weakness", "weak_test_findings", "weak_test_problems"]

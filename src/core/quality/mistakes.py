"""D7: small mistakes on purpose — would the tests notice one?

The honest question about a test is not "does it pass" but "would it notice a
mistake".  This module takes the lines the run added — in source files, not in
tests, comments or texts — and turns one sign of each into its neighbour:
``>=`` into ``>``, ``<=`` into ``<``, ``==`` into ``!=``, ``+`` into ``-``,
``and`` into ``or``, ``&&`` into ``||``, ``true`` into ``false``, a return into
``None``.  One mistake at a time — every earlier mistake is put back before
the next attempt, and each attempt begins with the original text of the file
byte for byte — in a copy of the project (``project_copy``).  For Python
the signs are read with ``ast`` and ``tokenize``, so a sign in a text is not
changed; for other languages a line with a quote or a comment sign is left
out.  A Python file that no longer compiles throws the mistake away.

The tests of the run (``proof_target``) and the tests that ran green in this
run are run with the mistake.  When every one still passes, nobody notices this
mistake: the step ``mistakes`` names at most three places —
``src/pay.py:14: with > instead of >= every test still passes`` — and asks for
a test that notices it, or one sentence why it makes no difference.  It is
asked only once, and only with ``"effort": "thorough"``.

Five minutes for all, 60 seconds for one run.  Over: the check stops and the
notes say how many were tried.  An endless loop after a change is killed by the
time limit and counts as noticed.  Some mistakes change nothing (``x >= 0`` for
a length) — that is why one sentence is enough as an answer.  The real project
is only read; the copy is removed however this ends.
"""

from __future__ import annotations

import ast
import hashlib
import io
import re
import subprocess
import time
import tokenize
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.orchestration.effort import current_effort
from src.core.orchestration.graph.untried_conditions import (
    added_lines,
    files_of_the_run,
    find_conditions,
    is_source,
    is_test,
)
from src.core.orchestration.run_log import log_event
from src.core.quality import proof
from src.core.quality import stable as _stable
from src.core.quality.project_copy import CopyError, project_copy
from src.core.security.redaction import redact_secrets

#: At most eight mistakes are tried (D7 item 1).
_MOST_MISTAKES = 8
#: At most two mistakes for each line.
_PER_LINE = 2
#: At most three places are named in the step (D7 item 4).
_MOST_ASKED = 3
#: The most test files one check runs, as the proof does.
_MOST_FILES = 12
#: Five minutes for all; 60 seconds for one run (D7 item 5).
_TOTAL_S = 300.0
_ONE_RUN_S = 60.0
_CACHE = "_quality_mistakes_result"

#: The sign of a Python operator and its neighbour.
_PY_OP_SWAPS = {
    ">=": ">", ">": ">=", "<=": "<", "<": "<=", "==": "!=", "!=": "==",
    "+": "-", "-": "+",
}
#: The sign of a Python word and its neighbour.
_PY_NAME_SWAPS = {"and": "or", "or": "and", "True": "False", "False": "True"}
#: The signs of another language, in the order they are offered: a compound
#: sign before its parts, so ``>=`` is one mistake and never two.  A line
#: with a quote or a comment sign is left out before any of these is read.
#: ``===`` and ``!==`` are signs of their own: the ``==``/``!=`` patterns
#: look past them, so they never offer ``=!=`` at the second ``=``.
_OTHER_SIGNS = (
    (re.compile(r">="), ">"),
    (re.compile(r"<=(?!>)"), "<"),
    (re.compile(r"(?<![=!])==(?!=)"), "!="),
    (re.compile(r"(?<!!)!=(?!=)"), "=="),
    # With a space on both sides they compare; ``Array<string>``, ``=>``,
    # ``->`` and ``<Panel>`` do not, and no test runs on what does not compile.
    (re.compile(r"(?<=\s)>(?=\s)"), ">="),
    (re.compile(r"(?<=\s)<(?=\s)"), "<="),
    (re.compile(r"&&"), "||"),
    (re.compile(r"\|\|"), "&&"),
    (re.compile(r"\band\b"), "or"),
    (re.compile(r"\bor\b"), "and"),
    (re.compile(r"\btrue\b"), "false"),
    (re.compile(r"\bfalse\b"), "true"),
    (re.compile(r"(?<!\+)\+(?![+=])"), "-"),
    (re.compile(r"(?<!\w)-(?![\w=>-])"), "+"),
)
_QUOTES = ("'", '"')
_COMMENT_SIGNS = ("#", "//")
#: A comment over several lines, and a line of one in the usual form.
_LONG_COMMENT = re.compile(r"/\*.*?(?:\*/|\Z)|<!--.*?(?:-->|\Z)", re.DOTALL)
_COMMENT_LINE = re.compile(r"\s*(?:\*|--)")


@dataclass(frozen=True)
class Mistake:
    """One small mistake: one sign of one line of the change turned into its
    neighbour.  ``start_col``/``end_col`` are 0-based columns of that line."""

    path: str
    line: int
    start_col: int
    end_col: int
    replacement: str
    description: str


@dataclass(frozen=True)
class Unnoticed:
    """A mistake every test of the run still passes."""

    path: str
    line: int
    description: str


@dataclass(frozen=True)
class Mistakes:
    """The verdict of one mistake check.

    ``checked``: the check ran to its end; ``request`` asks for the unnoticed
    ones, or is empty when every mistake was noticed.  ``not_checked``: the
    check did not run or did not finish, and ``reason`` says why.  ``idle``:
    the change added no line a small mistake fits.  ``off``: the effort is
    not thorough.  ``ran``/``noticed``: how many mistakes were tried and how
    many a test noticed.
    """

    status: str
    ran: int = 0
    noticed: int = 0
    unnoticed: Tuple[Unnoticed, ...] = ()
    reason: str = ""
    request: str = ""


def _apply(text: str, mistake: Mistake) -> str:
    """The text of the file with *mistake* made — one sign, the rest byte for
    byte, the line ending of that line kept."""
    lines = text.splitlines(keepends=True)
    index = mistake.line - 1
    if index < 0 or index >= len(lines):
        return text
    line = lines[index]
    for ending in ("\r\n", "\n", "\r"):
        if line.endswith(ending):
            content = line[: -len(ending)]
            break
    else:
        content = line
        ending = ""
    changed = content[: mistake.start_col] + mistake.replacement + content[mistake.end_col:]
    lines[index] = changed + ending
    return "".join(lines)


def _clear_pyc(path: Path) -> None:
    """The bytecode of the file before the mistake: same size, same second,
    and Python would run the old bytecode again."""
    folder = path.parent / "__pycache__"
    try:
        for stale in folder.glob(f"{path.stem}.*.pyc"):
            stale.unlink(missing_ok=True)
    except OSError:
        pass


def _cancelled(cancel_event: Any) -> bool:
    if cancel_event is None:
        return False
    return bool(getattr(cancel_event, "is_set", lambda: False)())


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:57] + "..."


# ---------------------------------------------------------------------------
# The candidates of one file.
# ---------------------------------------------------------------------------
def _token_lines(source: str) -> Dict[int, List[tokenize.TokenInfo]]:
    """The operator and word tokens of *source* by line.  A text is a STRING
    token and a comment a COMMENT token, so neither is ever read as code."""
    result: Dict[int, List[tokenize.TokenInfo]] = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type in (tokenize.OP, tokenize.NAME):
                result.setdefault(token.start[0], []).append(token)
    except (tokenize.TokenError, IndentationError, SyntaxError, ValueError):
        return {}
    return result


def _return_by_line(source: str) -> Dict[int, Mistake]:
    """``return x`` -> ``return None`` for every single-line return, by line.
    The sign of the value is read from the ast, so a text is not touched."""
    result: Dict[int, Mistake] = {}
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return result
    lines = source.splitlines()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Return) or node.value is None:
            continue
        value = node.value
        if value.end_lineno != value.lineno or value.end_lineno != node.lineno:
            continue  # a return over several lines: left alone
        if value.lineno in result:
            continue
        end_col = value.end_col_offset
        if end_col is None:  # the stubs say it may be missing; never seen in practice
            continue
        line = lines[value.lineno - 1] if value.lineno <= len(lines) else ""
        # The tree counts bytes, and "ä" is two of them.
        coded = line.encode("utf-8")
        start_col = len(coded[:value.col_offset].decode("utf-8", "replace"))
        end_col = len(coded[:end_col].decode("utf-8", "replace"))
        source_text = line[start_col:end_col]
        result[value.lineno] = Mistake(
            path="",
            line=value.lineno,
            start_col=start_col,
            end_col=end_col,
            replacement="None",
            description=f"returning None instead of {_short(source_text)}",
        )
    return result


def _python_mistakes(
    name: str, lines: Sequence[str], lineno: int,
    tokens: Sequence[tokenize.TokenInfo], returns: Dict[int, Mistake],
) -> List[Mistake]:
    """The mistakes one Python line offers: its operator and word signs, and
    its return.  A ``+`` between texts is left out when a text is in the line."""
    result: List[Mistake] = []
    has_text = any(token.type == tokenize.STRING for token in tokens)
    seen = set()
    for token in tokens:
        if token.type == tokenize.OP:
            neighbour = _PY_OP_SWAPS.get(token.string)
        elif token.type == tokenize.NAME:
            neighbour = _PY_NAME_SWAPS.get(token.string)
        else:
            continue
        if neighbour is None:
            continue
        if token.string in ("+", "-") and has_text:
            continue
        key = (token.start[1], token.string)
        if key in seen:
            continue
        seen.add(key)
        result.append(Mistake(
            path=name, line=lineno,
            start_col=token.start[1], end_col=token.end[1],
            replacement=neighbour,
            description=f"with {neighbour} instead of {token.string}",
        ))
    returning = returns.get(lineno)
    if returning is not None:
        result.append(Mistake(returning.path or name, returning.line, returning.start_col,
                              returning.end_col, returning.replacement, returning.description))
    return result


def _other_mistakes(name: str, lineno: int, line: str) -> List[Mistake]:
    """The mistakes one line of another language offers.  A line with a quote
    or a comment sign is left out — a ``+`` between texts is one of them."""
    if any(quote in line for quote in _QUOTES) or any(sign in line for sign in _COMMENT_SIGNS):
        return []
    if _COMMENT_LINE.match(line):
        return []
    result: List[Mistake] = []
    for pattern, neighbour in _OTHER_SIGNS:
        match = pattern.search(line)
        if match is None:
            continue
        result.append(Mistake(
            path=name, line=lineno,
            start_col=match.start(), end_col=match.end(),
            replacement=neighbour,
            description=f"with {neighbour} instead of {match.group()}",
        ))
        if len(result) >= _PER_LINE:
            break
    return result


def _candidate_mistakes(name: str, before: str, after: str) -> List[Mistake]:
    """The mistakes the lines *after* added over *before* offer: the lines with
    a condition first (``find_conditions``), then the other added lines, at
    most two for each line and eight in all."""
    added = added_lines(before, after)
    if not added:
        return []
    try:
        conditions = find_conditions(name, before, after)
    except Exception:
        conditions = []
    condition_lines = [condition.line for condition in conditions if condition.line in added]
    seen_conditions = set(condition_lines)
    others = sorted(number for number in added if number not in seen_conditions)
    order = condition_lines + others

    lines = after.splitlines()
    python = name.endswith(".py")
    tokens_by_line = _token_lines(after) if python else {}
    returns = _return_by_line(after) if python else {}

    commented = set() if python else {
        number
        for part in _LONG_COMMENT.finditer(after)
        for number in range(after.count("\n", 0, part.start()) + 1, after.count("\n", 0, part.end()) + 2)
    }

    candidates: List[Mistake] = []
    per_line: Dict[int, int] = {}
    for lineno in order:
        if lineno in commented:
            continue
        if lineno < 1 or lineno > len(lines):
            continue
        if python:
            found = _python_mistakes(name, lines, lineno, tokens_by_line.get(lineno, []), returns)
        else:
            found = _other_mistakes(name, lineno, lines[lineno - 1])
        for mistake in found:
            if per_line.get(lineno, 0) >= _PER_LINE:
                break
            if len(candidates) >= _MOST_MISTAKES:
                return candidates
            candidates.append(mistake)
            per_line[lineno] = per_line.get(lineno, 0) + 1
    return candidates


def _all_candidates(orchestrator: Any) -> List[Mistake]:
    """The mistakes of every source file the run changed, at most eight."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    candidates: List[Mistake] = []
    for name, before in files_of_the_run(orchestrator):
        if not is_source(name):
            continue
        path = root / name
        if not path.is_file():
            continue
        try:
            after = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        candidates.extend(_candidate_mistakes(name, before or "", after))
        if len(candidates) >= _MOST_MISTAKES:
            break
    return candidates[:_MOST_MISTAKES]


# ---------------------------------------------------------------------------
# The tests the check runs.
# ---------------------------------------------------------------------------
def _green_tests(history: Sequence[Mapping[str, Any]], root: Path) -> List[str]:
    """The test files a test command ran green with in this run: the files of
    a successful ``run_tests``, and the test files a successful test command
    named."""
    found: List[str] = []
    for name, arguments, reply in proof._pairs(history):
        if name in ("run_tests", "run_js_tests"):
            if proof._succeeded(name, reply):
                listed = arguments.get("test_files")
                if isinstance(listed, list):
                    found.extend(str(item) for item in listed)
            continue
        if name in proof._SHELLS:
            command = str(arguments.get("command") or "")
            inner = reply.get("result", reply)
            ok = inner.get("returncode") == 0 if isinstance(inner, Mapping) else False
            if not (ok and proof._TEST_RUN.search(command)):
                continue
            for token in command.split():
                clean = token.strip("\"'")
                if is_test(clean):
                    found.append(clean)
    unique: List[str] = []
    seen = set()
    for name in found:
        if name in seen or not (root / name).is_file():
            continue
        seen.add(name)
        unique.append(name)
    return unique[:_MOST_FILES]


# ---------------------------------------------------------------------------
# The check.
# ---------------------------------------------------------------------------
def check_mistakes(
    orchestrator: Any,
    history: Sequence[Mapping[str, Any]],
    task: str = "",
    cancel_event: Any = None,
) -> Mistakes:
    """Try the small mistakes of the run's own lines, one at a time, in a copy:
    a mistake every test still passes is named.  The real project is only read;
    the copy is removed however this ends."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    if current_effort().name != "thorough":
        return Mistakes("off", reason="the effort is not thorough — the mistakes are for thorough runs only")
    green, _timeout = proof.run_facts(history)
    if not green:
        return Mistakes("not_checked", reason="the tests did not pass after the last edit")
    target = proof.proof_target(orchestrator)
    run_tests = list(target.tests) if target is not None else []
    tests = run_tests + _green_tests(history, root)
    unique: List[str] = []
    seen = set()
    for name in tests:
        if name in seen:
            continue
        seen.add(name)
        unique.append(name)
    if not unique:
        return Mistakes("not_checked", reason="there is no test of the run to run with a mistake")
    candidates = _all_candidates(orchestrator)
    if not candidates:
        return Mistakes("idle", reason="the change added no line a small mistake fits")

    unnoticed: List[Unnoticed] = []
    noticed = 0
    ran = 0
    reason = ""
    touched: List[str] = []
    originals: Dict[str, str] = {}
    try:
        with project_copy(root) as copy:
            shapes = _stable._shapes(copy)
            deadline = time.monotonic() + _TOTAL_S
            # A test that fails in the copy anyway, because it needs a file that
            # the copy leaves out, would "notice" every mistake.
            first, _unsupported = proof._run_tests(root, copy, unique, int(_ONE_RUN_S))
            _stable._clean_between_runs(copy, shapes)
            if first and any(state != "passed" for state in first.values()):
                return Mistakes("not_checked", reason="the tests do not pass in the copy without a mistake either")
            for mistake in candidates:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    reason = f"the {int(_TOTAL_S)}-second limit ran out after {ran} mistake(s)"
                    break
                if _cancelled(cancel_event):
                    reason = "the run was cancelled — the check stopped after the current mistake"
                    break
                # Every earlier mistake is put back first: one attempt holds
                # one mistake, and every other file is the original text.  The
                # text put back is the one read when that file was given its
                # mistake — a later read of the real project cannot leave a
                # stale sign in the copy.
                for name in touched:
                    earlier = copy / name
                    earlier.write_bytes(originals[name].encode("utf-8"))
                    _clear_pyc(earlier)
                path = root / mistake.path
                try:
                    original = path.read_bytes().decode("utf-8", "replace")
                except OSError:
                    continue
                originals[mistake.path] = original
                modified = _apply(original, mistake)
                if mistake.path.endswith(".py"):
                    try:
                        compile(modified, mistake.path, "exec")
                    except SyntaxError:
                        continue  # the file does not compile: the mistake is thrown away
                target_path = copy / mistake.path
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_bytes(modified.encode("utf-8"))
                _clear_pyc(target_path)
                if mistake.path not in touched:
                    touched.append(mistake.path)
                ran += 1
                try:
                    results, _unsupported = proof._run_tests(
                        root, copy, unique, int(min(_ONE_RUN_S, max(1.0, remaining)))
                    )
                except subprocess.TimeoutExpired:
                    # An endless loop after the change: the limit killed it, and
                    # that counts as noticed.
                    noticed += 1
                    _stable._clean_between_runs(copy, shapes)
                    continue
                if not results:
                    # No runner was found: the tests did not run, so no mistake
                    # can claim to be noticed — and none later will either.
                    reason = "no test runner was found for the tests of the run"
                    _stable._clean_between_runs(copy, shapes)
                    break
                if all(state == "passed" for state in results.values()):
                    unnoticed.append(Unnoticed(mistake.path, mistake.line, mistake.description))
                else:
                    noticed += 1
                _stable._clean_between_runs(copy, shapes)
    except CopyError as exc:
        return Mistakes("not_checked", reason=exc.reason)
    except subprocess.TimeoutExpired:
        return Mistakes("not_checked", reason=f"the tests take over {int(_ONE_RUN_S)} seconds without a mistake")

    if not ran:
        return Mistakes("not_checked", reason=reason or "no mistake could be tried")
    status = "not_checked" if reason else "checked"
    return Mistakes(
        status,
        ran=ran,
        noticed=noticed,
        unnoticed=tuple(unnoticed),
        reason=reason,
        request=_request(unnoticed),
    )


def _request(unnoticed: Sequence[Unnoticed]) -> str:
    """The words of the step, or ``""`` when every mistake was noticed."""
    if not unnoticed:
        return ""
    listed = "\n".join(
        f"- {item.path}:{item.line}: {redact_secrets(item.description)} every test still passes"
        for item in unnoticed[:_MOST_ASKED]
    )
    return (
        "These lines of your change would pass every test unchanged:\n\n"
        f"{listed}\n\n"
        "For each one: add a test that notices it, or say in one sentence why it "
        "makes no difference."
    )


def _facts_key(orchestrator: Any, history: Sequence[Mapping[str, Any]]) -> str:
    """What the check read: the effort, the files of the run as they are now,
    and which tests ran green.  When any of it changes, the cached verdict is
    stale."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    digest = hashlib.sha256()
    digest.update(current_effort().name.encode("utf-8"))
    digest.update(repr((proof.run_facts(history)[0], _green_tests(history, root))).encode("utf-8", "replace"))
    for name, before in files_of_the_run(orchestrator):
        digest.update(name.encode("utf-8"))
        digest.update((before or "").encode("utf-8", "replace"))
        path = root / name
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def mistakes_step(
    orchestrator: Any, history: Sequence[Mapping[str, Any]], task: str = ""
) -> Optional[str]:
    """The ``mistakes`` step: computed once per run and per set of facts, cached
    on the orchestrator, and never raised — a finished run is not stopped over
    this."""
    step = getattr(orchestrator, "_step_snapshot_id", None)
    known = getattr(orchestrator, _CACHE, None)
    key = _facts_key(orchestrator, history)
    if isinstance(known, tuple) and len(known) == 3 and known[0] == step and known[1] == key:
        return known[2].request or None
    try:
        result = check_mistakes(
            orchestrator, history, task,
            cancel_event=getattr(orchestrator, "cancel_event", None),
        )
    except Exception as exc:  # never stop a finished run over this
        log_event(orchestrator, "quality_mistakes", status="error", reason=str(exc)[:200])
        result = Mistakes("not_checked", reason=str(exc)[:200])
    setattr(orchestrator, _CACHE, (step, key, result))
    log_event(
        orchestrator,
        "quality_mistakes",
        status=result.status,
        ran=result.ran,
        noticed=result.noticed,
    )
    return result.request or None


__all__ = ["Mistake", "Mistakes", "Unnoticed", "check_mistakes", "mistakes_step"]

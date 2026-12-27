"""Keep a run from starting the whole test suite of a large project (FA26-51).

"Run only the related tests" was an instruction, and the model did not always follow it:
in pytest-440 one whole suite took a quarter of the time.  Here such a command is refused
with the names of the related tests.  A small project, a task that asks for the whole
suite, and a command that the operator approved word for word are not affected.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

#: Up to this many test files the whole suite is usually quick.
_SMALL_PROJECT = 25
_MOST_FILES = 20_000
_MOST_NAMES = 8
_SKIP = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "target", "dist", "build", ".tox", ".nox"})
_TEST_FOLDERS = frozenset({"test", "tests", "testing", "__tests__", "spec", "specs"})
_CODE = frozenset({".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".go", ".rs", ".java", ".kt", ".cs", ".rb", ".php"})
_SUITE = r"\b(?:whole|full|entire|complete|all(?: of)?(?: the)?)\s+(?:[\w-]+\s+){0,2}(?:tests?|suites?)\b"
#: "Run all tests", "all tests must pass", but not "all tests should print the same".
_ASKED_FOR = re.compile(
    rf"\b(?:run|execute|rerun)\b[^.\n]{{0,40}}{_SUITE}|{_SUITE}[^.\n]{{0,40}}\b(?:pass|passes|passing|green|succeeds?|runs?)\b",
    re.IGNORECASE,
)
#: Pasted code and output is not a request.
_PASTED = re.compile(r"```.*?(?:```|\Z)|^\s*(?:#|//|>).*$", re.DOTALL | re.MULTILINE)
#: Options of pytest that take a value, which is no path.
_WITH_VALUE = frozenset({"-p", "-o", "-c", "-n", "-W", "-r", "--tb", "--rootdir", "--maxfail", "--durations", "--timeout"})
_NARROWS = re.compile(r"-k|-m|--(?:lf|last-failed|collect-only|co|version|help|fixtures)(?:=.*)?$|-h$")


def _pytest_is_whole(arguments: Sequence[str], workdir: Path) -> bool:
    targets: List[str] = []
    skip = False
    for argument in arguments:
        if skip:
            skip = False
        elif argument.startswith("-"):
            if _NARROWS.match(argument):
                return False
            skip = argument in _WITH_VALUE
        else:
            targets.append(argument)
    if not targets:
        return True
    root = workdir.resolve()
    tops = {root} | {root / name for name in _TEST_FOLDERS}
    return any("::" not in t and (root / t).resolve() in tops for t in targets)


def _segment_is_whole(words: Sequence[str], workdir: Path) -> bool:
    words = list(words)
    while words and re.match(r"^\w+=", words[0]):
        words.pop(0)
    if not words:
        return False
    program = re.sub(r"\.(exe|cmd|bat)$", "", words[0].replace("\\", "/").rsplit("/", 1)[-1].lower())
    rest = words[1:]
    if program in ("uv", "poetry", "pipenv", "hatch") and rest[:1] == ["run"]:
        return _segment_is_whole(rest[1:], workdir)
    if re.fullmatch(r"python[\d.]*|py", program):
        if "-m" in rest and rest.index("-m") + 1 < len(rest) and rest[rest.index("-m") + 1] == "pytest":
            return _pytest_is_whole(rest[rest.index("-m") + 2 :], workdir)
        return False
    if program in ("pytest", "py.test"):
        return _pytest_is_whole(rest, workdir)
    plain = [w for w in rest if not w.startswith("-")]
    if program in ("npm", "pnpm", "yarn", "bun"):
        script = plain[1:] if plain[:1] == ["run"] else plain
        return script == ["test"] and "--" not in rest
    if program == "go":
        return plain[:1] == ["test"] and any(w in ("./...", "...") for w in plain) and "-run" not in rest
    if program == "cargo":
        return plain == ["test"] and not any(w in ("-p", "--package", "--test", "--lib") for w in rest)
    if program in ("tox", "nox", "phpunit", "rspec", "ctest"):
        return not plain
    return program in ("make", "dotnet", "mvn", "gradle", "gradlew") and plain == ["test"] and "--filter" not in rest


def is_whole_suite(command: str, workdir: Path) -> bool:
    from src.tools.bash_security import split_shell_segments

    try:
        segments, _operators = split_shell_segments(command)
    except ValueError:
        return False
    return any(_segment_is_whole(segment, workdir) for segment in segments)


def _test_files(workdir: Path) -> List[str]:
    found: List[str] = []
    seen = 0
    for current, folders, files in os.walk(workdir):
        folders[:] = sorted(f for f in folders if f not in _SKIP and not f.startswith("."))
        relative = Path(current).relative_to(workdir)
        inside = any(part.lower() in _TEST_FOLDERS for part in relative.parts)
        for name in sorted(files):
            seen += 1
            stem, suffix = os.path.splitext(name)
            named = bool(re.search(r"^test_|_test$|\.(test|spec)$|Tests?$", stem))
            if suffix in _CODE and (named or inside) and stem not in ("__init__", "conftest"):
                found.append((relative / name).as_posix())
        if seen > _MOST_FILES:
            break
    return found


def _related(tests: Sequence[str], changed: Sequence[str]) -> List[str]:
    stems = {re.sub(r"^_+", "", Path(name).stem).lower() for name in changed} - {"", "init__", "index", "main"}
    found = [test for test in tests if any(stem in Path(test).stem.lower() for stem in stems)]
    exact = [test for test in found if re.sub(r"^test_|_test$", "", Path(test).stem.lower()) in stems]
    return [*exact, *(test for test in found if test not in exact)][:_MOST_NAMES]


def tests_named_like(changed: Iterable[str], workdir: Path) -> List[Path]:
    """Python test files in any folder that are named after a changed module."""
    stems = {Path(str(name)).stem for name in changed if str(name).endswith(".py")} - {"", "__init__", "conftest"}
    if not stems:
        return []
    found = [Path(t) for t in _test_files(workdir) if t.endswith(".py")]
    named = [workdir / t for t in found if re.sub(r"^test_|_test$", "", t.stem) in stems]
    return [t for t in named if re.search(r"^\s*(?:async )?def test", t.read_text(encoding="utf-8", errors="replace"), re.M)][:_MOST_NAMES]


def refuse_whole_suite(orchestrator: Any, name: str, arguments: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The error for a command that runs everything; ``None`` lets the call go on."""
    task = getattr(orchestrator, "_task_of_run", None)
    if not isinstance(task, str) or not getattr(orchestrator, "_step_snapshot_id", None) or _ASKED_FOR.search(_PASTED.sub("", task)):
        return None
    from src.core import config_loader
    from src.core.orchestration.graph.untried_conditions import files_of_the_run, is_source
    from src.tools.command_approval import canonicalize_shell_command, get_autonomous_approve_commands

    root = Path(str(getattr(orchestrator, "working_dir", None) or "."))
    command = str(arguments.get("command") or arguments.get("cmd") or "")
    if name == "run_tests":
        if any(arguments.get(key) for key in ("test_files", "use_last_failed", "changed_files")):
            return None
    elif name != "bash" or not is_whole_suite(command, root):
        return None
    if config_loader.get("quality_steps", True) is False:
        return None
    try:
        if command and canonicalize_shell_command(command) in get_autonomous_approve_commands():
            return None
    except ValueError:
        pass
    debt = getattr(orchestrator, "_validation_debt_tracker", None)
    if debt is not None and any(is_whole_suite(str(open_), root) for open_ in debt.unpaid_debt()):
        return None  # a whole suite that failed before is only settled by the same command
    tests = _test_files(root)
    if len(tests) <= _SMALL_PROJECT:
        return None
    related = _related(tests, [path for path, _before in files_of_the_run(orchestrator) if is_source(path)])
    hint = f" Related to your change: {', '.join(related)}." if related else ""
    return {
        "ok": False,
        "error": (
            f"This would run the whole suite ({len(tests)} test files), which takes too long here. "
            f"Run only the test files for the code that you changed or want to change.{hint}"
        ),
    }


__all__ = ["is_whole_suite", "refuse_whole_suite", "tests_named_like"]

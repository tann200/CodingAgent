"""Q1: a new test has to fail without the change.

A test that passes with the old code proves nothing.  When a run changed
source files and added or changed tests, and the related tests pass, this
module copies the project into a temporary folder and keeps the tests.
The new and changed tests run there twice (R1): first with the change,
where they have to pass — a test that fails with the change itself is not
checked, and the reason says so — and then with the source files put back
the way they were before the run.  At least one has to fail on the old
code; when all pass, the step ``proof`` says which tests passed without
the change and asks for one that does not.

The real project is never touched, also not for a second: the copy lives
in a temporary folder and is removed when the check ends, however it ends.
``.git``, ``node_modules``, ``bin``, ``obj`` and ``target`` are left out of
the copy, and ``node_modules`` is linked into it so the tests find their
packages (a junction on Windows, where a symlink needs rights).  A project
of more than 2,000 files or 200 MB is not checked, and that is said.  A
project with its own environment (``.venv`` or ``venv``) runs its own
tests with the interpreter of that environment, when it has pytest (R1).
A test that cannot be compiled or imported without the change counts as
failed.  The time limit is the one of the related tests.

Commands run through the same permission and sandbox path as the checks
after a run (``run_required_check`` and ``run_pack_checks`` do): the
``_run_subprocess`` of the verification tools, never a raw shell.

Standalone of any model.  What it cannot tell — a change that is a pure
deletion, or a runner the machine does not have — is recorded in the run
log and the test notes for the user, not asked of the model (R1) and not
hidden.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.orchestration.graph.untried_conditions import (
    files_of_the_run,
    is_scratch,
    is_source,
    is_test,
)
from src.core.orchestration.run_log import log_event
from src.tools.windows_programs import trusted_program

#: Directories a copy leaves out: the repository, packages (linked instead),
#: build outputs and caches of every kind.
_SKIP = (
    ".git", "node_modules", "bin", "obj", "target", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv", "dist",
    ".tox", ".nox", "coverage", ".next", ".nuxt", ".cache", "*.egg-info",
)
_MAX_FILES = 2000
_MAX_BYTES = 200 * 1024 * 1024
#: The limit when the run named none: the default of a test command here.
_DEFAULT_TIMEOUT_S = 300
_TIMEOUT_CAP_S = 600
#: The most test files one proof runs.
_MOST_FILES = 12

_EDITS = frozenset({"write_file", "edit_file", "edit_file_atomic", "apply_patch", "create_file", "lsp_rename"})
_SHELLS = frozenset({"bash", "run_bash", "execute_bash", "run_command", "execute_command"})
_TEST_RUN = re.compile(
    r"\bpytest\b|\bunittest\b|\bjest\b|\bvitest\b|\bmocha\b|\bjasmine\b|\brspec\b|\bphpunit\b|\bctest\b"
    r"|\bdotnet test\b|\bgo test\b|\bcargo test\b|\bnode --test\b|\bnpm (?:run )?test\b"
    r"|\bmvn test\b|\bgradle test\b",
    re.IGNORECASE,
)

_PY_SUFFIXES = (".py",)
_JS_SUFFIXES = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
_CS_SUFFIXES = (".cs",)
_JAVA_SUFFIXES = (".java",)
_GO_SUFFIXES = (".go",)
_RUST_SUFFIXES = (".rs",)


@dataclass(frozen=True)
class Target:
    """What the proof puts back and what it runs.

    ``restore``: ``(name, text before the run)`` of every source file the
    change altered or deleted; ``removed``: source files the change added,
    deleted in the copy; ``tests``: the new and changed tests to run.
    """

    restore: List[Tuple[str, str]] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    tests: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class Result:
    """The verdict of one proof.

    ``proved``: at least one test fails without the change — the tests are
    real.  ``proved_nothing``: all pass with the old code.  ``too_big``,
    ``no_runner``, ``not_checked``, ``error``: not checked, and the reason
    says so; none of them is a request — the model cannot repair them, so
    they go to the run log and the test notes (R1).  ``nothing_to_prove``
    and ``not_ready``: the step stays silent.
    """

    status: str
    passed: Tuple[str, ...] = ()
    failed: Tuple[str, ...] = ()
    reason: str = ""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def proof_target(orchestrator: Any) -> Optional[Target]:
    """What a proof would run for this run, or ``None`` when there is
    nothing to prove: a task that only adds tests, renames or changes text
    has nothing to prove.

    A rename shows as a deleted file and a new file with the same content;
    the pair is put back and is not a change.
    """
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    changed: List[Tuple[str, str]] = []
    new: List[str] = []
    deleted: List[Tuple[str, str]] = []
    tests: List[str] = []
    for name, before in files_of_the_run(orchestrator):
        path = root / name
        exists = path.is_file()
        after = _read(path) if exists else None
        if is_test(name) and not is_scratch(name):
            if exists and (before is None or after != before):
                tests.append(name)
            continue
        if not is_source(name):
            continue
        if before is None:
            if exists:
                new.append(name)
        elif exists:
            if after != before:
                changed.append((name, before))
        else:
            deleted.append((name, before))
    # A renamed file is not a change: the new text equals the old one.  The
    # pair goes back as it was — the old name restored, the new one removed —
    # and a run of only such pairs has nothing to prove.
    rename_of = {}
    for name in new:
        content = _read(root / name)
        match = next((pair for pair in deleted if pair[1] == content), None)
        if match is not None:
            rename_of[name] = match
    renamed = [name for name in new if name in rename_of]
    new_sources = [name for name in new if name not in rename_of]
    lost = [pair for pair in deleted if pair not in rename_of.values()]
    if not (changed or new_sources or lost) or not tests:
        return None
    return Target(
        restore=changed + [rename_of[name] for name in renamed] + lost,
        removed=new_sources + renamed,
        tests=tests[:_MOST_FILES],
    )


# ---------------------------------------------------------------- the facts of the run


def _pairs(history: Sequence[Mapping[str, Any]]) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
    """``(tool, arguments, reply)`` of each finished call, the pattern of quality_steps."""
    asked: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    calls: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []
    for message in history:
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except (TypeError, ValueError):
                arguments = {}
            asked[str(call.get("id"))] = (
                str(function.get("name") or ""),
                arguments if isinstance(arguments, dict) else {},
            )
        if message.get("role") == "tool":
            name, arguments = asked.get(str(message.get("tool_call_id")), (str(message.get("name") or ""), {}))
            try:
                reply = json.loads(str(message.get("content") or ""))
            except ValueError:
                reply = {}
            calls.append((name, arguments, reply if isinstance(reply, dict) else {}))
    return calls


def _succeeded(name: str, reply: Mapping[str, Any]) -> bool:
    if reply.get("ok") is False:
        return False
    inner = reply.get("result")
    result: Mapping[str, Any] = inner if isinstance(inner, Mapping) else reply
    if name in ("run_tests", "run_js_tests"):
        return result.get("status") in ("ok", "passed", "success")
    return False


def run_facts(history: Sequence[Mapping[str, Any]]) -> Tuple[bool, int]:
    """``(tests passed after the last edit, the limit of the related tests)``.

    A test command that ran successfully after the last edit is the fact the
    proof stands on; a ``timeout_secs`` it named is the limit the proof uses.
    """
    green = False
    limit = 0
    for name, arguments, reply in _pairs(history):
        command = ""
        if name in _EDITS:
            if reply.get("ok") is not False:
                green = False
            continue
        if name in _SHELLS:
            command = str(arguments.get("command") or "")
            ok = reply.get("result", reply).get("returncode") == 0 if isinstance(reply.get("result", reply), Mapping) else False
            if not (ok and _TEST_RUN.search(command)):
                continue
            seconds = arguments.get("timeout_secs")
            if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and 0 < seconds <= 3600:
                limit = int(seconds)
            green = True
        elif _succeeded(name, reply):
            green = True
    return green, max(10, min(limit or _DEFAULT_TIMEOUT_S, _TIMEOUT_CAP_S))


# ---------------------------------------------------------------- the copy


def _tree_size(root: Path) -> Tuple[int, int]:
    """``(files, bytes)`` of what a copy would hold."""
    files = size = 0
    for current, folders, names in os.walk(root):
        folders[:] = [
            name for name in folders
            if name not in _SKIP and not name.startswith(".git") and not name.endswith(".egg-info")
        ]
        for name in names:
            if name in _SKIP:
                continue
            path = Path(current) / name
            try:
                if path.is_symlink():
                    continue
                size += path.stat().st_size
            except OSError:
                continue
            files += 1
    return files, size


def _link(source: Path, link: Path) -> None:
    """A directory link into the copy: a symlink where allowed, a junction
    on Windows, which needs no rights."""
    try:
        link.symlink_to(source, target_is_directory=True)
        return
    except OSError:
        if os.name != "nt":
            return
    _junction(source, link)


def _junction(source: Path, link: Path) -> None:
    """Not through ``cmd /c mklink``: a "&" in the name of a folder would be a command there."""
    import _winapi

    try:
        _winapi.CreateJunction(str(source), str(link))  # type: ignore[attr-defined,unused-ignore]
    except OSError:
        return


def _restore(copy: Path, target: Target) -> None:
    """Put the source files back the way they were; remove the new ones.
    A link in the copy can lead out of it, back into the real project."""
    inside = copy.resolve()
    for name, _before in target.restore:
        path = copy / name
        if path.is_symlink() or not path.resolve().is_relative_to(inside):
            raise _DidNotRun(f"{name} is a link that leads out of the copy")
    for name, before in target.restore:
        path = copy / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(before, encoding="utf-8")
        # Same size, same second: Python would run the bytecode of the first run again.
        for stale in (path.parent / "__pycache__").glob(f"{path.stem}.*.pyc"):
            stale.unlink(missing_ok=True)
    for name in target.removed:
        path = copy / name
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            continue


# ---------------------------------------------------------------- the runners


def _project_python(root: Path) -> Optional[str]:
    """The interpreter of the project's own environment, when it has one (R1).

    ``.venv`` or ``venv`` with a python file; ``None`` when the project has
    no environment of its own.  The copy leaves the environment out, so
    this is the real project's interpreter, used for its own tests only.
    """
    for folder in (".venv", "venv"):
        for relative in (("Scripts", "python.exe"), ("Scripts", "python"), ("bin", "python")):
            candidate = root.joinpath(folder, *relative)
            try:
                if candidate.is_file():
                    return str(candidate)
            except OSError:
                continue
    return None


def _has_pytest(interpreter: str, cwd: Path) -> bool:
    """Whether *interpreter* can import pytest; a broken probe is a no.
    The interpreter is a file of the project, so it starts in the sandbox only."""
    try:
        code, _output = _run([interpreter, "-c", "import pytest"], cwd, 60)
    except (RuntimeError, subprocess.TimeoutExpired):
        return False
    return code == 0


def _python_runner(root: Path, copy: Path) -> Optional[List[str]]:
    """``[interpreter, -m, pytest, ...]``: the project's own environment
    when it has one and it has pytest, else the interpreter of the harness
    (R1).  ``None`` when neither can import pytest."""
    own = _project_python(root)
    if own is not None and _has_pytest(own, copy):
        return [own, "-m", "pytest", "-p", "no:cacheprovider", "-q", "--tb=line"]
    try:
        if importlib.util.find_spec("pytest") is None:
            return None
    except (ImportError, ValueError):
        return None
    return [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "--tb=line"]


def _js_runner(root: Path, files: Sequence[str]) -> Optional[List[str]]:
    """The project's own test script names a runner, as ``run_js_tests``
    reads it; else ``node --test`` for tests that use ``node:test``."""
    scripts: Any = None
    try:
        data = json.loads(_read(root / "package.json") or "{}")
        scripts = data.get("scripts") if isinstance(data, dict) else None
    except ValueError:
        scripts = None
    named: List[str] = []
    if isinstance(scripts, dict):
        script = str(scripts.get("test") or "")
        named = [
            word for part in re.split(r"&&|\|\||[;|&]", script) for word in part.split()[:3]
            if word in ("vitest", "jest", "mocha", "jasmine")
        ][:1]
    if shutil.which("npx"):
        for runner in [*named, "jest", "vitest", "mocha"]:
            if (root / "node_modules" / runner).is_dir():
                base = ["npx", "--no-install", runner]
                if runner == "vitest":
                    base.append("run")
                return base
    if shutil.which("node") and _node_is_modern():
        if any("node:test" in _read(root / name) for name in files):
            return ["node", "--test"]
    return None


def _node_is_modern() -> bool:
    """``node --test`` exists from node 18 on; an older node would turn a
    version error into a false failure of the proof."""
    try:
        proc = subprocess.run(  # noqa: S603 -- fixed argv, never a shell
            [trusted_program("node"), "--version"],  # never a node.exe of the project
            capture_output=True, text=True, timeout=15, check=False,
        )
        return int(proc.stdout.strip().lstrip("v").split(".")[0]) >= 18
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return False


def _csharp_runner(root: Path, files: Sequence[str]) -> Optional[Tuple[List[str], Path]]:
    """``(command, project folder under the root)``: ``dotnet test`` with a
    filter over the classes of the changed tests, or ``dotnet run`` for a
    console project.  The folder is relative so the copy, not the real
    project, is what the command builds."""
    if shutil.which("dotnet") is None:
        return None
    projects = [project for project in root.rglob("*.csproj") if project.is_file()][:20]
    if not projects:
        return None
    test_projects = [project for project in projects if "Microsoft.NET.Test.Sdk" in _read(project)]
    project = (test_projects or projects)[0]
    if not test_projects:
        return ["dotnet", "run"], project.parent.relative_to(root)
    classes = set()
    for name in files:
        classes.update(re.findall(r"\bclass\s+(\w+)", _read(root / name)))
    command = ["dotnet", "test"]
    if classes:
        command += ["--filter", "|".join(f"FullyQualifiedName~{c}" for c in sorted(classes)[:20])]
    return command, project.parent.relative_to(root)


def _java_runner(root: Path, files: Sequence[str]) -> Optional[Tuple[List[str], Path]]:
    """``(command, folder under the root)``: Maven when the project has a
    ``pom.xml`` and ``mvn``, else Gradle when it has the wrapper or
    ``gradle`` (R1).  The test classes name the filter; the copy, not the
    real project, is what the command builds."""
    classes = sorted({Path(name).stem for name in files})[:20]
    if (root / "pom.xml").is_file() and shutil.which("mvn"):
        return ["mvn", "-q", "test", f"-Dtest={','.join(classes)}"], Path(".")
    wrapper = root / ("gradlew.bat" if os.name == "nt" else "gradlew")
    filters = [arg for name in classes for arg in ("--tests", name)]
    if wrapper.is_file():
        base = ["cmd", "/c", str(wrapper)] if os.name == "nt" else [str(wrapper)]
        return [*base, "test", *filters], Path(".")
    if shutil.which("gradle"):
        return ["gradle", "test", *filters], Path(".")
    return None


def _go_runner(root: Path, files: Sequence[str]) -> Optional[Tuple[List[str], Path]]:
    """``(command, folder under the root)``: ``go test`` over the folders of
    the changed tests; Go tests are packages, so a run answers for every
    test file of its folder (R1).  ``None`` when there is no ``go``."""
    if shutil.which("go") is None:
        return None
    folders = sorted({str(Path(name).parent) for name in files})
    targets = ["." if folder == "." else "./" + folder.replace(os.sep, "/") + "/..." for folder in folders]
    return ["go", "test", *targets], Path(".")


def _cargo_runner(root: Path, files: Sequence[str]) -> Optional[Tuple[List[str], Path]]:
    """``(command, folder under the root)``: ``cargo test`` — ``--test`` for
    a file of the crate's ``tests`` folder, a name filter for the rest (R1).
    ``None`` when there is no ``cargo``."""
    if shutil.which("cargo") is None:
        return None
    first = Path(files[0])
    if first.parent.name == "tests":
        crate = first.parent.parent  # "." for a test at the crate root
        return ["cargo", "test", "--test", first.stem], crate
    return ["cargo", "test", first.stem], Path(".")


def _run(cmd: List[str], cwd: Path, timeout: int) -> Tuple[Optional[int], str]:
    """``(return code, output)`` through the sandbox path of the checks
    after a run; the code is ``None`` when the command could not start."""
    from src.tools.verification_tools import _run_subprocess

    try:
        proc = _run_subprocess(
            cmd, cwd=str(cwd), capture_output=True, text=True, check=False, timeout=timeout
        )
    except OSError:
        return None, ""
    output = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    return int(proc.returncode), output


class _DidNotRun(Exception):
    """The test command ran but no test did: a restore or setup failure,
    not a test result, so it must not pass for proof."""


def _run_group(root: Path, copy: Path, files: List[str], timeout: int) -> Dict[str, str]:
    """Run one language group; ``{test file: passed|failed}``."""
    suffixes = Path(files[0]).suffix.lower()
    results: Dict[str, str] = {}
    if suffixes in _PY_SUFFIXES:
        runner = _python_runner(root, copy)
        if runner is None:
            return results
        for name in files:
            code, _output = _run([*runner, name], copy, timeout)
            if code is not None:
                # 5: an empty file collected nothing; it proves nothing too.
                results[name] = "passed" if code in (0, 5) else "failed"
        return results
    if suffixes in _JS_SUFFIXES:
        runner = _js_runner(root, files)
        if runner is None:
            return results
        for name in files:
            code, _output = _run([*runner, "--", name], copy, timeout)
            if code is not None:
                results[name] = "passed" if code == 0 else "failed"
        return results
    # Java, Go and Rust (R1): Maven, Gradle, ``go test`` and ``cargo test``.
    # A run answers for the files it covers — a package or a project, as the
    # build tool decides — and every file of it takes that result.
    if suffixes in _JAVA_SUFFIXES or suffixes in _GO_SUFFIXES:
        found = _java_runner(root, files) if suffixes in _JAVA_SUFFIXES else _go_runner(root, files)
        if found is None:
            return results
        command, relative = found
        code, _output = _run(command, copy / relative, timeout)
        if code is None:
            return results
        for name in files:
            results[name] = "passed" if code == 0 else "failed"
        return results
    if suffixes in _RUST_SUFFIXES:
        for name in files:
            found = _cargo_runner(root, [name])
            if found is None:
                return results
            command, relative = found
            code, _output = _run(command, copy / relative, timeout)
            if code is not None:
                results[name] = "passed" if code == 0 else "failed"
        return results
    # C# runs once for the project, through a filter over the changed classes.
    # A failing build or a failed restore is a result; a command that never
    # reached the tests (no packages, no SDK) is not, and says so.
    found = _csharp_runner(root, files)
    if found is None:
        return results
    command, relative = found
    code, output = _run(command, copy / relative, timeout)
    if code is None:
        return results
    reached_tests = ("Passed!" in output or "Failed!" in output
                     or "error CS" in output or "Build FAILED" in output)
    if not reached_tests:
        raise _DidNotRun("dotnet test did not reach the tests (restore or setup failed)")
    for name in files:
        results[name] = "passed" if code == 0 else "failed"
    return results


def _run_tests(root: Path, copy: Path, tests: List[str], timeout: int) -> Tuple[Dict[str, str], List[str]]:
    """``(results, unsupported test files)``; a timeout leaves the group."""
    groups: Dict[str, List[str]] = {}
    unsupported: List[str] = []
    for name in tests:
        suffix = Path(name).suffix.lower()
        if suffix in _PY_SUFFIXES:
            key = "py"
        elif suffix in _JS_SUFFIXES:
            key = "js"
        elif suffix in _CS_SUFFIXES:
            key = "cs"
        elif suffix in _JAVA_SUFFIXES:
            key = "java"
        elif suffix in _GO_SUFFIXES:
            key = "go"
        elif suffix in _RUST_SUFFIXES:
            key = "rust"
        else:
            unsupported.append(name)
            continue
        groups.setdefault(key, []).append(name)
    results: Dict[str, str] = {}
    for files in groups.values():
        try:
            results.update(_run_group(root, copy, files, timeout))
        except subprocess.TimeoutExpired:
            raise
    return results, unsupported


# ---------------------------------------------------------------- the proof


def prove(orchestrator: Any, timeout: int = _DEFAULT_TIMEOUT_S) -> Result:
    """The whole proof: target, copy, run with the change, put back, run
    again, verdict (R1).  The real project is only read; the copy is removed
    however this ends."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    target = proof_target(orchestrator)
    if target is None:
        return Result("nothing_to_prove")
    files, size = _tree_size(root)
    if files > _MAX_FILES or size > _MAX_BYTES:
        return Result(
            "too_big",
            reason=f"{files} files and {size // (1024 * 1024)} MB, over the limit of "
            f"{_MAX_FILES} files or {_MAX_BYTES // (1024 * 1024)} MB",
        )
    temp = Path(tempfile.mkdtemp(prefix="codingagent-proof-"))
    try:
        copy = temp / "project"
        try:
            shutil.copytree(root, copy, ignore=shutil.ignore_patterns(*_SKIP), symlinks=True)
        except (OSError, shutil.Error) as exc:
            return Result("error", reason=f"the copy failed: {exc}")
        packages = root / "node_modules"
        if packages.is_dir():
            _link(packages, copy / "node_modules")
        # The same tests run with the change first: they have to pass there.
        # A test that fails with the change itself is not checked — its
        # failure proves nothing about the old code.
        try:
            results, unsupported = _run_tests(root, copy, target.tests, timeout)
        except subprocess.TimeoutExpired:
            return Result("error", reason=f"the proof run did not finish within {timeout}s")
        except _DidNotRun as exc:
            return Result("no_runner", reason=str(exc))
        if results:
            failed_first = sorted(name for name, state in results.items() if state == "failed")
            if failed_first:
                more = f" (and {len(failed_first) - _MOST_FILES} more)" if len(failed_first) > _MOST_FILES else ""
                return Result(
                    "not_checked",
                    reason="the tests do not pass with the change itself: "
                    + ", ".join(failed_first[:_MOST_FILES])
                    + more,
                )
            # Only now the old source goes back, and the tests run again.
            try:
                _restore(copy, target)
                results, unsupported = _run_tests(root, copy, target.tests, timeout)
            except subprocess.TimeoutExpired:
                return Result("error", reason=f"the proof run did not finish within {timeout}s")
            except _DidNotRun as exc:
                return Result("no_runner", reason=str(exc))
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    passed = tuple(sorted(name for name, state in results.items() if state == "passed"))
    failed = tuple(sorted(name for name, state in results.items() if state == "failed"))
    missing = [name for name in target.tests if name not in results]
    if not results:
        return Result(
            "no_runner",
            reason=f"no test runner was found for {', '.join(missing[:_MOST_FILES])}"
            + (f" (and {len(missing) - _MOST_FILES} more)" if len(missing) > _MOST_FILES else ""),
        )
    reason = ""
    if unsupported:
        reason = f"no runner knows {', '.join(unsupported[:5])}"
    if failed:
        return Result("proved", passed=passed, failed=failed, reason=reason)
    return Result("proved_nothing", passed=passed, reason=reason)


def proof_request(result: Result) -> Optional[str]:
    """The words of the step, or ``None`` when the proof is silent.

    Only ``proved_nothing`` is a request: the model can add a test that
    fails on the old code.  ``too_big``, ``no_runner``, ``not_checked`` and
    ``error`` are not repairable by a request — they go to the run log and
    the test notes for the user (R1).
    """
    if result.status == "proved_nothing":
        listed = "\n".join(f"  - {name}" for name in result.passed[:10])
        more = f"\n\n(and {len(result.passed) - 10} more)" if len(result.passed) > 10 else ""
        note = f"\n\n{result.reason}." if result.reason else ""
        return (
            f"These tests came with your change, and every one of them passes with the change put back:\n\n"
            f"{listed}{more}{note}\n\n"
            "They prove nothing: the old code passes them too.  Add a test, or an assertion that fails "
            "on the old code — one for the behaviour your change added — and run it.  If the change "
            "removed code and nothing new can fail on it, say that in one sentence instead."
        )
    return None


_CACHE = "_quality_proof_result"


def _facts_key(orchestrator: Any) -> Optional[Tuple[Tuple[str, ...], str]]:
    """What one proof read: the tests and the sources around them.  When the
    model changes any of it, the cached verdict is stale and must not stand."""
    import hashlib

    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    target = proof_target(orchestrator)
    if target is None:
        return None
    digest = hashlib.sha256()
    for name, before in target.restore:
        digest.update(name.encode("utf-8"))
        digest.update(before.encode("utf-8", "replace"))
    for name in target.removed:
        digest.update(_read(root / name).encode("utf-8", "replace"))
    for name in target.tests:
        digest.update(name.encode("utf-8"))
        digest.update(_read(root / name).encode("utf-8", "replace"))
    return (tuple(target.tests), digest.hexdigest())


def proof_step(orchestrator: Any, history: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The ``proof`` step: computed once per run and per set of facts, cached
    on the orchestrator, and never raised — a finished run is not stopped
    over this."""
    step = getattr(orchestrator, "_step_snapshot_id", None)
    known = getattr(orchestrator, _CACHE, None)
    key = _facts_key(orchestrator)
    if isinstance(known, tuple) and known[0] == step and len(known) == 3 and known[1] == key:
        return proof_request(known[2])
    try:
        if key is None:
            result = Result("nothing_to_prove")
        else:
            green, timeout = run_facts(history)
            if not green:
                result = Result("not_ready")
            else:
                result = prove(orchestrator, timeout)
                log_event(
                    orchestrator,
                    "quality_proof",
                    status=result.status,
                    passed=len(result.passed),
                    failed=len(result.failed),
                    reason=result.reason[:200],
                )
    except Exception as exc:  # never stop a finished run over this
        log_event(orchestrator, "quality_proof", status="error", reason=str(exc)[:200])
        result = Result("error", reason=str(exc)[:200])
    setattr(orchestrator, _CACHE, (step, key, result))
    return proof_request(result)


__all__ = [
    "Result",
    "Target",
    "proof_request",
    "proof_step",
    "proof_target",
    "prove",
    "run_facts",
]

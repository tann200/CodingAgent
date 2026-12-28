"""Expand trusted pack manifests into required-check argv, never shell text."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
import time
from collections.abc import Callable, Iterable
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from src.core.orchestration import whole_suite
from src.core.orchestration.deferred_init import is_trusted
from src.core.orchestration.run_log import log_event
from src.core.packs.detect import _start, packs_for
from src.core.packs.pack_file import Check, Pack, _PLACEHOLDER, user_settings
from src.core.security.redaction import redact_secrets
from src.tools._verification_formatters import run_required_check
from src.tools import sandbox
from src.tools.windows_programs import trusted_program, windows_program


def _program(name: str, root: Path) -> str | None:
    programs = user_settings(root).get("programs")
    configured = programs.get(name) if isinstance(programs, dict) else None
    value = configured or os.environ.get(f"{name.upper()}_BIN")
    if not value:
        # A sandbox may resolve a tool by its bare name in its own namespace.
        if Path(name).name == name and sandbox.sandbox_enforces_fs_and_network():
            resolved = shutil.which(name)
            if resolved is None or resolved == name:
                return resolved
        value = trusted_program(name)
    if not isinstance(value, str) or not Path(value).is_absolute():
        return None
    path = Path(value)
    if path.is_relative_to(root) or path.resolve().is_relative_to(root) or not path.is_file():
        return None
    return str(path)


def _skip(reason: str) -> dict[str, Any]:
    return dict(status="skipped", unchecked=True, reason=reason)


# NuGet had no network or, in a sandbox, no place for its lock: the code was never looked at.
_NOT_FETCHED = re.compile(r"\bNU1301\b|Unable to load the service index|NuGet-Migrations")


# A script of a pack ends with this when it could check nothing.
_NOT_CHECKED = 77


def _project_file(pack: Pack, project: Path) -> str | None:
    """The file that made the pack fit; its first pattern with exactly one file decides."""
    names = [path.name for path in project.iterdir() if path.is_file()]
    for pattern in pack.detect:
        found = [name for name in names if fnmatch(name, pattern)]
        if len(found) == 1:
            return str(project / found[0])
    return None


def _concerns(pack: Pack, files: list[str]) -> bool:
    """Whether a changed file is source or project file of the pack; a tool script beside it is not."""
    return not pack.sources or any(
        name.endswith(pack.sources) or any(fnmatch(Path(name).name, pattern) for pattern in pack.detect) for name in files)


def _related(project: Path, files: list[str]) -> list[str]:
    named = [p.relative_to(project).as_posix() for p in whole_suite.tests_named_like(files, project)]
    others = whole_suite._related(whole_suite._test_files(project), files)
    return [p for p in dict.fromkeys(named + others) if _start(project, project / p) is not None]


def _run(root: Path, project: Path, pack: Pack, check: Check, files: list[str], small: bool) -> dict[str, Any]:
    from src.core.orchestration.graph.nodes.verification_helpers import changed_crates, changed_go_packages

    # The {python} placeholder names the interpreter this process runs on: it is
    # always there, so a check that starts with it never waits for a toolchain.
    program = sys.executable if check.needs == "{python}" else _program(check.needs, root)
    if not program:
        return {**_skip(f"{check.needs} is not installed"), "error": "missing_toolchain"}
    values = {"{project}": str(project), "{pack}": str(pack.folder), "{needs}": program, "{python}": sys.executable}
    if any("{project_file}" in arg for arg in check.command):
        file = _project_file(pack, project)
        if file is None:
            return _skip("it is not clear which project file to use")
        values["{project_file}"] = file
    argv: list[str] = []
    for arg in check.command:
        if arg == "{changed}":
            argv.extend(files)
        elif arg == "{go_packages}":
            argv.extend(changed_go_packages(files if small else [], project) or ["./..."])
        elif arg == "{crates}":
            for crate in changed_crates(files if small else [], project):
                argv.extend(["-p", crate])
        elif arg == "{related_tests}":
            tests = _related(project, files)
            if check.needs == "dotnet" and argv[-1:] == ["--filter"]:
                # VSTest consumes one expression, not a list of source paths.
                names = [Path(p).stem for p in tests if p.endswith(".cs") and re.fullmatch(r"\w+", Path(p).stem)]
                tests = ["|".join(f"FullyQualifiedName~{name}" for name in names)] if names else []
            if not tests:
                return _skip("no related tests")
            argv.extend(tests)
        else:
            argv.append(_PLACEHOLDER.sub(lambda m: values[m.group()], arg))
    if argv[0] == check.needs:
        argv[0] = program
    elif argv[0] not in (program, sys.executable):
        executable = _program(argv[0], root)
        if not executable:
            return _skip(f"{argv[0]} is not installed")
        argv[0] = executable
    if os.name == "nt":
        windows_program(argv)
    result = run_required_check(project, argv, timeout=check.timeout_s)
    if result["status"] == "fail" and result.get("returncode") == _NOT_CHECKED and "{pack}" in "".join(check.command):
        lines = str(result.get("output") or "").strip().splitlines()
        return _skip(lines[-1][:200] if lines else "the script of the pack could not check it")
    if result["status"] == "fail" and _NOT_FETCHED.search(str(result.get("output") or "")):
        return {**_skip("the packages of the project could not be fetched here"), "output": result["output"]}
    if project != root:
        # A check in a nested project cannot settle a root command.
        result.pop("command", None)
    elif check.command[0] == check.needs and Path(program).stem == check.needs:
        result["command"] = shlex.join([check.needs, *argv[1:]])
    return result


def run_pack_checks(orchestrator: Any, workdir: Path, changed: Iterable[str | Path], small: bool,
                    cancelled: Callable[[], bool], *, final: bool = True) -> dict[str, dict[str, Any]]:
    root, given = Path(workdir).resolve(), Path(os.path.abspath(workdir))
    paths = [root / (path.relative_to(given) if path.is_relative_to(given) else path) for path in map(Path, changed)]
    results: dict[str, dict[str, Any]] = {}
    for pack, project in packs_for(root, paths):
        files = [p.relative_to(project).as_posix() for p in paths if _start(project, p) is not None]
        if paths and not _concerns(pack, files):
            continue
        for check in pack.checks:
            if cancelled():
                return results
            if not final and check.when != "always":
                continue
            key = f"custom_cmd_{pack.name}_{check.name}"
            if key in results:
                # A repeated name must not land on a key another check already holds.
                base, suffix = key, len(results) + 1
                while key in results:
                    key = f"{base}_{suffix}"
                    suffix += 1
            start = time.monotonic()
            try:
                if not is_trusted(orchestrator):
                    result = {"status": "error", "error": "blocked_approval"}
                else:
                    result = _run(root, project, pack, check, files, small)
            except (OSError, ValueError, RuntimeError) as exc:
                result = {"status": "error", "error": type(exc).__name__}
            results[key] = result
            output = result.get("output") or result.get("reason") or result.get("error", "")
            log_event(orchestrator, "check", name=key, status=result["status"],
                      seconds=round(time.monotonic() - start, 1), output=redact_secrets(output)[-500:])
            if result["status"] in ("error", "fail"):
                break
    return results

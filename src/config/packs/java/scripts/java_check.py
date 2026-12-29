"""Build and test a Maven or Gradle Java project for the java pack (CI-8).

The build tool and the wrapper are read from the files of the project; the
wrapper is preferred over the installed program, because it is the version
the project itself chose.  A project that is part of a larger one is read on
its own: its build file decides, not the repository above it.

Exit code 77 means that nothing could be checked here (no build file, or the
tool is not installed); that is not the fault of the change.  No shell is
ever used: every argument is one list item.

Usage: ``python java_check.py <project-dir> [changed files]``
The changed files are relative to the project; a changed test class is run.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

NOT_CHECKED = 77
BUILD_TIMEOUT = 600
TEST_TIMEOUT = 900
#: A Java test class ends with one of these.
_TEST_SUFFIXES = ("Test", "Tests", "IT", "Spec")
#: The source folder of a JVM language, after which a class path starts.
_SOURCE_ROOTS = ("java", "kotlin", "groovy", "scala")


def _has(folder: Path, name: str) -> bool:
    return (folder / name).is_file()


def build_tool(project: Path) -> Optional[str]:
    """maven or gradle from the build file; None when the project has none."""
    root = Path(project)
    if _has(root, "pom.xml"):
        return "maven"
    if _has(root, "build.gradle") or _has(root, "build.gradle.kts"):
        return "gradle"
    return None


def wrapper_command(project: Path, tool: str, windows: bool) -> Optional[str]:
    """The wrapper the project carries, or None; the .bat/.cmd file on Windows."""
    if tool == "maven":
        names = ("mvnw.cmd", "mvnw") if windows else ("mvnw", "mvnw.cmd")
    elif tool == "gradle":
        names = ("gradlew.bat", "gradlew") if windows else ("gradlew", "gradlew.bat")
    else:
        return None
    for name in names:
        if _has(Path(project), name):
            return name
    return None


def test_classes(changed: List[str]) -> List[str]:
    """The test classes among the changed files, as a build tool names them.

    A changed ``CartTest.java`` under a ``java`` source root becomes the
    fully qualified class name ``com.shop.CartTest``; a change to production
    code names no test class, and the build alone runs.
    """
    classes: List[str] = []
    for name in changed:
        path = Path(name)
        if path.suffix.lower() not in (".java", ".kt"):
            continue
        stem = path.stem
        if not stem.endswith(_TEST_SUFFIXES):
            continue
        parts = path.parts
        root_index = next((i for i, part in enumerate(parts) if part in _SOURCE_ROOTS), None)
        if root_index is not None:
            package = parts[root_index + 1 : -1]
            fqcn = ".".join([*package, stem])
        else:
            fqcn = stem
        if fqcn not in classes:
            classes.append(fqcn)
    return classes


def commands(
    project: Path, changed: List[str], *, windows: Optional[bool] = None
) -> List[Tuple[str, List[str]]]:
    """The build and test commands for the project, in the order they run.

    Empty when the project has no build file: nothing could be checked.
    """
    root = Path(project)
    on_windows = os.name == "nt" if windows is None else bool(windows)
    tool = build_tool(root)
    if tool is None:
        return []
    wrapper = wrapper_command(root, tool, on_windows)
    if wrapper:
        # The wrapper is the version the project chose; on Linux it is an
        # explicit relative path, on Windows the .bat/.cmd file itself.
        program = wrapper if on_windows else f"./{wrapper}"
    elif tool == "gradle":
        program = "gradle"
    else:
        program = "mvn"
    if tool == "gradle":
        build = [program, "testClasses"]
        tests = [program, "test"]
    else:
        build = [program, "test-compile"]
        tests = [program, "test"]
    plan: List[Tuple[str, List[str]]] = [("build", build)]
    named = test_classes(changed)
    if named:
        if tool == "gradle":
            tests = [*tests, "--tests", *named]
        else:
            tests = [*tests, f"-Dtest={','.join(named)}"]
        plan.append(("test", tests))
    return plan


def _resolve(program: str, cwd: Path) -> Optional[str]:
    """The file the machine runs for the program name.

    The wrapper is a file of the project itself and comes first; a bare
    name is then found on the path of the machine, which on Windows also
    finds the ``.cmd`` file.  None means the program is not there.
    """
    if program.startswith(("./", ".\\")):
        program = program[2:]
    local = cwd / program
    if local.is_file():
        return str(local)
    return shutil.which(program)


def _run(argv: List[str], cwd: Path, timeout: int) -> Tuple[int, str]:
    proc = subprocess.run(  # noqa: S603 -- a fixed argv list, never a shell
        argv,
        cwd=str(cwd),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, f"{proc.stdout or ''}\n{proc.stderr or ''}"


def main(argv: List[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # a code page outside the console ended a script
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) < 1:
        print("usage: java_check.py <project-dir> [changed files]")
        return 2
    root = Path(os.path.abspath(argv[0]))
    plan = commands(root, argv[1:])
    if not plan:
        print(
            f"no Maven (pom.xml) or Gradle (build.gradle) build file in {root}; "
            "the project needs one of them to build"
        )
        return NOT_CHECKED
    for label, command in plan:
        limit = BUILD_TIMEOUT if label == "build" else TEST_TIMEOUT
        resolved = _resolve(command[0], root)
        if resolved is None:
            # What happened, and what to do now.
            if command[0].startswith(("./", ".\\")):
                print(f"the wrapper {command[0]} is gone from the project; restore it")
            else:
                print(
                    f"{command[0]} is not installed on this machine; install it, "
                    "or let the project carry a wrapper (mvnw, gradlew)"
                )
            return NOT_CHECKED
        try:
            code, output = _run([resolved, *command[1:]], root, limit)
        except subprocess.TimeoutExpired:
            print(f"the {label} of the project timed out after {limit}s")
            return NOT_CHECKED
        except OSError as exc:
            print(f"the {label} could not start: {exc}")
            return NOT_CHECKED
        if code != 0:
            print(f"the {label} of the project failed:")
            print(output.strip()[-1500:])
            return code
        print(f"java {label}: ok")
    print("java check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

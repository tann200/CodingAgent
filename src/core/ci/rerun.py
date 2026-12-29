"""Build the command that runs one test again here (CI-8, day ticket D5).

A failed test of a CI report names a file and a title (Playwright) or a
class and a method (Java).  This module turns that into the command that
runs the one test in the project it came from.  Nothing is run here: the
command is a list of arguments, never shell text, so the tests of this
module need no Node.js, no Java and no browser.

The package manager (npm, pnpm, yarn), the build tool (Maven, Gradle) and
the wrapper are read from the files of the project itself, so a project
that is a part of a larger one is read on its own.  The wrapper is
preferred over the installed program.  When the project has Allure 3, the
command runs through ``allure agent --`` so the run keeps a full record
(CI-8 item 3).

The command is an argv list: a title with quotes, ``$``, ``(`` or umlauts
is one argument, and no shell ever re-reads it.  On Windows the runner is
a bare name (``npx``); ``windows_program`` finds ``npx.cmd`` when the
command runs, and a batch program refuses an argument it would run.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

#: Code file extensions of a Playwright (TypeScript or JavaScript) test.
_JS_TS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
#: Files that are not a Java class name even though they hold a dot.
_NOT_CLASS = (".txt", ".xml", ".md", ".json", ".yml", ".yaml", ".log", ".csv")
#: The lock file of each package manager and the manager it names, in the
#: order they are tried; a project that holds two still gets one answer.
_LOCK_FILES = (
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("package-lock.json", "npm"),
)
#: The runners of each package manager: how the local Playwright is reached.
_RUNNERS = {"npm": ("npx",), "pnpm": ("pnpm", "exec"), "yarn": ("yarn",)}
#: A Java test class ends with one of these.
_JAVA_CLASS = re.compile(r"(?:Test|Tests|IT|Spec)$")
#: An Allure 3 dependency of a Node project: ``"allure-cli": "^3.0.0"``.
_ALLURE_NPM = re.compile(r'"allure(?:-cli|-playwright)?"\s*:\s*"[\^~]?3')
#: An Allure 3 dependency of a Java project: an allure artifact at version 3.
_ALLURE_JAVA = re.compile(r"allure[^<]*</artifactId>.{0,200}?<version>[\^~]?3", re.DOTALL)
#: An Allure 3 line of a Gradle build file.
_ALLURE_GRADLE = re.compile(r"allure[^\n]*?[\s\"'](?:[\^~]?)3")
#: The files that mark a folder as the project its tests run in.
_PROJECT_MARKERS = (
    "package.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "playwright.config.ts",
    "playwright.config.js",
    "playwright.config.mjs",
)
#: The separator a JUnit report puts between the test file and the title.
_JUNIT_SEP = " \u203a "
#: The characters with a meaning in a JavaScript regular expression
#: (D9b item 2): ``--grep`` takes such an expression, not a plain title.
_GREP_SPECIALS = re.compile(r"[\^\$\.\*\+\?\(\)\[\]\{\}\|\\]")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return ""


def _is_windows(windows: Optional[bool]) -> bool:
    return os.name == "nt" if windows is None else bool(windows)


# --------------------------------------------------------------------------
# What the project is: the package manager, the build tool, the wrapper.
# --------------------------------------------------------------------------


def node_package_manager(project: Path) -> str:
    """npm, pnpm or yarn.

    The ``packageManager`` field of ``package.json`` is the project's own
    word and comes first; else the lock file names the manager; else npm.
    A sub-project of a monorepo is read on its own: its files decide, not
    the files of the repository above it.
    """
    root = Path(project)
    manifest = _read(root / "package.json")
    if manifest:
        match = re.search(r'"packageManager"\s*:\s*"([^"]+)"', manifest)
        if match:
            name = match.group(1).split("@")[0].strip().lower()
            if name in _RUNNERS:
                return name
    for lock, manager in _LOCK_FILES:
        if (root / lock).is_file():
            return manager
    return "npm"


def java_build_tool(project: Path) -> Optional[str]:
    """maven or gradle from the build file; None when the project has none.

    ``pom.xml`` names Maven; ``build.gradle`` or ``build.gradle.kts`` names
    Gradle.  A wrapper alone (``gradlew`` without a build file) is not a
    Gradle project.
    """
    root = Path(project)
    if (root / "pom.xml").is_file():
        return "maven"
    if (root / "build.gradle").is_file() or (root / "build.gradle.kts").is_file():
        return "gradle"
    return None


def java_wrapper(project: Path, tool: str) -> Optional[str]:
    """The wrapper the project carries (``mvnw``/``gradlew``), else None.

    The wrapper is preferred over the installed program (CI-8 item 2): it
    is the version the project itself chose.
    """
    root = Path(project)
    names = {
        "maven": ("mvnw", "mvnw.cmd"),
        "gradle": ("gradlew", "gradlew.bat"),
    }.get(tool, ())
    for name in names:
        if (root / name).is_file():
            return name
    return None


def has_selenide(project: Path) -> bool:
    """Selenide is recognised by its dependency (CI-8 item 2)."""
    root = Path(project)
    texts = [_read(root / name) for name in ("pom.xml", "build.gradle", "build.gradle.kts")]
    return any("selenide" in text.lower() for text in texts)


def has_allure3(project: Path) -> bool:
    """The project has Allure 3: an allure dependency at major version 3."""
    root = Path(project)
    if _ALLURE_NPM.search(_read(root / "package.json")):
        return True
    if _ALLURE_JAVA.search(_read(root / "pom.xml")):
        return True
    for name in ("build.gradle", "build.gradle.kts"):
        if _ALLURE_GRADLE.search(_read(root / name)):
            return True
    return False


def allure_agent_prefix(project: Path) -> List[str]:
    """``allure agent --`` when the project has Allure 3, else nothing.

    CI-8 item 3: with Allure 3 in the project the run goes through the
    agent, so the local run keeps the full record of Allure.
    """
    return ["allure", "agent", "--"] if has_allure3(Path(project)) else []


# --------------------------------------------------------------------------
# The command that runs one test.
# --------------------------------------------------------------------------


def playwright_command(
    project: Path, test_file: Optional[str], title: str, *, windows: Optional[bool] = None
) -> List[str]:
    """The argv that runs one Playwright test here: the file and the title.

    The package manager of the project reaches the local Playwright
    (``npx`` for npm, ``pnpm exec`` for pnpm, ``yarn`` for yarn).  The file
    and the title are arguments: a title with quotes, ``$``, ``(`` or
    umlauts stays one word.  D9b item 2: ``--grep`` takes a JavaScript
    regular expression, so the title reaches it as the escaped expression
    that finds exactly this title (``_grep_pattern``).  When the file is
    not known the title alone names the test.  The runner is a bare name
    on every platform; on Windows ``windows_program`` resolves it when
    the command runs.
    """
    root = Path(project)
    runner = _RUNNERS[node_package_manager(root)]
    command = [*runner, "playwright", "test"]
    if test_file:
        command.append(str(test_file))
    command += ["--grep", _grep_pattern(title)]
    return [*allure_agent_prefix(root), *command]


def java_command(
    project: Path, test_class: str, test_method: Optional[str],
    *, windows: Optional[bool] = None,
) -> List[str]:
    """The argv that runs one Java test here: the class and the method.

    Maven takes ``-Dtest=Class#method``; Gradle takes ``--tests Class.method``.
    The wrapper is preferred over the installed program; on Windows the
    wrapper is the ``.bat``/``.cmd`` file.  When no build file is found the
    command names Maven, the good start, and says nothing false.
    """
    root = Path(project)
    windows_on = _is_windows(windows)
    prefix = allure_agent_prefix(root)
    tool = java_build_tool(root)
    if tool == "gradle":
        wrapper = java_wrapper(root, "gradle")
        program = ("gradlew.bat" if windows_on else "./gradlew") if wrapper else "gradle"
        selector = f"{test_class}.{test_method}" if test_method else str(test_class)
        return [*prefix, program, "test", "--tests", selector]
    # Maven, and the good start when no build file is found.
    wrapper = java_wrapper(root, "maven") if tool == "maven" else None
    program = ("mvnw.cmd" if windows_on else "./mvnw") if wrapper else "mvn"
    selector = f"-Dtest={test_class}" + (f"#{test_method}" if test_method else "")
    return [*prefix, program, "test", selector]


# --------------------------------------------------------------------------
# From a failed test of a report to the command (CI-8 item 4).
# --------------------------------------------------------------------------


def project_root_for(report_path: Path) -> Path:
    """The folder the tests of a CI report run in.

    A report lives inside the project (allure-results/, test-results/).
    Walk up from the report to the first folder that holds a package or
    build file; that folder is the project.  When no marker is found the
    report's own folder is the answer: the command still names what the
    files say, and nothing false is added.
    """
    start = Path(report_path)
    if start.is_file():
        start = start.parent
    for folder in (start, *start.parents):
        if any((folder / marker).is_file() for marker in _PROJECT_MARKERS):
            return folder
    return start


def local_project_for(test_case: Any, workdir: Path) -> Optional[Path]:
    """The project folder on this computer that holds this test's file, or None.

    D9b item 1: a test of a Jenkins build names its file (a Playwright
    suite, or the file part of the full name of a JUnit or Allure case).
    When that file is under *workdir*, the project is on this computer and
    its root is the answer; when no file is named or the file is not here,
    None — the rerun then says the project is not on this computer and
    gives no command.
    """
    suite = str(getattr(test_case, "suite", "") or "")
    full_name = str(getattr(test_case, "full_name", "") or "")
    file_part = suite if _looks_like_file(suite) else _file_part(full_name)
    if not file_part:
        return None
    candidate = Path(workdir) / file_part
    try:
        if candidate.exists():
            return project_root_for(candidate)
    except OSError:
        return None
    return None


def _grep_title(full_name: str, name: str) -> str:
    """The title ``--grep`` matches: the full title without the test file.

    A JUnit report joins the test file and the test title with the
    separator of ``_JUNIT_SEP``; ``--grep`` wants the title alone, so the
    file prefix is taken off.  An Allure report already holds the full
    title, whose first part is a group name and not a file, and is left
    as it is.
    """
    title = full_name or name
    head, sep, rest = title.partition(_JUNIT_SEP)
    if sep and _looks_like_file(head):
        return rest
    return title


def _grep_pattern(title: str) -> str:
    """The ``--grep`` value for one title: an escaped JavaScript expression.

    D9b item 2: ``--grep`` takes a JavaScript regular expression, not a
    plain title.  The title ``pays (EUR)`` as it stands is the regex
    ``pays`` plus the group ``EUR`` and finds nothing; ``costs $5`` has
    an end-of-line anchor in the middle and never matches.  Every
    character with a meaning in a JavaScript expression is escaped with
    a backslash, and the pattern ends with ``$`` so that a title runs
    only the tests that end with it — ``pays`` does not also run
    ``pays later``.
    """
    return _GREP_SPECIALS.sub(lambda match: "\\" + match.group(0), str(title)) + "$"


def _is_playwright(suite: str, full_name: str) -> bool:
    for text in (suite, full_name):
        lowered = (text or "").lower()
        if lowered.endswith(_JS_TS_EXTS) or ".spec." in lowered or ".test." in lowered:
            return True
    return False


def _is_java(suite: str, full_name: str) -> bool:
    for text in (suite, full_name):
        value = text or ""
        if value.endswith(_JS_TS_EXTS):
            continue
        if _JAVA_CLASS.search(value):
            return True
        if "." in value and not value.endswith(_NOT_CLASS):
            head = value.rsplit(".", 1)[0]
            if _JAVA_CLASS.search(head):
                return True
    return False


def _looks_like_file(text: str) -> bool:
    return (text or "").lower().endswith(_JS_TS_EXTS)


def _file_part(full_name: str) -> str:
    """The test file when a JUnit full name begins with one.

    A JUnit report can name the suite after a group and the test file as
    the classname; then the file is the part of the full name before the
    first separator.  When no part is a file, the empty answer says so.
    """
    head = (full_name or "").split(_JUNIT_SEP, 1)[0]
    return head if _looks_like_file(head) else ""


def _looks_like_class(text: str) -> bool:
    return bool(_JAVA_CLASS.search(text or ""))


def _looks_like_method(text: str) -> bool:
    return bool(re.fullmatch(r"\w+", (text or "").strip()))


def rerun_command(
    test_case: Any, project: Path, *, windows: Optional[bool] = None
) -> Dict[str, Any]:
    """Map a CI-1 TestCase to the command that runs it here (CI-8 item 4).

    The framework is read from the shape of the test: a suite that ends
    with a code file extension is a Playwright test, and the file and the
    title are named; a suite that names a test class is a Java test, and
    the class and the method are named.  A case that is neither is named
    as such, not guessed.
    """
    root = Path(project)
    suite = str(getattr(test_case, "suite", "") or "")
    full_name = str(getattr(test_case, "full_name", "") or "")
    name = str(getattr(test_case, "name", "") or "")

    if _is_playwright(suite, full_name):
        test_file = suite if _looks_like_file(suite) else _file_part(full_name)
        title = _grep_title(full_name, name)
        return {
            "framework": "playwright",
            "command": playwright_command(root, test_file, title, windows=windows),
            "cwd": str(root),
        }
    if _is_java(suite, full_name):
        if _looks_like_class(suite):
            test_class = suite
        elif "." in full_name:
            test_class = full_name.rsplit(".", 1)[0]
        else:
            test_class = suite or full_name
        test_method = name if _looks_like_method(name) else None
        return {
            "framework": "java",
            "command": java_command(root, test_class, test_method, windows=windows),
            "cwd": str(root),
        }
    return {
        "framework": None,
        "command": [],
        "cwd": str(root),
        "message": (
            "This test does not look like a Playwright or a Java test, so no "
            "command is named. A Playwright suite ends with a code file "
            "extension; a Java suite names a test class."
        ),
    }


__all__ = [
    "allure_agent_prefix",
    "has_allure3",
    "has_selenide",
    "java_build_tool",
    "java_command",
    "java_wrapper",
    "local_project_for",
    "node_package_manager",
    "playwright_command",
    "project_root_for",
    "rerun_command",
]

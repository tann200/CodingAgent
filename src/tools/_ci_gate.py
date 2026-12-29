"""The offer gate of the `test_report` tool (CI-3 item 2, day ticket D2).

The tool is offered only when it can be useful: a CI report in the
project, or CI words such as "Allure", "Jenkins" or "JUnit" in the task,
or a Jenkins address.  Otherwise it costs nothing: the gate keeps the
tool out of the schema, so the number of tools a model always sees does
not grow.  The project scan is bounded and cached for 30 seconds; the
task words are checked on every call.

Split out of ``src/tools/ci_tools.py`` so that module stays within its
size limit; ``ci_tools`` re-exports the two public names, and the
import paths of its callers are unchanged.
"""

from __future__ import annotations

import fnmatch
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

# --------------------------------------------------------------------------
# The gate (CI-3 item 2).
# --------------------------------------------------------------------------

#: Words in the task that mean the tool can be useful (CI-3 item 2).
_TASK_WORDS: Tuple[str, ...] = (
    "allure",
    "jenkins",
    "junit",
    "surefire",
    "test report",
    "ci report",
    "test-results",
    "test results",
)

#: An address of a Jenkins server in the task, even without the word.
_JENKINS_ADDRESS = re.compile(r"https?://\S*/job/\S*", re.IGNORECASE)

#: Folder names that hold a CI test report.  Any folder whose name starts
#: with "allure" also counts (allure-results, allure2-results, ...).
_REPORT_FOLDERS: frozenset = frozenset(
    {
        "test-results",
        "playwright-report",
        "surefire-reports",
        "junit-reports",
        "test-reports",
        "cypress-results",
        "allure-results",
        "allure-report",
    }
)

#: File names that are a CI test report by themselves.
_REPORT_FILES: Tuple[str, ...] = ("junit*.xml", "TEST-*.xml", "*-result.json", "*-container.json")

#: Known report locations below the folders the walk skips (target/, build/).
_SKIPPED_REPORT_PATHS: Tuple[str, ...] = (
    "target/surefire-reports",
    "build/test-results",
    "build/reports/tests",
)

#: The walk skips these folders, as the pack detection does (N4 adds bin/obj).
_WALK_SKIP: frozenset = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "target",
        "dist",
        "build",
        ".tox",
        ".nox",
        "bin",
        "obj",
    }
)

#: The scan looks at the top folder and two levels below it, at most this
#: many entries — the same bounds as the pack skill scan (N4).
_MAX_DEPTH = 2
_MAX_ENTRIES = 2_000

#: The scan result is cached per folder for this long.
_GATE_TTL_S = 30.0
_scan_cache: Dict[str, Tuple[float, bool]] = {}


def reset_ci_gate_state() -> None:
    """Drop the cached project scans (test hygiene)."""
    _scan_cache.clear()


def _task_text(orchestrator: Any) -> str:
    """The text of the current task, best effort; empty when unknown."""
    try:
        manager = getattr(orchestrator, "session_mgr", None)
        if manager is None:
            return ""
        state = manager.get_session_state()
        text = getattr(state, "task", "")
        return text if isinstance(text, str) else ""
    except Exception:
        return ""


def _task_mentions_ci(task: str) -> bool:
    lowered = task.lower()
    if any(word in lowered for word in _TASK_WORDS):
        return True
    return bool(_JENKINS_ADDRESS.search(task))


def _is_report_folder(name: str) -> bool:
    lowered = name.lower()
    return lowered in _REPORT_FOLDERS or lowered.startswith("allure")


def _is_report_file(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in _REPORT_FILES)


def _project_has_report(root: Path) -> bool:
    """A bounded, cheap scan: does the project hold a CI test report?

    The top folder and two levels below it are looked at, without the
    folders the pack detection skips; the known report locations below
    ``target/`` and ``build/`` are checked by name.  At most ``_MAX_ENTRIES``
    entries are looked at.  An error reads as "no report" — the tool is
    offered on the task words alone in that case.
    """
    for relative in _SKIPPED_REPORT_PATHS:
        if (root / relative).is_dir():
            return True
    entries = 0
    stack: List[Tuple[Path, int]] = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            children = list(folder.iterdir())
        except OSError:
            continue
        for child in children:
            entries += 1
            if entries > _MAX_ENTRIES:
                return False
            name = child.name
            try:
                is_dir = child.is_dir()
            except OSError:
                continue
            if is_dir:
                if _is_report_folder(name):
                    return True
                if depth < _MAX_DEPTH and name.lower() not in _WALK_SKIP:
                    stack.append((child, depth + 1))
            elif _is_report_file(name):
                return True
    return False


def _scan_cached(workdir: str) -> bool:
    now = time.monotonic()
    hit = _scan_cache.get(workdir)
    if hit is not None and now - hit[0] < _GATE_TTL_S:
        return hit[1]
    try:
        found = _project_has_report(Path(workdir))
    except Exception:
        found = False  # A failed scan is retried on the next call, not cached.
        return found
    _scan_cache[workdir] = (now, found)
    return found


def ci_report_useful(orchestrator: Any = None) -> bool:
    """Can the `test_report` tool be useful right now?  (CI-3 item 2.)

    True when the task names a CI tool or holds a Jenkins address, or when
    the project holds a CI test report.  Fail closed: no orchestrator, no
    folder, no words — the tool is not offered and costs nothing.
    """
    if orchestrator is None:
        return False
    if _task_mentions_ci(_task_text(orchestrator)):
        return True
    workdir = getattr(orchestrator, "working_dir", None)
    if not workdir:
        return False
    return _scan_cached(str(workdir))

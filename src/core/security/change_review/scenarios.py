"""S3: scenarios that become tests.

The areas of S1 bring fixed cases — in the data of
``src/config/quality/scenarios.json``, not in code: an address with an id,
text that becomes a command, an upload, an amount with a limit.  The step
``scenarios`` asks for the ones that no test of the project covers, at most
four, in the style of the project's tests and at its lowest fitting level:
unit before API before browser.

Coverage is read without a model: a case is covered when a test file of the
project holds an identifier of the area — the words of a route address, or
the name of the file — and one of the case's markers in the same file.  The
reading is crude and is recorded as such: a marker is a regular expression
in the data, and a test file that holds both the identifier and a marker
counts as covering the case.  The scenarios are only against the project
itself on this computer: the tests start it or use its test client, never a
request to a real server.  The examples are harmless values that show a
behavior, no working attack on a named product.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set

from src.core.orchestration.graph.test_weakening import language_of
from src.core.orchestration.graph.untried_conditions import is_scratch, is_test
from src.core.security.change_review.areas import Area, areas_of_the_run

#: The data of the fixed cases, beside the code that reads it.
_DATA = Path(__file__).resolve().parents[3] / "config" / "quality" / "scenarios.json"
#: At most four scenarios are asked for.
_MOST_SCENARIOS = 4
#: The test files are read up to this many; a bigger project is not read whole.
_MOST_TEST_FILES = 200
#: The folders where test files live.
_TEST_FOLDERS = ("tests", "test", "testing", "__tests__", "spec", "specs")


@dataclass(frozen=True)
class Case:
    """One fixed case of the data: a question and the markers that show a test."""

    family: str
    id: str
    question: str


@dataclass(frozen=True)
class Scenario:
    """One case of one area: a situation the change brings and no test covers."""

    case: Case
    area: Area


def _families() -> List[Dict[str, Any]]:
    """The fixed cases, as the data holds them."""
    try:
        data = json.loads(_DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    families = data.get("families")
    return families if isinstance(families, list) else []


def _applies(family: Dict[str, Any], area: Area) -> bool:
    """Whether the family of the data fits the area: its categories and,
    when it names one, the reason."""
    when = family.get("when") or {}
    categories = when.get("categories") or []
    if categories and not any(str(area.category).startswith(str(category)) for category in categories):
        return False
    reason = when.get("reason")
    return reason is None or str(reason).lower() in area.reason.lower()


def _identifier(area: Area) -> str:
    """The identifier of the area: the words of a route address in its
    reason, else the name of the file.  Placeholders (``:id``, ``<int:id>``,
    ``{id}``) are no identifier."""
    match = re.search(r"`([^`]*)`", area.reason)
    text = ""
    if match:
        quoted = re.search(r"[\"']([^\"']*)[\"']", match.group(1))
        text = quoted.group(1) if quoted else match.group(1)
    words = [word for word in re.split(r"[/\s]+", text) if re.fullmatch(r"[A-Za-z_][\w-]*", word)]
    if words:
        return words[0]
    return Path(area.path.replace("\\", "/")).stem


#: Heavy directories the coverage walk does not enter.
_SKIP_DIRS = frozenset(
    {"node_modules", "dist", "build", "target", "vendor", "__pycache__", ".venv", "venv",
     ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "site-packages"}
)


def _walk(base: Path):
    """The files under *base*, pruning heavy and hidden directories."""
    stack = [base]
    while stack:
        path = stack.pop()
        try:
            children = sorted(path.iterdir())
        except OSError:
            continue
        for child in children:
            try:
                if child.is_dir():
                    if child.name not in _SKIP_DIRS and not child.name.startswith("."):
                        stack.append(child)
                else:
                    yield child
            except OSError:
                continue


def _test_texts(root: Path) -> List[str]:
    """The lower-cased text of the project's test files, up to the cap.  The
    usual test folders are read first, then the whole project: a co-located
    ``app_test.go`` counts too.  The reading is bounded and is recorded as
    such."""
    texts: List[str] = []
    seen: Set[Path] = set()
    bases = [root / folder for folder in _TEST_FOLDERS]
    bases.append(root)
    for base in bases:
        if not base.is_dir():
            continue
        for path in _walk(base):
            if len(texts) >= _MOST_TEST_FILES:
                return texts
            if path in seen:
                continue
            seen.add(path)
            name = path.relative_to(root).as_posix()
            if not is_test(name) or is_scratch(name):
                continue
            try:
                texts.append(path.read_text(encoding="utf-8", errors="replace").lower())
            except OSError:
                continue
    return texts


def scenarios_for(areas: Sequence[Area], root: Path) -> List[Scenario]:
    """The situations the areas of the change bring that no test of the
    project covers: the fixed cases of the data, in the order of the data.
    The cap of four is applied by ``request_text``."""
    texts = _test_texts(root)
    found: List[Scenario] = []
    seen: Set[tuple] = set()
    for family in _families():
        cases = family.get("cases") or []
        family_id = str(family.get("id", ""))
        for case in cases:
            if not isinstance(case, dict):
                continue
            markers = [re.compile(str(marker), re.IGNORECASE) for marker in case.get("markers") or []]
            for area in areas:
                key = (family_id, str(case.get("id", "")), area.path, area.line)
                if key in seen or not _applies(family, area):
                    continue
                seen.add(key)
                identifier = _identifier(area).lower()
                covered = any(
                    identifier in text and any(marker.search(text) for marker in markers) for text in texts
                )
                if not covered:
                    found.append(Scenario(Case(family_id, str(case.get("id", "")), str(case.get("question", ""))), area))
    return found


def scenarios_of_the_run(orchestrator: Any) -> List[Scenario]:
    """The scenarios of the run's own change: the areas of S1, read from the
    run's journal, matched against the fixed cases and the project's tests."""
    areas = areas_of_the_run(orchestrator)
    if not areas:
        return []
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    return scenarios_for(areas, root)


def request_text(scenarios: Sequence[Scenario]) -> str:
    """The request for the open scenarios: at most four, in the style of the
    project's tests, at the lowest fitting level."""
    listed: List[str] = []
    for number, scenario in enumerate(scenarios[:_MOST_SCENARIOS], 1):
        listed.append(f"{number}. {scenario.case.question}\n   ({scenario.area.describe()})")
    language = language_of(next((scenario.area.path for scenario in scenarios), "")) or ""
    style = f"the {language} tests of the project" if language else "the existing tests of the project"
    return (
        "These situations in your change have no test of the project:\n\n"
        + "\n".join(listed)
        + "\n\nWrite them as tests of this project itself — its test client or a started copy on this computer, "
        f"never a request to a deployed server — in the style of {style}, at the lowest level that shows the "
        "behavior: a unit test before an API test, an API test before a browser test. Then run them."
    )


__all__ = ["Case", "Scenario", "request_text", "scenarios_for", "scenarios_of_the_run"]

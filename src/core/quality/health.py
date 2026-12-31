"""Q7: how healthy are the tests of this project?  Read only.

``test_file_health`` answers from the test files alone: which prove little
(Q2, worst first) and which are skipped — with the day git says each
marker line came, and ``None`` when git cannot say (no repository, an
untracked file, no git at all).  The report side (CI-6: which tests change
their result, which are slow, which causes come back, per team) and the
one page with the three things to do first are the rest of this ticket.

The git reads go through the shared sandbox path, as every program call of
the project does (SEC-3), and a git that cannot answer never fails the
scan — an unknown day is honest, a failed scan is not.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.orchestration.graph.nodes.preexisting_failures import _CACHE_DIRS
from src.core.orchestration.graph.untried_conditions import is_scratch, is_test
from src.core.quality.weak_tests import KINDS, weak_test_findings

#: The most test files one health scan reads.
_MAX_TEST_FILES = 2000

#: Folders a health scan never enters.
_PRUNE = frozenset({"node_modules", ".venv", "venv", ".tox", ".git"}) | _CACHE_DIRS

#: The skip markers of the test files, most specific first; the name each
#: one reports is the second element.  ``\\b`` keeps ``skip`` from matching
#: ``skipif``, and the decorator forms keep their own conditions.
_SKIP_MARKERS: tuple = (
    (re.compile(r"@pytest\.mark\.skipif\b"), "skipif"),
    (re.compile(r"@pytest\.mark\.skip\b"), "skip"),
    (re.compile(r"@unittest\.skipUnless\b"), "skipUnless"),
    (re.compile(r"@unittest\.skipIf\b"), "skipIf"),
    (re.compile(r"@unittest\.skip\b"), "skip"),
    (re.compile(r"\bpytest\.skip\s*\("), "skip"),
    (re.compile(r"\bself\.skipTest\s*\("), "skip"),
)

_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)")

_KIND_ORDER = {kind: number for number, kind in enumerate(KINDS)}


def _test_name_at(lines: List[str], index: int) -> str:
    """The name of the test a marker at *index* belongs to: the def below a
    decorator, else the nearest def above it.  Empty when there is none."""
    for down in range(index, min(index + 12, len(lines))):
        match = _DEF.match(lines[down])
        if match:
            return match.group(1)
    for back in range(index - 1, max(index - 40, -1), -1):
        match = _DEF.match(lines[back])
        if match:
            return match.group(1)
    return ""


def _since_when(root: Path, rel: str, line: int) -> Optional[str]:
    """The day git says the marker line came — the commit date of that line.

    ``None`` when git cannot say: no repository, an untracked file, or git
    that does not answer.  The scan never fails on git.
    """
    from src.tools.sandbox import run_sandboxed

    try:
        proc = run_sandboxed(
            ["git", "blame", "-L", f"{line},{line}", "--", rel],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=20,
            network=False,
        )
    except Exception:
        return None
    first = (proc.stdout or "").split("\n", 1)[0].split()
    if proc.returncode != 0 or not first:
        return None
    revision = first[0]
    try:
        dated = run_sandboxed(
            ["git", "show", "-s", "--format=%ci", revision],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=20,
            network=False,
        )
    except Exception:
        return None
    return dated.stdout.strip() or None if dated.returncode == 0 else None


def _test_files(root: Path) -> List[str]:
    """The test files under *root*, relative and with ``/``, capped."""
    found: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in _PRUNE
            and not is_scratch((here / name).relative_to(root).as_posix())
        )
        for name in sorted(filenames):
            rel = (here / name).relative_to(root).as_posix()
            if is_test(rel) and not is_scratch(rel):
                found.append(rel)
                if len(found) >= _MAX_TEST_FILES:
                    return found
    return found


def test_file_health(folder: Any) -> Dict[str, Any]:
    """What the test files of *folder* say, read only.

    ``weak`` lists the ways the tests prove little (Q2), worst first;
    ``skipped`` names every skipped test with the line of its marker and
    the day git says the marker line came (``None`` when git cannot say).
    ``files`` counts the test files read.
    """
    root = Path(str(folder)).resolve()
    files = _test_files(root) if root.is_dir() else []
    weak: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    day_cache: Dict[tuple, Optional[str]] = {}
    for rel in files:
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for finding in weak_test_findings(text, rel):
            weak.append(
                {
                    "path": finding.path,
                    "line": finding.line,
                    "kind": finding.kind,
                    "detail": finding.detail,
                }
            )
        lines = text.splitlines()
        for index, line in enumerate(lines):
            for pattern, marker in _SKIP_MARKERS:
                if not pattern.search(line):
                    continue
                key = (rel, index + 1)
                if key not in day_cache:
                    day_cache[key] = _since_when(root, rel, index + 1)
                skipped.append(
                    {
                        "path": rel,
                        "line": index + 1,
                        "test": _test_name_at(lines, index),
                        "marker": marker,
                        "since_when": day_cache[key],
                    }
                )
                break
    weak.sort(key=lambda item: (_KIND_ORDER.get(str(item["kind"]), 9), item["path"], item["line"]))
    return {"files": len(files), "weak": weak, "skipped": skipped}


#: At most this many skips or weak proofs are listed on the one page; the
#: rest are counted, so the page stays one page.
_MOST_LISTED = 12


def _first_three(health: Dict[str, Any]) -> List[str]:
    """The things to do first, worst first: the weakest proofs, then the
    oldest skip.  At most three — the card's "three things to do first".
    """
    things: List[str] = []
    weak = list(health.get("weak") or [])
    used: List[int] = []
    if weak:
        used.append(0)
        things.append(
            f"Repair the weakest test first: {weak[0]['path']}:{weak[0]['line']}"
            f" — {weak[0]['kind']}."
        )
        counts: Dict[str, int] = {}
        for item in weak:
            counts[item["path"]] = counts.get(item["path"], 0) + 1
        busiest = max(sorted(counts), key=lambda path: counts[path])
        if busiest != weak[0]["path"] and counts[busiest] > 1:
            things.append(
                f"Then look at {busiest}: {counts[busiest]} tests prove little there."
            )
        elif len(weak) > 1:
            used.append(1)
            things.append(f"Then {weak[1]['path']}:{weak[1]['line']} — {weak[1]['kind']}.")
    skips = list(health.get("skipped") or [])
    dated = [item for item in skips if item.get("since_when")]
    if dated:
        oldest = min(dated, key=lambda item: str(item["since_when"]))
        things.append(
            f"Review the oldest skip: {oldest['path']}:{oldest['line']} "
            f"{oldest['test']} — skipped since {oldest['since_when']}."
        )
    elif skips:
        things.append(
            f"Review the skip {skips[0]['path']}:{skips[0]['line']} "
            f"{skips[0]['test']} — the day it was skipped is unknown."
        )
    # Pad from the remaining weak findings when the list is short, so the
    # page names three things whenever there are three to name.
    index = 0
    while len(things) < 3 and index < len(weak):
        if index not in used:
            things.append(f"Then {weak[index]['path']}:{weak[index]['line']} — {weak[index]['kind']}.")
            used.append(index)
        index += 1
    return things[:3]


def quality_page(folder: Any) -> str:
    """The one page of Q7: what the test files say, and the things to do
    first.  Read only — nothing is written and no test is run.
    """
    health = test_file_health(folder)
    weak = health["weak"]
    skips = health["skipped"]
    lines = [f"Test health of {Path(str(folder))} — read only.", ""]
    lines.append(f"{health['files']} test file(s) scanned.")
    if skips:
        lines += ["", f"Skipped tests ({len(skips)}):"]
        for item in skips[:_MOST_LISTED]:
            day = f", since {item['since_when']}" if item["since_when"] else ", day unknown"
            lines.append(f"  - {item['path']}:{item['line']} {item['test']} — {item['marker']}{day}.")
        if len(skips) > _MOST_LISTED:
            lines.append(f"  - … and {len(skips) - _MOST_LISTED} more.")
    if weak:
        lines += ["", f"Weak proofs ({len(weak)}), worst first:"]
        for item in weak[:_MOST_LISTED]:
            lines.append(f"  - {item['path']}:{item['line']} {item['kind']}: {item['detail']}")
        if len(weak) > _MOST_LISTED:
            lines.append(f"  - … and {len(weak) - _MOST_LISTED} more.")
    lines.append("")
    things = _first_three(health)
    if not things:
        lines.append("Nothing to do first: no weak proofs, no skipped tests.")
    else:
        heading = {1: "One thing", 2: "Two things", 3: "Three things"}.get(
            len(things), f"{len(things)} things"
        )
        lines.append(f"{heading} to do first:")
        for number, thing in enumerate(things, 1):
            lines.append(f"  {number}. {thing}")
    return "\n".join(lines)


__all__ = ["quality_page", "test_file_health"]

# The name starts with ``test``, so pytest would collect an importing test
# module's reference to it as a test of its own; it is the API, not a test.
test_file_health.__test__ = False  # type: ignore[attr-defined]

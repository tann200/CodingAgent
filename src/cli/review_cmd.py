"""``codingagent review --security`` — S1 to S3 for a folder, read-only (S7).

The command reviews the current change or a folder that CodingAgent did not
write, and changes nothing: the areas of S1, the questions they raise (S2)
and the scenarios no test covers (S3), with the security profile of the
project and the required points that apply.  The reading is whole-file and
is recorded as such: outside a run there is no journal of what the run
changed, so every source file of the folder is read as the change — the
crude reading of S1 on the files as they are.  A required point that does
not apply (no area) costs nothing and is shown as such.

It mirrors the TUI ``/security-review [folder]``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.cli._helpers import resolve_workdir

#: The files are read up to this many; a bigger project is not read whole.
_MOST_FILES = 200
#: At most this many areas are listed.
_MOST_AREAS = 40
#: Heavy directories the walk does not enter (the scenarios' list).
_SKIP = frozenset(
    {"node_modules", "dist", "build", "target", "vendor", "__pycache__", ".venv", "venv",
     ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "site-packages", ".git"}
)


def _files(root: Path) -> List[Path]:
    """The files under *root*, pruning heavy and hidden directories, bounded."""
    from src.core.security.change_review.scenarios import _SKIP_DIRS

    skip = _SKIP | _SKIP_DIRS
    found: List[Path] = []
    stack = [root]
    while stack and len(found) < _MOST_FILES:
        path = stack.pop()
        try:
            children = sorted(path.iterdir())
        except OSError:
            continue
        for child in children:
            try:
                if child.is_dir():
                    if child.name not in skip and not child.name.startswith("."):
                        stack.append(child)
                else:
                    found.append(child)
                    if len(found) >= _MOST_FILES:
                        break
            except OSError:
                continue
    return found


def _report(root: Path) -> Dict[str, Any]:
    """The S1 to S3 reading of the folder, as data."""
    from src.core.security.change_review.areas import _is_area_file, areas_of, Change
    from src.core.security.change_review.profiles import (
        always_categories,
        effective_required,
        is_off,
        profile,
        project_entry,
        required_point_of,
    )
    from src.core.security.change_review.questions import questions_of
    from src.core.security.change_review.scenarios import scenarios_for

    changes: List[Change] = []
    texts: Dict[str, str] = {}
    for path in _files(root):
        name = path.relative_to(root).as_posix()
        suffix = path.suffix.lower()
        if not _is_area_file(name, suffix):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        changes.append(Change(name, None, text))
        texts[name] = text
    areas = areas_of(changes)
    questions = questions_of(areas, texts, always=sorted(always_categories(root)))
    scenarios = scenarios_for(areas, root)
    entry = project_entry(root)
    chosen = profile(str(entry.get("profile") or ""))
    required = effective_required(root)
    points_of_area: Dict[str, int] = {}
    for area in areas:
        point = required_point_of(area, root)
        if point:
            points_of_area[point] = points_of_area.get(point, 0) + 1
    return {
        "folder": str(root),
        "off": is_off(root),
        "profile": str(entry.get("profile") or "") or None,
        "profile_about": (chosen or {}).get("about", ""),
        "required": required,
        "required_areas": points_of_area,
        "areas": [area.describe() for area in areas[:_MOST_AREAS]],
        "areas_total": len(areas),
        "questions": [question.text for question in questions],
        "scenarios": [
            {"question": scenario.case.question, "where": scenario.area.describe()}
            for scenario in scenarios
        ],
    }


def _text(report: Dict[str, Any]) -> str:
    """The report in words."""
    lines = [f"Security review of {report['folder']} — S1 to S3, read-only.", ""]
    if report["off"]:
        lines.append("The security review is off for this project (the user turned it off).")
    else:
        if report["profile"]:
            about = f" — {report['profile_about']}" if report["profile_about"] else ""
            lines.append(f"Profile: {report['profile']}{about}")
        else:
            lines.append("No profile: the default required points apply.")
        lines.append("Required points:")
        for point in report["required"]:
            count = report["required_areas"].get(point, 0)
            lines.append(f"  - {point}: {count} area(s)" + ("" if count else " — none here, it costs nothing"))
    lines.append("")
    lines.append(f"Areas ({report['areas_total']}):")
    if report["areas"]:
        lines.extend(f"  {area}" for area in report["areas"])
    else:
        lines.append("  none")
    lines.append("")
    lines.append(f"Questions the areas raise ({len(report['questions'])}):")
    if report["questions"]:
        lines.extend(f"  {number}. {text}" for number, text in enumerate(report["questions"], 1))
    else:
        lines.append("  none — the change asks nothing.")
    lines.append("")
    lines.append(f"Scenarios no test of the project covers ({len(report['scenarios'])}):")
    if report["scenarios"]:
        for number, scenario in enumerate(report["scenarios"], 1):
            lines.append(f"  {number}. {scenario['question']}\n     ({scenario['where']})")
    else:
        lines.append("  none — every situation the areas bring has a test.")
    lines.append("")
    lines.append("This command changed nothing: it only read.")
    return "\n".join(lines)


def run_review(args: Any) -> int:
    if not getattr(args, "security", False):
        print(
            "Only --security is supported so far: codingagent review --security [folder].",
            file=sys.stderr,
        )
        return 1
    workdir = resolve_workdir(getattr(args, "workdir", None))
    folder = getattr(args, "folder", None)
    if folder:
        candidate = Path(folder)
        root = candidate if candidate.is_absolute() else Path(workdir) / candidate
    else:
        root = Path(workdir)
    try:
        root = root.resolve()
    except (OSError, ValueError):
        pass
    if not root.is_dir():
        print(f"There is no folder {root}.", file=sys.stderr)
        return 1
    report = _report(root)
    if getattr(args, "json", False):
        print(json.dumps(report, indent=1, ensure_ascii=False))
    else:
        print(_text(report))
    return 0


def security_review_text(folder: Optional[str], workdir: Any) -> str:
    """The report for the TUI ``/security-review [folder]``: the same reading."""
    root = Path(str(folder)) if folder else Path(str(workdir or "."))
    if folder and not root.is_absolute():
        root = Path(str(workdir or ".")) / root
    try:
        root = root.resolve()
    except (OSError, ValueError):
        pass
    if not root.is_dir():
        return f"There is no folder {root}."
    return _text(_report(root))


__all__ = ["run_review", "security_review_text"]

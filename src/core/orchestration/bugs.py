"""Q4: a bug report is a result.

When a test is right and the product is wrong, a run may end with a bug
report instead of a fix, and the receipt says "Bug found", not "failed".
Each report is written under ``.codingAgent/bugs/``:

``3.md``     the report itself, complete in itself: steps, expected, seen,
             proof, the smallest example, where in the code, how bad
``3.json``   the same for programs

``codingagent --bugs`` lists them, ``--bugs N`` continues one as a task,
``--bugs N done`` closes one, ``--bugs N --jira`` prints it for Jira.
This mirrors the TUI ``/bugs``.

A report with a missing field is not a result: ``record_bug`` refuses it
(fail closed) — the proof is what makes the report a result.
"""

from __future__ import annotations

import datetime
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.core.security.redaction import redact_secrets

_FOLDER = Path(".codingAgent") / "bugs"

#: The fields of the quality plan, in the order the report shows them.
_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("steps", "Steps"),
    ("expected", "Expected"),
    ("seen", "Seen"),
    ("proof", "Proof"),
    ("example", "Smallest example"),
    ("location", "Where in the code"),
    ("severity", "How bad"),
)


def _is_item(item: Any) -> bool:
    return (
        isinstance(item, dict)
        and isinstance(item.get("number"), int)
        and all(isinstance(item.get(key), str) for key, _ in _FIELDS)
    )


def _clean(text: str) -> str:
    """*text* without secrets, also those that only the scanner knows."""
    from src.core.security.static_scanner import _scan_secrets_in_text

    text = redact_secrets(text)
    bad = {finding.line for finding in _scan_secrets_in_text(text, "note")}
    return "".join(
        "[a line with a secret is left out]\n" if number in bad else line
        for number, line in enumerate(text.splitlines(keepends=True), 1)
    )


def _next_number(root: Path) -> int:
    used = [int(path.stem) for path in (root / _FOLDER).rglob("*.json") if path.stem.isascii() and path.stem.isdigit()]
    return max(used, default=0) + 1


def report_markdown(item: Mapping[str, Any]) -> str:
    """The text of ``N.md``: the report itself, complete in itself."""
    when = str(item.get("when") or "")
    task = str(item.get("task") or "")
    recorded = f"Recorded {when}" + (f" by the task: {task}" if task else "")
    sections = "\n\n".join(f"## {heading}\n\n{item[key]}" for key, heading in _FIELDS)
    return f"# Bug report {item['number']}\n\n{recorded}\n\n{sections}\n"


def follow_up_task(item: Mapping[str, Any]) -> str:
    """The text of ``--bugs N``: whoever gets it needs nothing else."""
    return (
        f"Fix the bug reported below (bug {item['number']} of this project).\n\n"
        "1. Read the report and the files it names. They may have changed since.\n"
        "2. Reproduce it with the steps below; the proof is a failing test or a captured scenario.\n"
        "3. Repair the product, not the test, unless the test itself is wrong.\n"
        "4. Run the proof again: it must pass. Run the related checks.\n\n"
        f"{report_markdown(item)}"
    )


def _write(root: Path, item: Dict[str, Any]) -> None:
    folder = root / _FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    if folder.resolve() != root / _FOLDER:
        raise OSError("the folder for bug reports is a link")
    stem = str(item["number"])
    texts = {"md": report_markdown(item), "json": json.dumps(item, indent=1, ensure_ascii=False)}
    for ending, text in texts.items():
        # A new file takes the place of the old name: a link there keeps its own file.
        handle, name = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(name, folder / f"{stem}.{ending}")


def record_bug(root: Path, report: Mapping[str, Any], task: str = "") -> int:
    """Write the report under ``.codingAgent/bugs/`` and return its number.

    Fail closed: a report missing one of the seven fields, or with a field
    that is not text, is refused and nothing is written.  Every field is
    stored without secrets.
    """
    missing = [key for key, _ in _FIELDS if not (isinstance(report.get(key), str) and report[key].strip())]
    if missing:
        raise ValueError(f"a bug report needs text for every field; missing or blank: {', '.join(missing)}")
    item: Dict[str, Any] = {
        "number": _next_number(root),
        "when": datetime.datetime.now().isoformat(timespec="minutes"),
        "task": _clean(str(task)) if task.strip() else "",
    }
    for key, _ in _FIELDS:
        item[key] = _clean(str(report[key]))
    _write(root, item)
    return int(item["number"])


def list_bugs(root: Path) -> List[Dict[str, Any]]:
    """The bug reports of this project, by number.  A broken file is skipped."""
    items: List[Dict[str, Any]] = []
    for path in (root / _FOLDER).glob("*.json"):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if _is_item(item) and str(item["number"]) == path.stem:
            items.append(item)
    return sorted(items, key=lambda item: item["number"])


def overview(root: Path) -> str:
    """The list for the user."""
    items = list_bugs(root)
    if not items:
        return "There are no bug reports in this project."
    lines = ["Bug reports:"]
    for item in items:
        seen = " ".join(str(item["seen"]).split())
        lines.append(
            f"  {item['number']}  {item.get('when', '')}  {str(item['severity'])[:60]}\n"
            f"     where: {str(item['location'])[:90]}   seen: {seen[:90]}"
        )
    lines.append(
        f"Go on with one: /bugs N or codingagent --bugs N. The whole report is in {_FOLDER.as_posix()}/N.md. "
        "/bugs N done closes one; --bugs N --jira prints it for Jira."
    )
    return "\n".join(lines)


def task_of(root: Path, number: str) -> Optional[str]:
    """The follow-up task with this number."""
    item = next((one for one in list_bugs(root) if str(one["number"]) == number.strip()), None)
    return follow_up_task(item) if item is not None else None


def jira_of(root: Path, number: str) -> Optional[str]:
    """The report of *number* in the format of Jira, or None."""
    from src.core.security.change_review.test_notes import jira_text

    item = next((one for one in list_bugs(root) if str(one["number"]) == number.strip()), None)
    return jira_text(report_markdown(item)) if item is not None else None


def report_path(number: int) -> str:
    """The workspace-relative path of the report of *number*."""
    return f"{_FOLDER.as_posix()}/{number}.md"


def close(root: Path, number: int) -> bool:
    """Move the report to ``bugs/done``."""
    folder = root / _FOLDER
    if not (folder / f"{number}.json").is_file():
        return False
    (folder / "done").mkdir(exist_ok=True)
    for ending in ("json", "md"):
        path = folder / f"{number}.{ending}"
        if path.is_file():
            path.replace(folder / "done" / path.name)
    return True


def answer(root: Path, words: str) -> Tuple[Optional[str], str]:
    """``(task to run, text to show)`` for ``/bugs WORDS`` and ``--bugs WORDS``."""
    number, _space, rest = words.strip().partition(" ")
    task = task_of(root, number) if number else None
    if task is not None and rest.strip().lower() == "done":
        close(root, int(number))
        return None, f"Bug report {number} is closed.\n{overview(root)}"
    if task is not None and not rest.strip():
        return task, ""
    return None, (f"There is no bug report {words.strip()}.\n" if number else "") + overview(root)


__all__ = ["answer", "close", "jira_of", "list_bugs", "overview", "record_bug", "report_path", "task_of"]

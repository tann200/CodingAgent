"""Keep work that is not finished, and note it so that it can become a task of its own.

A check that fails used to undo the whole run.  Often most of the change was right, and
sometimes only the check could not run.  Now the files stay, except when the security scan
found something dangerous.  Each such run is noted in ``.codingAgent/unfinished/``:

``3.md``     the follow-up task, complete in itself, also for another agent
``3.json``   the same for programs
``3.patch``  what the run had changed

``codingagent --unfinished`` and ``/unfinished`` list them, with a number they go on.
``"on_failure": "undo"`` in the user config.json brings the old behavior back (FA26-63).
"""

from __future__ import annotations

import datetime
import difflib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.core.security.redaction import redact_secrets

logger = logging.getLogger(__name__)

SETTLEMENT = "kept_unfinished"
_FOLDER = Path(".codingAgent") / "unfinished"
_NOTE = "_unfinished_note"
_START = "Continue unfinished work {number} of this project."
_FOLLOW_UP = re.compile(r"^\s*Continue unfinished work (\d+) of this project\.")
_FAILED = ("fail", "failed", "error")
#: Reasons of the security scan that say nothing about the file itself.
_NOT_READ = frozenset({"file_limit", "missing", "oversized", "unsupported", "non_text", "unreadable"})
#: Errors of a tool that did not start.
_NOT_STARTED = re.compile(r"^sandbox: |\[WinError 2\]|\[Errno 2\]|command not found|verifier_unavailable", re.IGNORECASE)
_MOST_DETAILS = 1_500
_MOST_PATCH = 200_000


def keeps_work() -> bool:
    """The user's setting; a project has no say.  ``CODINGAGENT_ON_FAILURE`` decides for one run."""
    said = os.environ.get("CODINGAGENT_ON_FAILURE", "").strip().lower()
    if said in ("keep", "undo"):
        return said == "keep"
    try:
        from src.core import config_loader

        config = config_loader._load_config_file(config_loader._resolve_user_config_path())
        return not (isinstance(config, dict) and config.get("on_failure") == "undo")
    except Exception as exc:
        logger.debug("unfinished: user config not readable: %s", type(exc).__name__)
        return True


def set_aside_unchecked(results: Dict[str, Any]) -> None:
    """A check that could not run is no failure of the code: name it, and go on."""
    if not keeps_work():
        return
    for name, result in results.items():
        if not isinstance(result, dict) or result.get("status") != "error":
            continue
        gaps = result.get("unverified")
        if name == "security" and isinstance(gaps, Mapping) and gaps and set(gaps) <= _NOT_READ:
            reason = f"{sum(gaps.values())} file(s) could not be read: {', '.join(sorted(gaps))}"
            result.update(status="ok" if result.get("checked_files") else "skipped", unchecked=True, reason=reason)
            result.pop("error", None)
        elif name != "security" and _NOT_STARTED.search(str(result.get("error") or "")):
            result.update(status="skipped", unchecked=True, reason=str(result.get("hint") or result.pop("error")))
            result.pop("error", None)


def _details(result: Mapping[str, Any]) -> str:
    for key in ("tracebacks", "output", "stdout", "details", "errors", "syntax_errors", "summary", "error", "reason"):
        value = result.get(key)
        if value:
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1, default=str)
            return redact_secrets(text.strip())[-_MOST_DETAILS:]
    return "no details"


def _failures(results: Mapping[str, Any], reason: str) -> List[Dict[str, str]]:
    found = [
        {"check": str(name), "details": _details(result)}
        for name, result in results.items() if isinstance(result, Mapping) and result.get("status") in _FAILED
    ]
    if isinstance(results.get("error"), str):
        found.append({"check": "check", "details": redact_secrets(str(results["error"]))[-_MOST_DETAILS:]})
    if reason:
        found.append({"check": "run", "details": redact_secrets(reason)[:_MOST_DETAILS]})
    return found or [{"check": "run", "details": "The run ended before its work was checked."}]


def _changes(orchestrator: Any, root: Path) -> Tuple[List[str], str]:
    """Changed files that differ from before, and the change as a patch."""
    from src.core.orchestration.graph.untried_conditions import files_of_the_run

    names, patch = [], ""
    for name, before in files_of_the_run(orchestrator):
        path = root / name
        try:
            after = path.read_text(encoding="utf-8") if path.is_file() else None
        except (OSError, UnicodeError):
            names.append(name)
            continue
        if after == before:
            continue
        names.append(name)
        patch += "".join(
            line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
            for line in difflib.unified_diff(
                (before or "").splitlines(keepends=True), (after or "").splitlines(keepends=True),
                "/dev/null" if before is None else f"a/{name}", "/dev/null" if after is None else f"b/{name}",
            )
        )
    return names, redact_secrets(patch)[:_MOST_PATCH]


def _is_dangerous(results: Mapping[str, Any], names: List[str], root: Path) -> bool:
    """The security scan found something, or a file lies where the run may not write."""
    scan = results.get("security")
    if not isinstance(scan, Mapping):  # the run ended before the scan
        from src.core.security.static_scanner import scan_files_for_verification

        scan = scan_files_for_verification(names, root)
    if scan.get("status") in ("fail", "failed"):
        return True
    return bool(set(scan.get("unverified") or {}) & {"out_of_scope", "protected", "invalid_path"})


def _items(root: Path) -> List[Dict[str, Any]]:
    items = []
    for path in (root / _FOLDER).glob("*.json"):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(item, dict) and str(item.get("number")) == path.stem:
            items.append(item)
    return sorted(items, key=lambda item: int(item["number"]))


def _next_number(root: Path) -> int:
    used = [int(path.stem) for path in (root / _FOLDER).rglob("*.json") if path.stem.isdigit()]
    return max(used, default=0) + 1


def follow_up_task(item: Mapping[str, Any]) -> str:
    """The text of ``N.md``: whoever gets it needs nothing else."""
    files = "\n".join(f"- {name}" for name in item["files"])
    failures = "\n\n".join(f"### {entry['check']}\n\n{entry['details']}" for entry in item["failures"])
    return (
        f"{_START.format(number=item['number'])}\n\n"
        "An earlier run changed files for the task below and did not finish. Its changes are still in the files.\n\n"
        "1. Read the task and the changed files as they are now. They may have changed since.\n"
        "2. Review the change against the task. Keep what is right. Do not start over.\n"
        "3. Repair what is wrong or missing, and run the related checks.\n\n"
        f"## Task\n\n{item['task']}\n\n## Changed files\n\n{files}\n\n## What was wrong at the end\n\n{failures}\n"
    )


def _write(root: Path, item: Dict[str, Any], patch: str) -> None:
    folder = root / _FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stem = str(item["number"])
    (folder / f"{stem}.md").write_text(follow_up_task(item), encoding="utf-8")
    (folder / f"{stem}.patch").write_text(patch, encoding="utf-8")
    (folder / f"{stem}.json").write_text(json.dumps(item, indent=1, ensure_ascii=False), encoding="utf-8")


def keep_unfinished(orchestrator: Any, state: Mapping[str, Any], results: Mapping[str, Any], reason: str = "") -> bool:
    """Keep the files of the open step and note the work; ``False``: undo it as before."""
    if orchestrator is None or not keeps_work():
        return False
    try:
        root = Path(str(orchestrator.working_dir)).resolve()
        names, patch = _changes(orchestrator, root)
        if not names or _is_dangerous(results, names, root):
            return False
        task = str(state.get("task") or "")
        earlier = _FOLLOW_UP.match(task)
        item = next((one for one in _items(root) if earlier and one["number"] == int(earlier.group(1))), None)
        if item is None:
            item = {"number": _next_number(root), "task": redact_secrets(task), "files": [], "attempts": 0}
        item["files"] = sorted({*item["files"], *names})
        item["attempts"] = int(item.get("attempts") or 0) + 1
        item["failures"] = _failures(results, reason)
        item["when"] = datetime.datetime.now().isoformat(timespec="minutes")
        _write(root, item, patch)
        if orchestrator.commit_step_transaction() is False:
            return False
        setattr(orchestrator, _NOTE, (getattr(orchestrator, "_current_task_id", None), item))
        return True
    except Exception as exc:
        logger.warning("unfinished: the work could not be noted: %s", type(exc).__name__)
        return False


def closing_words(orchestrator: Any, final_state: Optional[Mapping[str, Any]], finished: bool) -> str:
    """What the user has to know below the answer, or ``""``.  Closes a follow-up that is done."""
    state = final_state or {}
    noted = getattr(orchestrator, _NOTE, None)
    if isinstance(noted, tuple) and noted[0] == getattr(orchestrator, "_current_task_id", None):
        item = noted[1]
        failed = ", ".join(entry["check"] for entry in item["failures"])
        return (
            f"**Not finished.** The changes are kept in {len(item['files'])} file(s): {', '.join(item['files'][:8])}. "
            f"Still wrong: {failed}.\n"
            f"Noted as unfinished work {item['number']} in `{(_FOLDER / str(item['number'])).as_posix()}.md`. "
            f"To go on: `/unfinished {item['number']}` or `codingagent --unfinished {item['number']}`."
        )
    words = []
    results = state.get("verification_result")
    if finished and isinstance(results, Mapping):
        words = [f"{name} was not checked ({entry.get('reason')})" for name, entry in results.items() if isinstance(entry, Mapping) and entry.get("unchecked")]
        old = [test for entry in results.values() if isinstance(entry, Mapping) for test in entry.get("preexisting_failures") or []]
        words += [f"these tests failed before the change and still fail: {', '.join(old[:10])}"] if old else []
    text = f"Please note: {'; '.join(words)}." if words else ""
    follow_up = _FOLLOW_UP.match(str(state.get("task") or ""))
    if finished and follow_up and close(Path(str(orchestrator.working_dir)), int(follow_up.group(1))):
        text += f"\nUnfinished work {follow_up.group(1)} is done."
    return text.strip()


def close(root: Path, number: int) -> bool:
    """Move the note to ``unfinished/done``."""
    folder = root / _FOLDER
    if not (folder / f"{number}.json").is_file():
        return False
    (folder / "done").mkdir(exist_ok=True)
    for ending in ("json", "md", "patch"):
        path = folder / f"{number}.{ending}"
        if path.is_file():
            path.replace(folder / "done" / path.name)
    return True


def overview(root: Path) -> str:
    """The list for the user."""
    items = _items(root)
    if not items:
        return "There is no unfinished work in this project."
    lines = ["Unfinished work:"]
    for item in items:
        task = " ".join(str(item["task"]).split())
        lines.append(
            f"  {item['number']}  {item.get('when', '')}  {task[:90]}{'...' if len(task) > 90 else ''}\n"
            f"     files: {', '.join(item['files'][:6])}   wrong: {', '.join(entry['check'] for entry in item['failures'])}"
        )
    lines.append(f"Go on with one: /unfinished N or codingagent --unfinished N. The whole text is in {_FOLDER.as_posix()}/N.md.")
    return "\n".join(lines)


def task_of(root: Path, number: str) -> Optional[str]:
    """The follow-up task with this number."""
    item = next((one for one in _items(root) if str(one["number"]) == number.strip()), None)
    return follow_up_task(item) if item else None


__all__ = ["SETTLEMENT", "close", "closing_words", "follow_up_task", "keep_unfinished", "keeps_work", "overview", "set_aside_unchecked", "task_of"]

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

import base64
import datetime
import difflib
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from src.core.io_utils import is_private_mode
from src.core.security.redaction import redact_secrets

logger = logging.getLogger(__name__)

SETTLEMENT = "kept_unfinished"
_FOLDER = Path(".codingAgent") / "unfinished"
_NOTE = "_unfinished_note"
_START = "Continue unfinished work {number} of this project."
_FOLLOW_UP = re.compile(r"^\s*Continue unfinished work (\d+) of this project\.")
_FAILED = ("fail", "failed", "error")
#: Reasons of the security scan that say nothing about the file itself.
_NOT_READ = frozenset({"missing", "oversized", "unsupported", "non_text", "unreadable"})
#: Errors of a tool that did not start.
_NOT_STARTED = re.compile(r"^sandbox: |\[WinError 2\]|\[Errno 2\]|command not found|verifier_unavailable|missing_toolchain", re.IGNORECASE)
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
            result.update(status="incomplete", unchecked=True, reason=reason)
            result.pop("error", None)
        elif name != "security" and _NOT_STARTED.search(str(result.get("error") or "")):
            error = str(result.pop("error"))
            missing = f"{str(result.get('command') or name).split(' ')[0]} is not installed" if error == "missing_toolchain" else error
            result.update(status="skipped", unchecked=True, error_code=error[:80], reason=str(result.get("hint") or result.get("reason") or missing))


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


def _for_notes(text: str) -> str:
    """*text* without secrets, also those that only the scanner knows, such as quoted sentences."""
    from src.core.security.static_scanner import _scan_secrets_in_text

    text = redact_secrets(text)
    bad = {finding.line for finding in _scan_secrets_in_text(text, "note")}
    return "".join(
        "[a line with a secret is left out]\n" if number in bad else line
        for number, line in enumerate(text.splitlines(keepends=True), 1)
    )


def _read(path: Path) -> Optional[str]:
    """The text with its line endings; ``None`` for a binary file."""
    raw = path.read_bytes()
    try:
        return None if b"\0" in raw else raw.decode("utf-8")
    except UnicodeError:
        return None


def _changes(orchestrator: Any, root: Path) -> Tuple[List[str], str]:
    """Changed files that differ from before, and the change as a patch without binary files."""
    manager, step = getattr(orchestrator, "rollback_manager", None), getattr(orchestrator, "_step_snapshot_id", None)
    if manager is None or not isinstance(step, str):
        return [], ""
    snapshots, _meta = manager._load_snapshot_data(step)
    names, patch = [], ""
    for item in snapshots or []:
        name, path = str(item.path).replace("\\", "/"), root / str(item.path)
        binary = getattr(item, "encoding", "utf-8") == "base64"
        try:
            after = _read(path) if path.is_file() else ""
        except OSError:
            after = None
        if binary or after is None:
            before_raw = base64.b64decode(item.content or "") if binary else str(item.content or "").encode()
            if not path.is_file() or path.read_bytes() != before_raw:
                names.append(name)
                patch += f"Binary file {_for_notes(name)} changed\n"
            continue
        before = str(item.content or "") if item.exists else ""
        if after == before and path.is_file() == bool(item.exists):
            continue
        names.append(name)
        shown = _for_notes(name)
        patch += "".join(
            line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
            for line in difflib.unified_diff(
                _for_notes(before).splitlines(keepends=True), _for_notes(after).splitlines(keepends=True),
                f"a/{shown}" if item.exists else "/dev/null", f"b/{shown}" if path.is_file() else "/dev/null",
            )
        )
    return names, patch[:_MOST_PATCH]


def _is_dangerous(orchestrator: Any, results: Mapping[str, Any], names: List[str], root: Path, scanned: bool) -> bool:
    """The security scan found something, or a file lies where the run may not write.

    An older scan says nothing about the files as they are now, so they are scanned again.
    """
    scan = results.get("security")
    if not scanned or not isinstance(scan, Mapping):
        from src.core.security.finding_baseline import preimage_texts
        from src.core.security.static_scanner import scan_files_for_verification

        scan = scan_files_for_verification(
            names, root, preimages=preimage_texts(orchestrator, names),
            confirmed_deletions=set(getattr(orchestrator, "_session_deleted_files", None) or ()),
        )
    if scan.get("status") in ("fail", "failed"):
        return True
    return bool(set(scan.get("unverified") or {}) & {"out_of_scope", "protected", "invalid_path"})


def _is_item(item: Any) -> bool:
    """Anybody can put a file there: anything else than a whole note is left out."""
    return (
        isinstance(item, dict) and type(item.get("number")) is int and isinstance(item.get("task"), str)
        and isinstance(item.get("files"), list) and all(isinstance(name, str) for name in item["files"])
        and isinstance(item.get("failures"), list)
        and all(isinstance(e, dict) and isinstance(e.get("check"), str) and isinstance(e.get("details"), str) for e in item["failures"])
    )


def _items(root: Path) -> List[Dict[str, Any]]:
    items = []
    for path in (root / _FOLDER).glob("*.json"):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if _is_item(item) and str(item["number"]) == path.stem:
            items.append(item)
    return sorted(items, key=lambda item: item["number"])


def _next_number(root: Path) -> int:
    used = [int(path.stem) for path in (root / _FOLDER).rglob("*.json") if path.stem.isascii() and path.stem.isdigit()]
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
    if folder.resolve() != root / _FOLDER:
        raise OSError("the folder for notes is a link")
    stem = str(item["number"])
    texts = {"md": follow_up_task(item), "patch": patch, "json": json.dumps(item, indent=1, ensure_ascii=False)}
    for ending, text in texts.items():
        # A new file takes the place of the old name: a link there keeps its own file.
        handle, name = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(name, folder / f"{stem}.{ending}")


def _note(root: Path, task: str, names: List[str], failures: List[Dict[str, str]], patch: str) -> Dict[str, Any]:
    earlier = _FOLLOW_UP.match(task)
    item = next((one for one in _items(root) if earlier and one["number"] == int(earlier.group(1))), None)
    if item is None:
        item = {"number": _next_number(root), "task": _for_notes(task), "files": [], "attempts": 0}
    item["files"] = sorted({*item["files"], *map(_for_notes, names)})
    item["attempts"] = int(item.get("attempts") or 0) + 1
    item["failures"] = failures
    item["when"] = datetime.datetime.now().isoformat(timespec="minutes")
    _write(root, item, patch)
    return item


def keep_unfinished(
    orchestrator: Any, state: Mapping[str, Any], results: Mapping[str, Any], reason: str = "", *,
    scanned: bool = False, cancelled: Callable[[], bool] = lambda: False,
) -> bool:
    """Keep the files of the open step and note the work; ``False``: undo it as before.

    *scanned*: the security scan in *results* has seen the files as they are now.
    """
    if orchestrator is None or not keeps_work():
        return False
    try:
        root = Path(str(orchestrator.working_dir)).resolve()
        names, patch = _changes(orchestrator, root)
        if not names or _is_dangerous(orchestrator, results, names, root, scanned):
            return False
        if cancelled() or orchestrator.commit_step_transaction() is False:
            return False
    except Exception as exc:
        logger.warning("unfinished: the work could not be kept: %s", type(exc).__name__)
        return False
    # The work is kept from here on.  Trouble with the note must not change that.
    item: Dict[str, Any] = {"number": 0, "files": names, "failures": _failures(results, reason)}
    if not is_private_mode():
        try:
            item = _note(root, str(state.get("task") or ""), names, item["failures"], patch)
        except Exception as exc:
            logger.warning("unfinished: the work could not be noted: %s", type(exc).__name__)
    setattr(orchestrator, _NOTE, (getattr(orchestrator, "_current_task_id", None), item))
    return True


def required_open(orchestrator: Any) -> List[str]:
    """S7: the required points that were still open when the run wanted to
    end, as texts for the note.  Empty while the run may end as done: the
    gate in ``quality_steps`` sets the flag after the second ask, and the
    settlement keeps the work as unfinished when it is set."""
    stored = getattr(orchestrator, "_security_required_open", None)
    if not (isinstance(stored, tuple) and stored[0] == getattr(orchestrator, "_step_snapshot_id", None)):
        return []
    return [str(text) for text in stored[1] or ()]


def closing_words(orchestrator: Any, final_state: Optional[Mapping[str, Any]], finished: bool) -> str:
    """What the user has to know below the answer, or ``""``.  Closes a follow-up that is done."""
    state = final_state or {}
    noted = getattr(orchestrator, _NOTE, None)
    if isinstance(noted, tuple) and noted[0] == getattr(orchestrator, "_current_task_id", None):
        item = noted[1]
        # "run" is no check that a person knows: say what it was instead.
        failed = "; ".join(entry["details"].strip().rstrip(".") if entry["check"] == "run" else entry["check"] for entry in item["failures"])
        return (
            f"**Not finished.** The changes are kept in {len(item['files'])} file(s): {', '.join(item['files'][:8])}. "
            f"Still wrong: {failed}."
        ) + (
            f"\nNoted as unfinished work {item['number']} in `{(_FOLDER / str(item['number'])).as_posix()}.md`. "
            f"To go on: `/unfinished {item['number']}` or `codingagent --unfinished {item['number']}`."
            if item["number"] else "\nThere is no note about it."
        )
    words = []
    results = state.get("verification_result")
    if finished and isinstance(results, Mapping):
        words = [f"{name} was not checked ({entry.get('reason')})" for name, entry in results.items() if isinstance(entry, Mapping) and entry.get("unchecked")]
        old = [test for entry in results.values() if isinstance(entry, Mapping) for test in entry.get("preexisting_failures") or []]
        words += [f"these tests failed before the change and still fail: {', '.join(old[:10])}"] if old else []
    text = f"Please note: {'; '.join(words)}." if words else ""
    follow_up = _FOLLOW_UP.match(str(state.get("task") or ""))
    if finished and follow_up:
        number = follow_up.group(1)
        if not _was_checked(state):
            text += f"\nUnfinished work {number} stays open: this run checked nothing. If it is done, close it with `/unfinished {number} done`."
        elif close(Path(str(orchestrator.working_dir)), int(number)):
            text += f"\nUnfinished work {number} is done."
    return text.strip()


def _was_checked(state: Mapping[str, Any]) -> bool:
    results = state.get("verification_result")
    return state.get("verification_passed") is True and isinstance(results, Mapping) and any(
        isinstance(entry, Mapping) and entry.get("status") == "ok" for name, entry in results.items() if name != "security"
    )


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


def answer(root: Path, words: str) -> Tuple[Optional[str], str]:
    """``(task to run, text to show)`` for ``/unfinished WORDS`` and ``--unfinished WORDS``."""
    number, _space, rest = words.strip().partition(" ")
    task = task_of(root, number) if number else None
    if task and rest.strip().lower() == "done":
        close(root, int(number))
        return None, f"Unfinished work {number} is closed.\n{overview(root)}"
    if task and not rest.strip():
        return task, ""
    return None, (f"There is no unfinished work {words.strip()}.\n" if number else "") + overview(root)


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
    lines.append(f"Go on with one: /unfinished N or codingagent --unfinished N. The whole text is in {_FOLDER.as_posix()}/N.md. /unfinished N done closes one.")
    return "\n".join(lines)


def task_of(root: Path, number: str) -> Optional[str]:
    """The follow-up task with this number."""
    item = next((one for one in _items(root) if str(one["number"]) == number.strip()), None)
    return follow_up_task(item) if item else None


__all__ = ["SETTLEMENT", "answer", "close", "closing_words", "follow_up_task", "keep_unfinished", "keeps_work", "overview", "required_open", "set_aside_unchecked", "task_of"]

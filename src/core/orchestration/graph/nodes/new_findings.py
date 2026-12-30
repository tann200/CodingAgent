"""A linter counts for a run only with what the run added (FE30-2).

A file with an unused import from last year made each correct change of that file "Not finished", and the
model was told to repair what nobody had asked for.  When ruff or ESLint complains, the text of the file
before the run is given to the same linter, under the same name so that the settings of the project hold.
A finding is old when the same rule said the same then, at least as often.

The failure stays as it is when the text before is not known, when the linter cannot be compared, and when
the task itself is about lint: then the old findings are the work.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.core.security.finding_baseline import workspace_key
from src.tools import verification_tools

_ABOUT_LINT = re.compile(r"\b(lint\w*|ruff|eslint|flake8|pylint|warnings?|unused|clean ?up|[EFWBCNS]\d{3,4})\b", re.IGNORECASE)
_TIMEOUT_S = 45
_MOST_SHOWN = 20

Finding = Dict[str, Any]


def _key(finding: Finding) -> tuple[str, str]:
    """The rule and its words, without numbers: a line that moved or grew is the same finding."""
    return str(finding.get("rule") or ""), re.sub(r"\d+", "#", str(finding.get("message") or ""))


def _ask(command: Sequence[str], workdir: Path, text: Optional[str] = None) -> Optional[List[Any]]:
    more: Dict[str, Any] = {} if text is None else {"input": text}
    try:
        done = verification_tools._run_subprocess(
            list(command), cwd=str(workdir), capture_output=True, text=True, check=False, timeout=_TIMEOUT_S, **more
        )
        out = done.stdout or ""
        found = json.loads(out[out.index("[") : out.rindex("]") + 1])
    except Exception:  # noqa: BLE001 -- no comparison: the failure stays
        return None
    return found if done.returncode in (0, 1) and isinstance(found, list) else None


def _ruff(workdir: Path, name: str, text: Optional[str]) -> Optional[List[Finding]]:
    how = ["--stdin-filename", name, "-"] if text is not None else ["--", name]
    found = _ask(["ruff", "check", "--no-cache", "--output-format", "json", *how], workdir, text)
    if found is None:
        return None
    return [
        {"rule": item.get("code"), "message": item.get("message"), "line": (item.get("location") or {}).get("row")}
        for item in found if isinstance(item, dict)
    ]


def _eslint(runner: Sequence[str], workdir: Path, name: str, text: Optional[str]) -> Optional[List[Finding]]:
    how = ["--stdin", "--stdin-filename", name] if text is not None else ["--", name]
    found = _ask([*runner, "--format=json", *how], workdir, text)
    if found is None:
        return None
    return [
        {"rule": item.get("ruleId"), "message": item.get("message"), "line": item.get("line")}
        for part in found if isinstance(part, dict) for item in part.get("messages") or [] if item.get("severity") == 2
    ]


def _added(now: List[Finding], before: List[Finding]) -> List[Finding]:
    left = Counter(_key(item) for item in before)
    new = []
    for item in now:
        if left[_key(item)] > 0:
            left[_key(item)] -= 1
        else:
            new.append(item)
    return new


def only_new_findings(
    result: Dict[str, Any], paths: Sequence[str], workdir: Path, before: Mapping[str, Optional[str]], task: str,
) -> Dict[str, Any]:
    """The *result* of ruff or ESLint for *paths*, judged by what the run added to them."""
    if result.get("status") != "fail" or not before or _ABOUT_LINT.search(task):
        return result
    command = str(result.get("command") or "").split()
    is_eslint = "eslint" in command
    runner = command[: command.index("eslint") + 1] if is_eslint else []
    new: List[str] = []
    old = 0
    for path in paths:
        if not Path(path).is_file():
            continue
        text = before.get(workspace_key(str(path), workdir) or "")
        now = _eslint(runner, workdir, str(path), None) if is_eslint else _ruff(workdir, str(path), None)
        if now is None:
            return result
        if not now:
            continue
        # A new file has no text before: all of its findings are new.
        then: Optional[List[Finding]] = []
        if text is not None:
            then = _eslint(runner, workdir, str(path), text) if is_eslint else _ruff(workdir, str(path), text)
        if then is None:
            return result
        added = _added(now, then)
        old += len(now) - len(added)
        name = workspace_key(str(path), workdir) or str(path)
        new += [f"{name}:{item.get('line')}: {item.get('rule')} {item.get('message')}" for item in added]
    if not old:
        return result
    if new:
        # Only these: a model that also sees the old ones repairs them.
        return {**result, "error": "\n".join(new[:_MOST_SHOWN]), "stdout": "", "errors": [], "summary": "", "old_findings": old}
    # Without the command: this pays no debt of a command that failed earlier.
    return {"status": "ok", "checked_files": len(paths), "errors": [], "old_findings": old}


def lint_of_the_project(
    result: Dict[str, Any], changed: Sequence[str], workdir: Path, before: Mapping[str, Optional[str]], task: str,
) -> Dict[str, Any]:
    """The same for ruff over the whole project: it reads each file alone, so files the run left alone have only old findings."""
    from src.core.orchestration.graph.nodes.verification_helpers import run_targeted_ruff

    files = [path for path in changed if str(path).endswith(".py")]
    if result.get("status") != "fail" or result.get("languages_checked") != ["python"] or not files or _ABOUT_LINT.search(task):
        return result
    checked = only_new_findings(run_targeted_ruff(files, workdir), files, workdir, before, task)
    return {key: value for key, value in checked.items() if key != "command"}


__all__ = ["lint_of_the_project", "only_new_findings"]

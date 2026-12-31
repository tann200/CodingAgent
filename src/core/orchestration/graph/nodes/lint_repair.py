"""D4 (FA26-F3): repair what only the linter complains about.

A finished change is sent back to the model, or undone, because of an
import in the wrong order.  ``ruff check --fix`` repairs that in a tenth
of a second, without a model.  This module does it once per verification,
after all results are there, and only when the linter is the **only**
check that failed and security is ``ok`` with nothing left unread — a
repair must never be a way around a failed, unrun or incomplete security
scan.

Safe fixes only (never ``--unsafe-fixes``), on the ``.py`` files this run
changed, in the open step so an undo takes the repair back too.  A file
the user had already changed by hand since the run is left alone
(``version_matches``).  Afterwards all checks run again and only the new
results count: when a check that was green is now red, the text from
before the repair is put back byte for byte.  The files are known to the
model as before (``remember_file_version(..., written=True)``), and the
receipt says ``ruff repaired N file(s)``.  What is left in a file the
run made and the task does not name becomes a note, not a failure; in a
source file that existed before it still fails.
"""

from __future__ import annotations

import difflib
import logging
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from src.core.orchestration.graph.nodes.new_findings import only_new_findings
from src.core.orchestration.graph.untried_conditions import added_lines
from src.core.orchestration.graph.nodes.verification_helpers import (
    check_targeted_python_syntax,
    discover_targeted_pytest_files,
    run_targeted_ruff,
)
from src.core.security.finding_baseline import preimage_texts, workspace_key
from src.core.security.static_scanner import scan_files_for_verification
from src.tools import verification_tools
from src.tools.guardrails import remember_file_version, version_matches
from src.tools.tools_config import is_autonomous

logger = logging.getLogger(__name__)

#: The same timeout the linter check itself uses.
_TIMEOUT_S = 45
#: A status that is a failure.
_FAILED = ("fail", "failed", "error")


def _failed_checks(results: Mapping[str, Any]) -> List[str]:
    """The keys of *results* whose check failed."""
    return [
        key
        for key, val in results.items()
        if isinstance(val, Mapping) and val.get("status") in _FAILED
    ]


def _security_is_complete(results: Mapping[str, Any]) -> bool:
    """Security ``ok`` with nothing left unread (D4 item 1).

    A repair must not be a way around security: it never runs when
    security failed, did not run, or is incomplete.
    """
    sec = results.get("security")
    return isinstance(sec, Mapping) and sec.get("status") == "ok" and not sec.get("unverified")


def _py_targets(workdir: Path, changed: Iterable[str]) -> List[Tuple[str, Path]]:
    """The ``(as the session recorded it, on disk)`` ``.py`` files of this run."""
    out: List[Tuple[str, Path]] = []
    seen: set = set()
    for raw in changed:
        text = str(raw or "")
        if not text.endswith(".py"):
            continue
        path = Path(text)
        if not path.is_absolute():
            path = workdir / path
        if text not in seen and path.is_file():
            seen.add(text)
            out.append((text, path))
    return out


def _hand_edited(orch: Any, raw: str, path: Path) -> bool:
    """Whether the file changed since the session last saw it (D4 item 3).

    A file the user had already changed by hand since the run is left
    alone: the repair must not overwrite their work.
    """
    return not (version_matches(orch, raw) or version_matches(orch, str(path.resolve())))


def _ruff_fix(workdir: Path, paths: Sequence[Path]) -> Tuple[List[Path], Dict[Path, bytes]]:
    """``ruff check --fix`` — safe fixes only — and the files it changed.

    Returns ``(repaired, before)``.  *before* holds every file's bytes so
    a repair that breaks a test can be put back byte for byte.  Empty
    *repaired* when ruff is not there, did not run, or changed nothing:
    an unused variable is not touched by a safe fix, and that finding
    goes to the model as today.
    """
    before: Dict[Path, bytes] = {}
    for path in paths:
        try:
            before[path] = path.read_bytes()
        except OSError:
            continue
    if not before or not shutil.which("ruff"):
        return [], before
    try:
        proc = verification_tools._run_subprocess(
            ["ruff", "check", "--fix", *[str(p) for p in before]],
            cwd=str(workdir),
            capture_output=True,
            text=True,
            check=False,
            timeout=_TIMEOUT_S,
        )
    except Exception:
        return [], before
    if verification_tools.program_not_visible(proc) or proc.returncode not in (0, 1):
        return [], before
    repaired: List[Path] = []
    for path, raw in before.items():
        try:
            if path.read_bytes() != raw:
                repaired.append(path)
        except OSError:
            continue
    return repaired, before


def _of_the_user(repaired: Sequence[Path], before: Mapping[Path, bytes], orch: Any, workdir: Path) -> List[Path]:
    """The files in which the repair also changed lines that this run did not write.

    ``ruff --fix`` repairs everything it finds.  In an old file it takes out
    imports that were there for years: nobody asked for that, and it hides the
    change of the task in the diff.
    """
    foreign: List[Path] = []
    for path in repaired:
        old = preimage_texts(orch, [str(path)]).get(workspace_key(str(path), workdir) or str(path))
        if old is None:
            continue  # the run made this file: every line is its own
        mine = before[path].decode("utf-8", "replace").splitlines()
        now = path.read_text(encoding="utf-8", errors="replace").splitlines()
        own = added_lines(old, "\n".join(mine))
        touched = {
            number + 1
            for tag, start, end, _a, _b in difflib.SequenceMatcher(None, mine, now, autojunk=False).get_opcodes()
            if tag in ("replace", "delete")
            for number in range(start, end)
            if mine[number].strip()
        }
        if touched - own:
            foreign.append(path)
    return foreign


def _rerun_tests(workdir: Path, session_modified: Iterable[str]) -> Dict[str, Any]:
    """Run the tests again, plainly: no pre-existing masking, no cache.

    The repair asks one question — did the fix break a test that was
    green?  The pre-existing-failure comparison of ``run_targeted_tests``
    is for the original verification, not for this.
    """
    targeted = discover_targeted_pytest_files(list(session_modified), workdir)
    if targeted:
        return verification_tools.run_tests(str(workdir), test_files=targeted)
    return verification_tools.run_tests(str(workdir), use_last_failed=False)


def _rerun_checks(
    results: Mapping[str, Any],
    orch: Any,
    workdir: Path,
    task: str,
    paths: Sequence[Path],
    session_modified: Iterable[str],
) -> Dict[str, Any]:
    """All checks again; only the new results count (D4 item 4)."""
    names = [str(path) for path in paths]
    before = preimage_texts(orch, names)
    fresh: Dict[str, Any] = {}
    fresh["syntax"] = check_targeted_python_syntax(names)
    fresh["linter"] = only_new_findings(
        run_targeted_ruff(names, workdir), names, workdir, before, task
    )
    old_tests = results.get("tests")
    if isinstance(old_tests, Mapping) and old_tests.get("status") == "ok":
        fresh["tests"] = _rerun_tests(workdir, session_modified)
    if isinstance(results.get("security"), Mapping):
        fresh["security"] = scan_files_for_verification(
            names,
            workdir,
            require_complete=is_autonomous(),
            preimages=before,
            confirmed_deletions=set(getattr(orch, "_session_deleted_files", None) or ()),
        )
    return fresh


def _turned_red(old: Mapping[str, Any], fresh: Mapping[str, Any]) -> bool:
    """Whether a check that was green is now red (D4 trap)."""
    for key, new in fresh.items():
        was = old.get(key)
        if not isinstance(was, Mapping):
            continue  # it was not run before, so it was not green
        was_green = was.get("status") not in _FAILED
        now_red = isinstance(new, Mapping) and new.get("status") in _FAILED
        if was_green and now_red:
            return True
    return False


def _restore(repaired: Sequence[Path], before: Mapping[Path, bytes]) -> None:
    """Put the text from before the repair back, byte for byte."""
    for path in repaired:
        raw = before.get(path)
        if raw is None:
            continue
        try:
            path.write_bytes(raw)
        except OSError:
            continue


def _leftover_note(results: Dict[str, Any], orch: Any, workdir: Path, task: str) -> None:
    """D4 item 5: what is left in a file the run made and the task does
    not name becomes a note, not a failure.  In a source file that
    existed before it still fails."""
    linter = results.get("linter")
    if not isinstance(linter, Mapping) or linter.get("status") not in _FAILED:
        return
    files: List[str] = []
    lines: List[str] = []
    for line in str(linter.get("error") or "").splitlines():
        line = line.strip()
        if not line:
            continue
        lines.append(line)
        name = line.split(":", 1)[0].strip()
        if name and name not in files:
            files.append(name)
    if not files:
        return
    task_low = task.lower()
    for name in files:
        rel = workspace_key(name, workdir) or name
        pre = preimage_texts(orch, [name]).get(rel)
        existed_before = pre is not None
        leaf = Path(name)
        named = (
            name.lower() in task_low
            or leaf.name.lower() in task_low
            or leaf.stem.lower() in task_low
        )
        if existed_before or named:
            return  # a file that existed before, or that the task names, still fails
    results["linter"] = {
        **dict(linter),
        "status": "ok",
        "hint": "left, and the task does not name the file: " + "; ".join(lines[:5]),
    }


def repair_lint_only(
    results: Dict[str, Any],
    orch: Any,
    workdir: Path,
    task: str,
    changed: Iterable[str],
    session_modified: Iterable[str],
    cancelled: Callable[[], bool],
) -> Optional[Dict[str, Any]]:
    """Repair a linter-only failure without a model; return the receipt.

    Returns ``None`` when the repair does not run (the gate is not met,
    nothing was repaired, or a check that was green turned red) — the
    failure then stands and goes to the model as today.
    """
    linter = results.get("linter")
    if not isinstance(linter, Mapping) or linter.get("status") not in _FAILED:
        return None
    if "error" in results or _failed_checks(results) != ["linter"]:
        return None  # an exception, or another check failed too: not touched
    if not _security_is_complete(results):
        return None
    if cancelled():
        return None
    pairs = [(raw, path) for raw, path in _py_targets(workdir, changed)
             if not _hand_edited(orch, raw, path)]
    if not pairs:
        return None
    paths = [path for _raw, path in pairs]
    repaired, before = _ruff_fix(workdir, paths)
    if not repaired:
        # Nothing a safe fix can touch (an unused variable, say): what is
        # left may still become a note (D4 item 5), and otherwise the
        # failure stands and goes to the model as today.
        _leftover_note(results, orch, workdir, task)
        return None
    foreign = _of_the_user(repaired, before, orch, workdir)
    if foreign:
        _restore(foreign, before)
        repaired = [path for path in repaired if path not in foreign]
        if not repaired:
            return None  # the model repairs its own line and leaves the others
    if cancelled():
        _restore(repaired, before)
        return None
    fresh = _rerun_checks(results, orch, workdir, task, paths, session_modified)
    if _turned_red(results, fresh):
        _restore(repaired, before)
        return None
    results.update(fresh)
    for raw, path in pairs:
        if path in repaired:
            remember_file_version(orch, raw, written=True)
    _leftover_note(results, orch, workdir, task)
    names = [workspace_key(raw, workdir) or raw for raw, path in pairs if path in repaired]
    receipt: Dict[str, Any] = {
        "status": "ok",
        "repaired": names,
        "hint": f"ruff repaired {len(names)} file{'s' if len(names) != 1 else ''}",
    }
    results["lint_repair"] = receipt
    return receipt


__all__ = ["repair_lint_only"]

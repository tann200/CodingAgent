"""FA26-15: do not reject an edit for test failures that existed before it.

When verification tests fail, the same test files run twice more through one
small launcher: once in the workspace, once in a temporary copy that holds the
PRE-EDIT content of every file the session changed (from the step journal).  A
failure is old only if the same test failed there with the same error.

Fail closed -- the original failing result is kept -- whenever:

* any failure is new, or its error changed, or it cannot be compared;
* a changed file has no pre-edit content (missing journal entry);
* the copy imported project code from the real workspace;
* the failing test was changed by the session or is named in the task, or the task
  asks for tests that pass (FA26-63);
* it is the first verification failure of the run: the agent is told first, except
  when the only cause is a package that is not installed (FA26-53).

Accepted failures are reported as ``skipped``, never ``ok``: a skipped check
pays no red->green validation debt and is not shown as a passed check.

The same check on the same files runs once per run (N3): while every file in
the workspace, the journal, the modified set and the task are unchanged, the
test run and the pre-edit comparison are answered from a cache keyed on
content hashes; the decision is made on every call.  Without an orchestrator
there is no cache.

Known limit: the journal covers the current step.  A failure introduced by an
earlier, already committed step in the same file counts as old.  The cache
covers the workspace files, the journal and the task, and ends with every
command of the model, because a command can install a package.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from src.core.security.finding_baseline import (
    DIRECTORY_MARKER,
    journal_entries_for_session,
    workspace_key,
)
from src.tools import verification_tools

logger = logging.getLogger(__name__)

_TIMEOUT_S = 120
_MAX_FILES = 20_000
_MAX_BYTES = 500_000_000
_CACHE_DIRS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"})
_NOT_COPIED = _CACHE_DIRS | {
    ".git", ".hg", ".venv", "venv", "node_modules", ".tox", ".nox",
    ".codingAgent", ".codingagent",
}

# Runs inside the test interpreter.  argv: root, workspace, marker, test files.
_LAUNCHER = r'''
import json, os, sys
root, workspace, marker = (os.path.realpath(p) if i < 2 else p for i, p in enumerate(sys.argv[1:4]))
os.chdir(root)
# Before any installed copy: an editable install points at the edited workspace.
# The sandbox drops PYTHONPATH, so set it here; tests may start subprocesses.
paths = [p for p in (root, os.path.join(root, "src")) if os.path.isdir(p)]
sys.path[:0] = paths
os.environ["PYTHONPATH"] = os.pathsep.join(paths)
import pytest
fails = {}
def note(report):
    longrepr = report.longrepr
    crash = getattr(longrepr, "reprcrash", None)
    text = crash.message if crash is not None else "\n".join(
        line for line in str(longrepr).splitlines() if line.startswith("E "))
    fails[report.nodeid + "|" + str(getattr(report, "when", "collect"))] = str(text)[:4000]
class Recorder:
    def pytest_runtest_logreport(self, report):
        if report.failed:
            note(report)
    def pytest_collectreport(self, report):
        if report.failed:
            note(report)
code = int(pytest.main(["-q", "--tb=short", "-p", "no:cacheprovider", "-p", "no:xdist",
                        "--rootdir=" + root, "--confcutdir=" + root, "--", *sys.argv[4:]],
                       plugins=[Recorder()]))
def inside(path, parent):
    return os.path.normcase(path).startswith(os.path.normcase(parent) + os.sep)
leaked = []
for module in list(sys.modules.values()):
    origin = getattr(module, "__file__", None)
    if not isinstance(origin, str):
        continue
    origin = os.path.realpath(origin)
    if (inside(origin, workspace) and not inside(origin, root)
            and not inside(origin, os.path.realpath(sys.prefix)) and "site-packages" not in origin):
        leaked.append(origin)
print("\n" + marker + json.dumps({"code": code, "fails": fails, "leaked": leaked[:5]}), flush=True)
'''


def _cache_store(orch: Any) -> Optional[Dict[str, Any]]:
    """The per-run cache of the expensive check pair; None without an orch."""
    if orch is None:
        return None
    store = getattr(orch, "_targeted_test_cache", None)
    if isinstance(store, dict):
        return store
    store = {}
    try:
        orch._targeted_test_cache = store
    except Exception:
        return None
    return store


def _what_commands_can_change(orch: Any) -> str:
    """The run, and how many commands it has run: ``pip install`` changes no file that is hashed here."""
    trace = getattr(orch, "_execution_trace_buffer", None)
    entries = trace if isinstance(trace, list) else []
    commands = sum(1 for entry in entries if isinstance(entry, dict) and "bash" in str(entry.get("tool")))
    return f"{getattr(orch, '_lifecycle_run_seq', 0)}|{commands}|"


def _verdict_fingerprint(
    orch: Any, workdir: Path, targeted: Sequence[str], modified: List[str], task: str,
) -> Optional[str]:
    """Content hash of everything the check pair reads; None means run always.

    N3: a cache that can answer for changed files is not allowed, so the key
    covers every file's content in the workspace, the journal, the task, the
    targeted and the modified sets.  A symlink, an unreadable file or a
    workspace over the copy limits refuses the cache — the check runs as before.
    """
    digest = hashlib.sha256()
    digest.update(_what_commands_can_change(orch).encode())
    digest.update(task.encode("utf-8", "replace"))
    digest.update(b"\x00")
    for item in sorted({str(p) for p in targeted} | {str(p) for p in modified}):
        digest.update(item.encode("utf-8", "replace"))
        digest.update(b"\x00")
    try:
        journal = journal_entries_for_session(orch)
    except Exception:
        journal = {}
    for key in sorted(journal):
        entry = journal[key]
        content = str(entry.get("content") or "")
        digest.update(
            f"{key}|{entry.get('exists')}|{entry.get('encoding')}|{len(content)}".encode(
                "utf-8", "replace"
            )
        )
        digest.update(hashlib.sha256(content.encode("utf-8", "replace")).digest())
    # The last-failed cache decides which tests run only in last-failed mode;
    # in targeted mode the first run writes it and the fingerprint must not
    # move because of that write.
    if not targeted:
        lastfailed = workdir / ".pytest_cache" / "v" / "cache" / "lastfailed"
        try:
            if lastfailed.is_file():
                digest.update(b"lastfailed|")
                digest.update(lastfailed.read_bytes())
        except OSError:
            return None
    count = total = 0
    try:
        for current, dirs, names in os.walk(workdir):
            dirs[:] = [name for name in dirs if name not in _NOT_COPIED]
            for name in [*dirs, *names]:
                if (Path(current) / name).is_symlink():
                    return None
            for name in names:
                source = Path(current) / name
                try:
                    if not source.is_file():
                        continue
                    raw = source.read_bytes()
                except OSError:
                    return None
                count += 1
                total += len(raw)
                if count > _MAX_FILES or total > _MAX_BYTES:
                    return None
                digest.update(
                    source.relative_to(workdir).as_posix().encode("utf-8", "replace")
                )
                digest.update(b"\x00")
                digest.update(hashlib.sha256(raw).digest())
    except OSError:
        return None
    return digest.hexdigest()


def run_targeted_tests(
    orch: Any,
    workdir: Path,
    targeted: Sequence[str],
    *,
    session_modified: Iterable[str],
    task: str,
    recoveries: int,
    cancelled: Callable[[], bool],
) -> Dict[str, Any]:
    """Run the targeted (or last-failed) tests, comparing failures with the pre-edit code.

    The expensive pair — the test run and the pre-edit comparison — is answered
    from the per-run cache while every file, the journal, the modified set and
    the task are unchanged (N3).  The decision below is made on every call.
    """
    store = _cache_store(orch)
    modified = list(session_modified)
    fingerprint = _verdict_fingerprint(orch, workdir, targeted, modified, task)
    cached = store.get(fingerprint) if store is not None and fingerprint else None
    result: Dict[str, Any]
    old: Optional[Dict[str, List[str]]]
    if cached is not None:
        result = dict(cached[0])
        cached_old = cached[1]
        old = cached_old if isinstance(cached_old, dict) else {}
    else:
        if targeted:
            result = verification_tools.run_tests(str(workdir), test_files=list(targeted))
        else:
            result = verification_tools.run_tests(str(workdir), use_last_failed=True)
        old = {}
        comparison_done = False
        if (
            result.get("status") == "fail"
            and result.get("returncode") in (1, 2)
            and not cancelled()
        ):
            try:
                old = _old_failures(
                    orch, workdir.resolve(), targeted, modified, task,
                    int(result.get("failed") or 0), cancelled,
                )
                comparison_done = True
            except Exception as exc:
                logger.warning(
                    "pre-edit test comparison unavailable (failures block): %s",
                    type(exc).__name__,
                )
        worth_caching = (
            result.get("status") != "fail"
            or result.get("returncode") not in (1, 2)
            or comparison_done
        )
        if store is not None and fingerprint and worth_caching:
            store[fingerprint] = (dict(result), old)
    # 1 = tests failed, 2 = collection errors.  Anything else is not comparable.
    if result.get("status") != "fail" or result.get("returncode") not in (1, 2) or cancelled():
        return result
    if not old:
        return result
    tests = list(old)
    names = ", ".join(tests[:10]) + (f" (+{len(old) - 10} more)" if len(old) > 10 else "")
    if recoveries < 1 and not all(_needs_a_package(error, workdir) for errors in old.values() for error in errors):
        return {
            **result,
            "preexisting_failures": tests[:50],
            "error": (
                f"{len(old)} test failure(s) are the same without your edits: {names}. "
                "If any of them is the bug you were asked to fix, your fix does not work yet: fix it. "
                "If they are unrelated, leave them alone and finish."
            ),
        }
    return {
        "status": "skipped",
        "reason": f"{len(old)} failure(s) already existed before the edit: {names}",
        "command": result.get("command"),
        "returncode": result.get("returncode"),
        "preexisting_failures": tests[:50],
    }


def _old_failures(
    orch: Any, workdir: Path, targeted: Sequence[str], modified: List[str],
    task: str, failed_count: int, cancelled: Callable[[], bool],
) -> Dict[str, List[str]]:
    """Return ``{test id: errors}`` if ALL failures are old, else nothing."""
    if targeted:
        keys = [workspace_key(str(path), workdir) for path in targeted]
        files = [key for key in keys if key is not None]
        if len(files) != len(keys):
            return {}
    else:
        from src.tools._last_failed import last_failed_test_files

        files = last_failed_test_files(workdir)
    changed: Dict[str, Any] = {}
    journal = journal_entries_for_session(orch)
    for path in modified:
        key = workspace_key(str(path), workdir)
        if key is None:
            return {}
        if _CACHE_DIRS.intersection(Path(key).parts):
            continue
        if key not in journal:
            return {}  # e.g. changed by a shell command: no pre-edit content
        changed[key] = journal[key]
    if not files or not changed:
        return {}

    now = _run(workdir, workdir, files)
    if now is None or not now or cancelled():
        return {}
    tests = sorted({key.split("|", 1)[0] for key in now})
    if len(tests) < failed_count:
        return {}  # flaky: the repeat run does not show every failure
    if any(_must_count(test, changed, task) for test in tests):
        return {}

    private_dir = workdir / ".codingAgent"
    created_private_dir = not private_dir.exists()
    private_dir.mkdir(exist_ok=True)
    copy = Path(tempfile.mkdtemp(prefix="before-", dir=private_dir))
    try:
        if not _build_copy(workdir, copy, changed) or cancelled():
            return {}
        present = [name for name in files if (copy / name).is_file()]
        before = _run(copy, workdir, present) if present else None
    finally:
        shutil.rmtree(copy, ignore_errors=True)
        if created_private_dir:
            try:
                private_dir.rmdir()
            except OSError:
                logger.debug("private directory kept: not empty")
    if before is None:
        return {}
    if any(not error or before.get(key) != error for key, error in now.items()):
        return {}
    errors: Dict[str, List[str]] = {}
    for key, error in sorted(now.items()):
        errors.setdefault(key.split("|", 1)[0], []).append(error)
    return errors


def _needs_a_package(error: str, workdir: Path) -> bool:
    """The error is a missing module, and that module is no part of this project."""
    match = re.search(r"No module named ['\"]([\w.]+)['\"]", error)
    if match is None:
        return False
    top = match.group(1).split(".", 1)[0]
    places = (workdir, workdir / "src", workdir / "lib")
    return not any((place / top).exists() or (place / f"{top}.py").exists() for place in places)


_WANTS_GREEN_TESTS = re.compile(
    r"\b(?:tests?|suite)\b[^.\n]{0,40}\b(?:pass(?:es|ing)?|green|succeed\w*)\b|\b(?:passing|green)\b[^.\n]{0,20}\b(?:tests?|suite)\b|\b(?:fix|repair)\b[^.\n]{0,30}\b(?:failing |broken )?tests?\b(?! ?data)",
    re.IGNORECASE,
)


def _must_count(test_id: str, changed: Dict[str, Any], task: str) -> bool:
    """True for tests the session changed or the task names: these never count as old."""
    test_file = test_id.split("::", 1)[0]
    if test_file in changed or _WANTS_GREEN_TESTS.search(task):
        return True
    names = {Path(test_file).name, Path(test_file).stem}
    if "::" in test_id:
        names.add(test_id.split("[", 1)[0].rsplit("::", 1)[-1])
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", task) for name in names if name)


def _build_copy(workdir: Path, copy: Path, changed: Dict[str, Any]) -> bool:
    """Copy the workspace and put the pre-edit content back.  False if it is too large."""
    count = size = 0
    for current, dirs, names in os.walk(workdir):
        dirs[:] = [name for name in dirs if name not in _NOT_COPIED]
        target_dir = copy / Path(current).relative_to(workdir)
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in [*dirs, *names]:
            source = Path(current) / name
            if source.is_symlink():
                return False  # a link can lead back to the edited files
            if name in dirs or not source.is_file():
                continue
            count += 1
            size += source.stat().st_size
            if count > _MAX_FILES or size > _MAX_BYTES:
                return False
            shutil.copy2(source, target_dir / name)
    for key, entry in changed.items():
        target = copy / key
        if not entry["exists"]:
            target.unlink(missing_ok=True)
            continue
        content = entry["content"]
        if not isinstance(content, str) or content == DIRECTORY_MARKER:
            return False
        raw = base64.b64decode(content) if entry["encoding"] == "base64" else content.encode("utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    return True


def _run(root: Path, workspace: Path, files: Sequence[str]) -> Optional[Dict[str, str]]:
    """Run *files* below *root*; ``{test id|phase: error}``, or None if not comparable."""
    command, env = verification_tools._resolve_pytest_command_and_env(str(workspace))
    if command is None or command[1:] != ["-m", "pytest"]:
        return None
    marker = "CA-BASELINE-" + secrets.token_hex(8)
    # cwd stays the workspace: it is the sandbox's writable root and holds .venv.
    proc = verification_tools._run_subprocess(
        [command[0], "-c", _LAUNCHER, str(root), str(workspace), marker, *files],
        cwd=workspace, env=env, capture_output=True, text=True, check=False, timeout=_TIMEOUT_S,
    )
    lines = [line for line in (proc.stdout or "").splitlines() if line.startswith(marker)]
    if len(lines) != 1:
        return None
    data = json.loads(lines[0][len(marker):])
    if data["leaked"] or data["code"] not in (0, 1, 2):
        return None
    return {key: _normalize(error, root, workspace) for key, error in data["fails"].items()}


def _normalize(error: str, root: Path, workspace: Path) -> str:
    """Remove what differs between two runs of the same failure: paths and addresses."""
    for base in (root, workspace):
        plain = str(base)
        for form in (plain.replace("\\", "\\\\"), plain, base.as_posix()):
            error = error.replace(form, "<ws>")
    error = re.sub(r"0x[0-9a-fA-F]+", "0x", error)
    return re.sub(r"pytest-\d+", "pytest-N", error).strip()


__all__ = ["run_targeted_tests"]

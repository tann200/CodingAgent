"""SM-3 candidate 3 — repository-test evidence before a completion.

The contract gap: a MUTATING completion requires that files changed, but
nothing requires that the repository's own tests were ever run.  A run
could complete on scratch verification alone — the rerun of 2027-01-01
showed the family's edge: 4497 r1's early phase was scratch-only
(``t4497.py``, ``t4497_indirect.py``); one declaration earlier, the
contract would have accepted it.  The completed-cell review refined the
target — every completed bench run DID run repository tests, and their
failures were semantic (SM-5 territory) — so the check closes the two
provable shapes instead:

* **A** — no pytest execution appears in the run journal at all;
* **B** — every pytest execution targeted only files the session created
  (directory and full-suite targets count as repository evidence: they
  cannot be scratch-only).

The evidence is the run journal (every tool call it finished) reconciled
against the change log's created entries — both are production records,
both absent in private mode, where the check stays silent.  Anything the
records cannot prove keeps it silent too: an unclassifiable target counts
as repository evidence, not as scratch.

Like the SM-6 finish check and the zero-net-change nudge, it rides the
append-only path: sent once per run, never fails the run, and the model
may finish again — the second declaration is accepted.
"""

from __future__ import annotations

import json
import logging
import shlex
from pathlib import Path
from typing import Any, List, Optional, Set

logger = logging.getLogger(__name__)

#: Cap on the scratch files named in the message (the list stays short).
_MAX_NAMED_FILES = 3

_PYTEST_SUFFIXES = frozenset({".py", ".pyi"})

#: Shell separators that end a pytest invocation's target list.
_SEPARATORS = frozenset({
    ";", "&&", "||", "|", ">", ">>", "2>&1", "2>", "2>>", "<", "<<",
})

#: Directories the test-file search skips (noise, not the repository).
_SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules",
    "__pycache__", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "dist", "build", ".eggs", "site-packages", ".codingagent",
})

#: Cap on directories the search visits: a huge repository stays silent
#: rather than walking forever (no proof found -> no nudge, the same
#: fail-open-on-evidence direction as the private-mode silence).
_MAX_WALK_DIRS = 4000


def _repository_has_tests(base: Path) -> bool:
    """Whether the workspace holds the repository's own tests.

    The nudge asks for *the repository's own tests*; a workspace that
    holds none cannot satisfy the ask, so the check stays silent.  The
    2027-01-01 full run pinned the need: the e2e smoke workspaces hold
    no test files, and an unsatisfiable nudge consumed turns they never
    budgeted.  Bounded and best-effort: noise directories are skipped
    and the walk is capped.
    """
    import os

    visited = 0
    for _root, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d.lower() not in _SKIP_DIRS]
        visited += 1
        if visited > _MAX_WALK_DIRS:
            return False
        for name in filenames:
            low = name.lower()
            if low.endswith(".py") and (
                low.startswith("test_") or low.endswith("_test.py")
            ):
                return True
    return False


def _normalized_key(raw: Any, base: Path) -> str:
    """One comparable key for a path: absolute, resolved, best-effort."""
    text = str(raw or "").strip()
    if not text:
        return ""
    path = Path(text)
    if not path.is_absolute():
        path = base / path
    try:
        path = path.resolve()
    except OSError:
        pass
    return str(path)


def _created_paths(base: Path) -> Set[str]:
    """Absolute keys of the files the session created (change log).

    A created path is one the session brought into existence — a scratch
    test file by definition.  Never raises: an unreadable or missing
    journal yields an empty set (nothing is proven scratch).
    """
    from src.core.orchestration.change_log import read_change_log

    out: Set[str] = set()
    try:
        entries = read_change_log(base)
    except Exception:
        return out
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("change") or "") == "created":
            key = _normalized_key(entry.get("path"), base)
            if key:
                out.add(key)
    return out


def _latest_journal(base: Path) -> Optional[Path]:
    """The newest run journal under the agent-context runs directory.

    Journal names are timestamp-ordered and the current run is never
    pruned, so the newest name is the running one.  ``None`` when there
    is no journal (private mode writes none): the check has no proof and
    stays silent.
    """
    from src.core.orchestration.run_journal import runs_dir

    try:
        directory = runs_dir(base)
        if directory is None or not directory.is_dir():
            return None
        candidates = sorted(
            p for p in directory.iterdir() if p.suffix == ".jsonl" and p.is_file()
        )
    except OSError:
        return None
    return candidates[-1] if candidates else None


def _is_pytest_token(token: str) -> bool:
    stripped = token.strip("'\"")
    base = stripped.replace("\\", "/").rsplit("/", 1)[-1]
    return base in ("pytest", "pytest.exe")


def _is_separator(token: str) -> bool:
    if token in _SEPARATORS:
        return True
    if token.startswith(("2>", "&>")):
        return True
    return bool(token) and set(token) <= set(";&|<>")


def _targets_of(command: str) -> List[str]:
    """The target tokens of every pytest invocation in *command*.

    Tokens after each pytest invocation up to a shell separator; flags
    and their values are skipped (``--ignore=...`` hides a path, it does
    not name one the run targeted).  Best-effort by design: the verdict
    only fires when every target it finds is a session-created file, so a
    missed target costs a silence, never a wrong nudge.
    """
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    out: List[str] = []
    i = 0
    while i < len(tokens):
        if _is_pytest_token(tokens[i]):
            i += 1
            while i < len(tokens) and not _is_separator(tokens[i]):
                if not tokens[i].startswith("-"):
                    out.append(tokens[i].strip("'\""))
                i += 1
        else:
            i += 1
    return out


def _path_like(token: str) -> bool:
    stripped = token.strip("'\"").strip()
    if not stripped or stripped.startswith("-"):
        return False
    if "/" in stripped or "\\" in stripped or "::" in stripped:
        return True
    return Path(stripped).suffix.lower() in _PYTEST_SUFFIXES


def _latest_journal_commands(journal: Path) -> List[str]:
    """The journal's tool-call commands that invoke pytest, in order."""
    cmds: List[str] = []
    try:
        lines = journal.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return cmds
    for line in lines:
        line = line.strip()
        if not line or '"tool_call"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("event") != "tool_call":
            continue
        args = entry.get("args")
        if not isinstance(args, dict):
            continue
        command = str(args.get("command") or "")
        if command and any(_is_pytest_token(t) for t in command.split()):
            cmds.append(command)
    return cmds


def _message(scratch: List[str], base: Path) -> str:
    named: List[str] = []
    for key in scratch[:_MAX_NAMED_FILES]:
        try:
            named.append(f"`{Path(key).relative_to(base).as_posix()}`")
        except ValueError:
            named.append(f"`{key}`")
    more = ""
    if len(scratch) > _MAX_NAMED_FILES:
        more = f", and {len(scratch) - _MAX_NAMED_FILES} more"
    return (
        "Before finishing: every pytest run targeted files you created this "
        f"session ({', '.join(named)}{more}) — the repository's own tests "
        "for the area you changed have not been run. Run them, then finish."
    )


def maybe_repo_test_nudge(
    *,
    task_type: str,
    workdir: Optional[str],
    orchestrator: Any,
) -> Optional[str]:
    """Return the nudge message when the completion lacks repository-test
    evidence; ``None`` means "send nothing".

    ``None`` when the task is not a mutation, the nudge was already sent
    this run, there is no working directory or no run journal (private
    mode: no proof either way), or the evidence shows repository tests —
    a full-suite or directory target, a target the change log does not
    prove session-created, or an unclassifiable token.  Marks
    *orchestrator* ``_repo_test_nudge_sent`` only when it returns a
    message.  Never raises.
    """
    try:
        if task_type != "mutating":
            return None
        if orchestrator is None or getattr(orchestrator, "_repo_test_nudge_sent", False):
            return None
        if not workdir:
            return None
        base = Path(str(workdir))
        if not base.is_dir():
            return None

        journal = _latest_journal(base)
        if journal is None:
            return None  # no journal: no proof in either direction

        commands = _latest_journal_commands(journal)
        if not commands:
            # Shape A: the run never invoked pytest at all.
            if not _repository_has_tests(base):
                return None  # no repository tests: the ask is unsatisfiable
            try:
                orchestrator._repo_test_nudge_sent = True
            except Exception:
                pass
            logger.info("repo_test_check: no pytest execution; asking once")
            return (
                "Before finishing: this run's journal shows no pytest "
                "execution. Run the repository's own tests for the area you "
                "changed, then finish."
            )

        created = _created_paths(base)
        file_keys: Set[str] = set()
        repo_evidence = False
        for command in commands:
            targets = [t for t in _targets_of(command) if _path_like(t)]
            if not targets:
                # A pytest invocation with no path target sweeps the whole
                # suite: that is repository evidence, not a silence.
                repo_evidence = True
                continue
            for token in targets:
                if "::" in token:
                    token = token.split("::", 1)[0]
                if token.endswith(("/", "\\")):
                    repo_evidence = True  # a directory cannot be scratch-only
                    continue
                file_keys.add(_normalized_key(token, base))
        if not file_keys or repo_evidence:
            return None  # nothing targetable, or the repository ran

        scratch = {key for key in file_keys if key in created}
        if len(scratch) != len(file_keys):
            return None  # at least one target was not session-created

        if not _repository_has_tests(base):
            return None  # no repository tests: the ask is unsatisfiable

        # Shape B: every pytest target was a file the session created.
        try:
            orchestrator._repo_test_nudge_sent = True
        except Exception:
            pass
        logger.info(
            "repo_test_check: %d scratch-only file(s); asking once", len(scratch)
        )
        return _message(sorted(scratch), base)
    except Exception as exc:
        logger.debug("repo_test_check: skipped (non-fatal): %s", exc)
        return None

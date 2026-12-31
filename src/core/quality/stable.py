"""Q3 (D3): is a new test stable?

A test that passes only sometimes costs a team more than no test.  When the
proof has run and its tests pass with the change, this module runs the same
tests three times in a fresh copy of the project, and every run differs from
the last: ``PYTHONHASHSEED`` 0, 1, 2; the order of the test files (as it is,
turned round, as it is); the time zone (``TZ``: ``UTC``, ``Asia/Tokyo``,
``America/Los_Angeles`` — Windows ignores it, and that is all right).  A run
that leaves files behind is cleaned before the next one — ``.pytest_cache``
and the files a test leaves — otherwise the second run is another project.
The real project is never touched; the copy is removed however this ends.

Results that differ are the step ``stable``: it names the file, says in which
run it failed (order, time zone, hash seed) and shows at most 20 lines of the
output of the failed run, with secrets removed.  It asks for the cause to be
repaired, not for a longer wait or a retry.

The first run is measured: over 60 seconds for all new tests together,
nothing more is started, and the test notes say so.  A test that always
fails is not unstable — that is for the check after the run; a test that
needs the network fails always in the sandbox, and is not unstable either.
A task that names flakiness (``flaky``, ``unstable``, ``sometimes``,
``random``) gets five runs instead of three.  Cancelled: the check stops
after the current run.  The test notes say "ran 3 times, always the same" or
why it was not checked.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from src.core.orchestration.run_log import log_event
from src.core.quality import proof
from src.core.quality.project_copy import _SKIP, CopyError, project_copy
from src.core.security.redaction import redact_secrets

#: Three runs; five when the task names flakiness (D3 item 4).
_RUNS = 3
#: The first run is measured: over this many seconds, nothing more starts.
_SLOW_S = 60
#: At most this many lines of the failed run are shown.
_MOST_LINES = 20
_FLAKY = re.compile(r"\b(?:flaky|unstable|sometimes|random)\b", re.IGNORECASE)
_HASH_SEEDS = ("0", "1", "2")
_ZONES = ("UTC", "Asia/Tokyo", "America/Los_Angeles")
#: What a proof status of "the tests passed with the change" looks like.
_PROVED = ("proved", "proved_nothing")
_CACHE = "_quality_stable_result"


@dataclass(frozen=True)
class Stability:
    """The verdict of one stability check.

    ``stable``: every run gave the same result.  ``unstable``: the results
    differ, and ``request`` asks for the cause to be repaired.
    ``not_checked`` and ``cancelled``: the check did not finish, and
    ``reason`` says why; none of them is a request.  ``runs``: how many
    runs really happened.
    """

    status: str
    runs: int = 0
    reason: str = ""
    request: str = ""


def _runs_for(task: str) -> int:
    """Five runs when the task names flakiness, three otherwise."""
    return 5 if _FLAKY.search(task or "") else _RUNS


def _variation(index: int, tests: Sequence[str]) -> Tuple[List[str], str, str]:
    """``(the test order, the time zone, the hash seed)`` of one run: every
    run differs from the last — as it is, turned round, as it is."""
    order = list(tests) if index % 2 == 0 else list(reversed(tests))
    return order, _ZONES[index % len(_ZONES)], _HASH_SEEDS[index % len(_HASH_SEEDS)]


def _describe(index: int) -> str:
    """In which run: its order, its time zone and its hash seed."""
    order = "turned round" if index % 2 else "as it is"
    return (
        f"run {index + 1} (test order {order}, time zone {_ZONES[index % len(_ZONES)]}, "
        f"hash seed {_HASH_SEEDS[index % len(_HASH_SEEDS)]})"
    )


def _cancelled(cancel_event: Any) -> bool:
    """Whether the run was cancelled; D3 stops after the current run."""
    if cancel_event is None:
        return False
    return bool(getattr(cancel_event, "is_set", lambda: False)())


@contextmanager
def _variation_env(seed: str, zone: str) -> Iterator[None]:
    """The hash seed and time zone of one run, restored after it."""
    saved = {key: os.environ.get(key) for key in ("PYTHONHASHSEED", "TZ")}
    os.environ["PYTHONHASHSEED"] = seed
    os.environ["TZ"] = zone
    try:
        yield
    finally:
        for key, old in saved.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def _shapes(copy: Path) -> Tuple[Set[str], Set[str]]:
    """The file and folder names of the copy as it was made — what a run may
    not add to.  The skipped folders are skipped here too: the link into
    ``node_modules`` leads into the real project."""
    files: Set[str] = set()
    folders: Set[str] = set()
    for current, dirnames, names in os.walk(copy):
        here = Path(current)
        dirnames[:] = [
            name for name in dirnames
            if name not in _SKIP and not name.startswith(".git") and not name.endswith(".egg-info")
        ]
        for name in dirnames:
            folders.add(str((here / name).relative_to(copy)))
        for name in names:
            if name in _SKIP:
                continue
            files.add(str((here / name).relative_to(copy)))
    return files, folders


def _clean_between_runs(copy: Path, shapes: Tuple[Set[str], Set[str]]) -> None:
    """Remove what a run left behind: the caches and the files and folders
    that were not there when the copy was made — otherwise the next run is
    another project.  The link into ``node_modules`` leads into the real
    project and is never touched, however deep the walk goes."""
    files, folders = shapes
    for current, _dirnames, names in os.walk(copy, topdown=False):
        here = Path(current)
        parts = here.relative_to(copy).parts
        if parts and parts[0] == "node_modules":
            continue
        for name in names:
            path = here / name
            if str(path.relative_to(copy)) not in files:
                try:
                    path.unlink()
                except OSError:
                    continue
        if parts and str(here.relative_to(copy)) not in folders:
            try:
                here.rmdir()
            except OSError:
                continue


def _excerpt(text: str) -> str:
    """At most 20 lines of one run, with secrets removed."""
    lines = [line for line in text.splitlines() if line.strip()]
    shown = lines[-_MOST_LINES:]
    return redact_secrets("\n".join(shown)) or "(the run said nothing)"


def _verdict(
    outcomes: List[Dict[str, str]], outputs: List[Dict[str, str]], runs: int
) -> Stability:
    """Compare the runs: results that differ are unstable, results that are
    the same every run are not — also not when they all failed."""
    names = sorted({name for outcome in outcomes for name in outcome})
    unstable = [name for name in names if len({outcome.get(name) for outcome in outcomes}) > 1]
    if not unstable:
        return Stability("stable", runs=runs)
    parts: List[str] = []
    for name in unstable:
        failed = [index for index, outcome in enumerate(outcomes) if outcome.get(name) != "passed"]
        others = [index for index in range(len(outcomes)) if index not in failed]
        detail = _describe(failed[0])
        if others:
            detail += " — it passed in " + ", ".join(f"run {index + 1}" for index in others)
        parts.append(
            f"{name} is not stable: it failed in {detail}.\n\n"
            f"The failed run said:\n\n{_excerpt(outputs[failed[0]].get(name, ''))}\n\n"
        )
    return Stability(
        "unstable",
        runs=runs,
        reason=f"{len(unstable)} of the new tests gave different results",
        request="".join(parts)
        + "Repair the cause — the order, the time zone or the hash seed the test "
        "depends on — not with a longer wait or a retry. Then run the tests again.",
    )


def check_stability(
    orchestrator: Any,
    tests: List[str],
    timeout: int,
    task: str = "",
    cancel_event: Any = None,
) -> Stability:
    """Run the same tests three times (five when the task names flakiness)
    in a fresh copy, every run with another hash seed, test-file order and
    time zone.  The real project is only read; the copy is removed however
    this ends."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    runs = _runs_for(task)
    try:
        with project_copy(root) as copy:
            shapes = _shapes(copy)
            outcomes: List[Dict[str, str]] = []
            outputs: List[Dict[str, str]] = []
            for index in range(runs):
                order, zone, seed = _variation(index, tests)
                text: Dict[str, str] = {}
                started = time.monotonic()
                with _variation_env(seed, zone):
                    results, _unsupported = proof._run_tests(root, copy, order, timeout, output=text)
                outcomes.append(results)
                outputs.append(text)
                if index == 0 and time.monotonic() - started > _SLOW_S:
                    return Stability(
                        "not_checked",
                        runs=1,
                        reason=f"the first run took over {_SLOW_S} seconds — "
                        "the other runs were not started",
                    )
                if index + 1 < runs and _cancelled(cancel_event):
                    return Stability(
                        "cancelled",
                        runs=index + 1,
                        reason="the run was cancelled — the check stopped after the current run",
                    )
                _clean_between_runs(copy, shapes)
    except CopyError as exc:
        return Stability("not_checked", reason=exc.reason)
    except subprocess.TimeoutExpired:
        return Stability(
            "not_checked", reason=f"the stability run did not finish within {timeout}s"
        )
    return _verdict(outcomes, outputs, runs)


def _compute(
    orchestrator: Any,
    history: Sequence[Mapping[str, Any]],
    task: str,
    key: Any,
    step: Any,
) -> Stability:
    """The stability check stands on the proof: it runs only when the proof
    has run for these facts and its tests passed with the change."""
    known = getattr(orchestrator, proof._CACHE, None)
    if not (isinstance(known, tuple) and len(known) == 3 and known[0] == step and known[1] == key):
        return Stability("not_checked", reason="the proof has not run")
    status = str(getattr(known[2], "status", "") or "")
    if status not in _PROVED:
        return Stability("not_checked", reason=f"the proof was not checked ({status or 'unknown'})")
    green, timeout = proof.run_facts(history)
    if not green:
        return Stability("not_checked", reason="the tests did not pass after the last edit")
    target = proof.proof_target(orchestrator)
    if target is None or not target.tests:
        return Stability("not_checked", reason="there are no new tests to check")
    result = check_stability(
        orchestrator,
        target.tests,
        timeout,
        task=task,
        cancel_event=getattr(orchestrator, "cancel_event", None),
    )
    log_event(
        orchestrator,
        "quality_stable",
        status=result.status,
        runs=result.runs,
        reason=result.reason[:200],
    )
    return result


def stable_step(
    orchestrator: Any, history: Sequence[Mapping[str, Any]], task: str = ""
) -> Optional[str]:
    """The ``stable`` step: computed once per run and per set of facts, cached
    on the orchestrator, and never raised — a finished run is not stopped over
    this."""
    step = getattr(orchestrator, "_step_snapshot_id", None)
    known = getattr(orchestrator, _CACHE, None)
    key = proof._facts_key(orchestrator)
    if isinstance(known, tuple) and known[0] == step and len(known) == 3 and known[1] == key:
        return known[2].request or None
    try:
        result = _compute(orchestrator, history, task, key, step)
    except Exception as exc:  # never stop a finished run over this
        log_event(orchestrator, "quality_stable", status="error", reason=str(exc)[:200])
        result = Stability("not_checked", reason=str(exc)[:200])
    setattr(orchestrator, _CACHE, (step, key, result))
    return result.request or None


__all__ = ["Stability", "check_stability", "stable_step"]

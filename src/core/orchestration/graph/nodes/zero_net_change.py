"""SM-3 — one "you changed nothing" nudge before accepting a completion.

The rerun of 2027-01-01 (4497 r3): the agent applied a fix, ran the
target test, reverted the fix, ran the broader suite, and completed with
no source change — score 0.  The MUTATING completion contract checks set
membership ("some file was modified"), so a full revert still passes:
every touched path stays in ``_session_modified_files``.  Nothing checked
that the workspace actually differs from its starting state.

The change log proves the difference.  ``change_log.record_change``
journals one entry per write whose fingerprint moved, each carrying the
pre-write ``digest_before`` — and a path the session created records
``""`` (it did not exist).  When the current fingerprint of every
recorded path equals the digest it had before the first write, and every
session-modified path has a recorded baseline, the run is about to
complete with zero net change.

The nudge rides the existing append-only path (like the SM-6 finish
check): it never fails the run, it is sent at most once per run, and the
model may finish again — the second declaration is accepted.  Anything
the log cannot prove (a bash-only change, an identical-content write, an
empty journal) keeps the nudge silent: the conservative direction is to
let the completion stand.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

#: Cap on the files named in the message (the list stays short on purpose).
_MAX_NAMED_FILES = 5


def _normalized_key(raw: Any, base: Path) -> str:
    """One comparable key for a path: absolute, resolved, best-effort.

    Journal paths are recorded relative to the working directory when they
    live inside it (``change_log._display_path``); session-modified paths
    are absolute.  Resolving both sides makes the two sets comparable.
    """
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


def _first_write_digests(base: Path) -> Dict[str, str]:
    """Map each recorded path to the digest it had before the first write.

    A path the session created maps to ``""``.  Entries are read
    oldest-first, so the first entry per path wins.  Never raises: an
    unreadable or missing journal yields ``{}``.
    """
    from src.core.orchestration.change_log import read_change_log

    first: Dict[str, str] = {}
    for entry in read_change_log(base):
        if not isinstance(entry, dict):
            continue
        key = _normalized_key(entry.get("path"), base)
        if key and key not in first:
            first[key] = str(entry.get("digest_before") or "")
    return first


def _is_back_to_original(key: str, before_digest: str, base: Path) -> bool:
    """True when *key*'s current fingerprint equals its first ``before``.

    A created path (``before_digest == ""``) matches only when it is
    absent again — deleting the scratch file leaves the workspace exactly
    as it started.  An unreadable file never matches a real digest, so a
    broken fingerprint keeps the nudge silent.
    """
    from src.core.orchestration.change_log import fingerprint

    try:
        _exists, _size, digest = fingerprint(Path(key))
    except Exception:
        return False
    return digest == before_digest


def _message(reverted: List[str], base: Path) -> str:
    named: List[str] = []
    for key in reverted[:_MAX_NAMED_FILES]:
        try:
            named.append(f"`{Path(key).relative_to(base).as_posix()}`")
        except ValueError:
            named.append(f"`{key}`")
    more = ""
    if len(reverted) > _MAX_NAMED_FILES:
        more = f", and {len(reverted) - _MAX_NAMED_FILES} more"
    return (
        "Before finishing: every file you changed is back to its original "
        f"content ({', '.join(named)}{more}) — the workspace has no net "
        "change. If that is intended, finish again; otherwise re-apply the "
        "fix and verify."
    )


def maybe_zero_net_change_nudge(
    *,
    task_type: str,
    modified_files: Any,
    workdir: Optional[str],
    orchestrator: Any,
) -> Optional[str]:
    """Return the nudge message when the run is about to complete with
    zero net change; ``None`` means "send nothing".

    ``None`` when the task is not a mutation, the nudge was already sent
    this run, no working directory exists, the change log proves nothing
    (empty journal, or a session-modified path without a recorded
    baseline), or any recorded path still differs from its original
    content.  Marks *orchestrator* ``_zero_change_nudge_sent`` only when
    it returns a message.  Never raises.
    """
    try:
        if task_type != "mutating":
            return None
        if orchestrator is None or getattr(orchestrator, "_zero_change_nudge_sent", False):
            return None
        if not workdir:
            return None
        base = Path(str(workdir))
        if not base.is_dir():
            return None

        first = _first_write_digests(base)
        if not first:
            return None  # nothing recorded: the net change cannot be proven

        session_keys = {
            key for key in (_normalized_key(p, base) for p in modified_files or ())
            if key
        }
        if not session_keys or not session_keys.issubset(first.keys()):
            return None  # a session-modified path has no baseline: unprovable

        reverted = [
            key for key, digest in first.items()
            if _is_back_to_original(key, digest, base)
        ]
        if len(reverted) != len(first):
            return None  # at least one recorded path still differs: a real change

        try:
            orchestrator._zero_change_nudge_sent = True
        except Exception:
            pass
        logger.info(
            "zero_net_change: completion asked about %d reverted file(s)",
            len(reverted),
        )
        return _message(reverted, base)
    except Exception as exc:
        logger.debug("zero_net_change: skipped (non-fatal): %s", exc)
        return None

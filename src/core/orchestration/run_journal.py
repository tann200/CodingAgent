"""run_journal.py — FA26-21: one append-only JSONL record per run.

After any run — including one stopped at the time limit — this answers
"what did it do, why, and what came of it?" without guessing: every
event is appended and flushed at once, so a killed run keeps everything
it finished, and the missing ``end`` event is itself the evidence that
the run was stopped.

Events (the card's table): ``start``, ``model_call``, ``tool_call``,
``file_change``, ``verification``, ``rollback_or_commit``, ``end``.

The card's traps, honoured here:

* secrets are redacted before writing; if redaction itself fails, only
  the tool, the time and the event kind are written (fail closed);
* hashes and sizes, never file contents; long strings are cut and the
  cut is marked;
* private runs (``--private`` / ``orch.private``) write no journal;
* a journal error never stops or fails a run — it is reported once;
* the last 50 runs are kept; the current one is never deleted;
* no second source of truth: the journal is a separate trail; receipts
  (``execution_trace.json``, ``permission_audit.jsonl``,
  ``change_log.jsonl``) and session data stay exactly as they are.

The runs directory lives under the agent context directory
(``.codingAgent`` by default), which the rollback snapshots already skip
(``RollbackManager._SKIP_SNAPSHOT_DIRS``) and the run's own file
tracking never sees, so the agent's file tools cannot change the
journal through it.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

#: Journal directory name inside the agent context directory.
RUNS_DIR_NAME = "runs"
JOURNAL_SUFFIX = ".jsonl"

#: Trap 5: keep the newest this many run journals.
MAX_KEPT_RUNS = 50

#: Trap 2: long strings are cut at this length and marked.
_MAX_FIELD_CHARS = 2000
_MAX_REASON_CHARS = 300
_MAX_LIST_ITEMS = 200
_MAX_DEPTH = 4

#: Active runs by normalised working directory: ``{workdir: run_id}``.
#: A run that has ended stays registered until the next ``begin_run``
#: replaces it, so late events still land in the journal they belong to.
_ACTIVE_RUNS: Dict[str, str] = {}
#: Ids of runs that already wrote their ``end`` event: end is written once,
#: no matter how many orchestrator objects report for the same workdir.
_RUN_ENDED: set = set()
#: Monotonic tie-breaker inside the timestamp second: two runs started in
#: the same second must sort in start order, so the random uuid suffix is
#: never what decides which run is the latest.
_RUN_SEQ = 0
_LOCK = threading.Lock()
_REPORTED = False


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _report_once(exc: BaseException) -> None:
    """Trap 4: a journal error is reported once and never raised again."""
    global _REPORTED
    if not _REPORTED:
        _REPORTED = True
        logger.warning("run_journal: a journal error occurred (reported once): %s", exc)


def _cut(text: str, limit: int = _MAX_FIELD_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "…[cut]"


def _cut_any(value: Any, depth: int = 0) -> Any:
    if depth > _MAX_DEPTH:
        return value if isinstance(value, (int, float, bool, type(None))) else _cut(str(value), 200)
    if isinstance(value, str):
        return _cut(value)
    if isinstance(value, dict):
        return {str(k): _cut_any(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_cut_any(v, depth + 1) for v in value[:_MAX_LIST_ITEMS]]
    return value


def _key(workdir: Any) -> str:
    try:
        return os.path.normcase(str(Path(str(workdir))))
    except Exception:
        return str(workdir)


def _is_private(target: Any) -> bool:
    if getattr(target, "private", False):
        return True
    try:
        from src.core.io_utils import is_private_mode

        return bool(is_private_mode())
    except Exception:
        return False


def runs_dir(workdir: Any) -> Optional[Path]:
    """The runs directory for *workdir*, or None when it cannot be resolved."""
    if not workdir:
        return None
    try:
        from src.tools.tools_config import agent_context_path

        return agent_context_path(Path(str(workdir))) / RUNS_DIR_NAME
    except Exception:
        try:
            return Path(str(workdir)) / ".codingAgent" / RUNS_DIR_NAME
        except Exception:
            return None


def _git_revision(wd: Path) -> Optional[str]:
    """Best-effort git revision for the start event; None when unavailable."""
    try:
        from src.tools.git_tools import _run_git

        res = _run_git(["rev-parse", "HEAD"], wd, timeout=10)
        if isinstance(res, dict) and res.get("status") == "ok":
            return str(res.get("output") or "").strip()[:64] or None
    except Exception:
        pass
    return None


def _settings_summary(settings: Any) -> Optional[Dict[str, Any]]:
    if settings is None:
        return None
    if isinstance(settings, Mapping):
        return {str(k): _cut(str(v), 200) for k, v in list(settings.items())[:12]}
    return {"summary": _cut(repr(settings), 300)}


def _append_line(path: Path, entry: Mapping[str, Any]) -> bool:
    """Append one JSON line and flush it at once.  Never raises."""
    try:
        line = json.dumps(entry, default=str, ensure_ascii=True)
    except (TypeError, ValueError):
        try:
            line = json.dumps(
                {
                    "ts": entry.get("ts"),
                    "event": entry.get("event"),
                    "tool": entry.get("tool"),
                    "serialize_failed": True,
                },
                default=str,
            )
        except Exception:
            return False
    with _LOCK:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:
                    pass
        except OSError as exc:
            _report_once(exc)
            return False
    return True


def _redact_or_minimal(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Trap 1: redact before writing; fail closed to tool + time."""
    try:
        from src.core.security.redaction import redact_data

        redacted = redact_data(dict(entry))
        if isinstance(redacted, dict):
            return redacted
    except Exception as exc:
        _report_once(exc)
    minimal: Dict[str, Any] = {"ts": entry.get("ts"), "event": entry.get("event")}
    tool = entry.get("tool")
    if tool:
        minimal["tool"] = str(tool)
    minimal["redaction_failed"] = True
    return minimal


def _prune_old_runs(base: Path, current: str) -> None:
    """Trap 5: keep the newest MAX_KEPT_RUNS journals; never the current one."""
    try:
        journals = sorted(p.name for p in base.glob(f"*{JOURNAL_SUFFIX}"))
        excess = len(journals) - MAX_KEPT_RUNS
        for name in journals[: max(0, excess)]:
            if name[: -len(JOURNAL_SUFFIX)] == current:
                continue
            try:
                (base / name).unlink()
            except OSError:
                pass
    except Exception as exc:
        _report_once(exc)


def _run_id_for(target: Any) -> Optional[str]:
    """Resolve the active run id for an orchestrator or a working directory."""
    if target is None:
        return None
    rid = getattr(target, "_run_journal_id", None)
    if isinstance(rid, str) and rid:
        return rid
    wd = getattr(target, "working_dir", None)
    if not wd:
        wd = target if isinstance(target, (str, Path)) else None
    if not wd:
        return None
    with _LOCK:
        return _ACTIVE_RUNS.get(_key(wd))


def _journal_path(target: Any, run_id: str) -> Optional[Path]:
    stored = (
        getattr(target, "_run_journal_path", None)
        if not isinstance(target, (str, Path))
        else None
    )
    if isinstance(stored, str) and stored:
        return Path(stored)
    wd = getattr(target, "working_dir", None)
    if not wd:
        wd = target if isinstance(target, (str, Path)) else None
    if not wd:
        return None
    base = runs_dir(wd)
    return None if base is None else base / f"{run_id}{JOURNAL_SUFFIX}"


def _workdir_for(target: Any) -> Optional[str]:
    wd = getattr(target, "working_dir", None)
    if wd:
        return str(wd)
    return str(target) if isinstance(target, (str, Path)) else None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def begin_run(
    orch: Any, *, task: str = "", model: Any = None, settings: Any = None
) -> Optional[str]:
    """Open the journal for a new run and write its ``start`` event.

    Returns the run id, or ``None`` for a private run, a missing working
    dir, or a failure — a journal problem never fails the run (trap 4).
    """
    try:
        if _is_private(orch):
            return None
        wd = getattr(orch, "working_dir", None)
        if not wd:
            return None
        base = runs_dir(wd)
        if base is None:
            return None
        base.mkdir(parents=True, exist_ok=True)
        global _RUN_SEQ
        with _LOCK:
            _RUN_SEQ += 1
            _seq = _RUN_SEQ
        run_id = (
            f"{time.strftime('%Y%m%d-%H%M%S')}-{_seq:06d}-{uuid.uuid4().hex[:6]}"
        )
        path = base / f"{run_id}{JOURNAL_SUFFIX}"
        entry: Dict[str, Any] = {
            "ts": _now(),
            "event": "start",
            "task": _cut(str(task or "")),
            "model": str(model) if model is not None else None,
            "settings": _settings_summary(settings),
            "git_revision": _git_revision(Path(str(wd))),
        }
        cut_entry = {k: _cut_any(v) for k, v in entry.items()}
        if cut_entry != entry:
            cut_entry["truncated"] = True
        if not _append_line(path, _redact_or_minimal(cut_entry)):
            return None
        try:
            orch._run_journal_id = run_id
            orch._run_journal_path = str(path)
            orch._run_journal_ended = False
        except Exception:
            pass
        with _LOCK:
            _ACTIVE_RUNS[_key(wd)] = run_id
        _prune_old_runs(base, current=run_id)
        return run_id
    except Exception as exc:
        _report_once(exc)
        return None


def end_run(target: Any, outcome: str, reason: str = "") -> bool:
    """Write the ``end`` event, once.  A stopped run never gets one: the
    card's table makes its absence the evidence."""
    try:
        run_id = _run_id_for(target)
        if run_id is None or run_id in _RUN_ENDED:
            return False
        is_orch = not isinstance(target, (str, Path))
        if is_orch and getattr(target, "_run_journal_ended", False):
            return False
        ok = record_event(
            target,
            "end",
            outcome=str(outcome or ""),
            reason=_cut(str(reason or ""), _MAX_REASON_CHARS),
        )
        if ok:
            _RUN_ENDED.add(run_id)
            if is_orch:
                try:
                    target._run_journal_ended = True
                except Exception:
                    pass
        return ok
    except Exception as exc:
        _report_once(exc)
        return False


def record_event(target: Any, event: str, **fields: Any) -> bool:
    """Append one event line to the active journal, flushed at once.

    *target* is an orchestrator or a working directory.  Returns False
    (never raises) when no run is active, the run is private, or the
    write fails.
    """
    try:
        if _is_private(target):
            return False
        run_id = _run_id_for(target)
        if not run_id:
            return False
        path = _journal_path(target, run_id)
        if path is None:
            return False
        entry: Dict[str, Any] = {"ts": _now(), "event": str(event)}
        for key, value in fields.items():
            if value is not None:
                entry[key] = value
        cut_entry = {k: _cut_any(v) for k, v in entry.items()}
        if cut_entry != entry:
            cut_entry["truncated"] = True
        return _append_line(path, _redact_or_minimal(cut_entry))
    except Exception as exc:
        _report_once(exc)
        return False


def _usage_fields(response: Any) -> Dict[str, Any]:
    """Tokens read, reused and written from a response's usage block."""
    out: Dict[str, Any] = {}
    try:
        usage = (
            response.get("usage")
            if isinstance(response, dict)
            else getattr(response, "usage", None)
        )
        if isinstance(usage, Mapping):
            details = usage.get("prompt_tokens_details")
            out["tokens_read"] = usage.get("prompt_tokens")
            out["tokens_reused"] = (
                details.get("cached_tokens") if isinstance(details, Mapping) else None
            )
            out["tokens_written"] = usage.get("completion_tokens")
    except Exception:
        pass
    return {k: v for k, v in out.items() if v is not None}


def _clock_duration(orch: Any, turn: int) -> Optional[float]:
    """The duration of turn *turn*'s model call, from the lifecycle clock."""
    try:
        clock = getattr(orch, "_lifecycle_clock", None)
        calls = getattr(clock, "model_calls", None) or []
        for entry in reversed(calls[-8:]):
            if isinstance(entry, Mapping) and int(entry.get("turn", -1)) == int(turn):
                duration = entry.get("duration_ms")
                return float(duration) if duration is not None else None
    except Exception:
        pass
    return None


def record_model_call(
    orch: Any, *, turn: int, response: Any, model: Any = None
) -> bool:
    """The ``model_call`` event: step number, time taken, tokens."""
    try:
        step = int(getattr(orch, "_run_journal_model_step", 0) or 0) + 1
        try:
            orch._run_journal_model_step = step
        except Exception:
            pass
        fields: Dict[str, Any] = {"step": step, "turn": int(turn or 0)}
        if model is not None:
            fields["model"] = str(model)
        duration = _clock_duration(orch, turn)
        if duration is not None:
            fields["duration_ms"] = duration
        fields.update(_usage_fields(response))
        return record_event(orch, "model_call", **fields)
    except Exception as exc:
        _report_once(exc)
        return False


def record_tool_call(
    orch: Any,
    *,
    tool: str,
    args: Any = None,
    decision: str = "",
    reason: str = "",
    result_ok: Optional[bool] = None,
    duration_ms: Optional[float] = None,
    tool_call_id: str = "",
    error: str = "",
) -> bool:
    """The ``tool_call`` event: tool, arguments, decision, result status,
    time taken, and the step of the model call that produced it."""
    try:
        fields: Dict[str, Any] = {
            "tool": str(tool or ""),
            "decision": str(decision or ""),
            "tool_call_id": str(tool_call_id or ""),
        }
        if args:
            fields["args"] = args
        if reason:
            fields["reason"] = str(reason)
        if error:
            fields["error"] = str(error)
        if result_ok is not None:
            fields["result_ok"] = bool(result_ok)
        if duration_ms is not None:
            fields["duration_ms"] = round(float(duration_ms), 2)
        step = int(getattr(orch, "_run_journal_model_step", 0) or 0)
        if step:
            fields["model_step"] = step
        return record_event(orch, "tool_call", **fields)
    except Exception as exc:
        _report_once(exc)
        return False


def record_file_change(orch: Any, entry: Any, tool_call_id: str = "") -> bool:
    """The ``file_change`` event from one change-log entry: path, the
    content hashes before and after, and the link to its tool call."""
    if not isinstance(entry, Mapping):
        return False
    return record_event(
        orch,
        "file_change",
        path=entry.get("path"),
        change=entry.get("change"),
        digest_before=entry.get("digest_before"),
        digest_after=entry.get("digest_after"),
        tool=entry.get("tool"),
        tool_call_id=str(tool_call_id or ""),
    )


def record_verification(orch: Any, record: Any) -> bool:
    """The ``verification`` event: every check with its result, and what
    blocked."""
    if not isinstance(record, Mapping):
        return False
    return record_event(
        orch,
        "verification",
        check=record.get("tool"),
        status=record.get("status"),
        checked=record.get("checked"),
        failures=record.get("failures"),
    )


def record_rollback(
    target: Any,
    *,
    files: Any,
    snapshot_id: str = "",
    ok: bool = True,
    error: str = "",
    reason: str = "",
) -> bool:
    """The ``rollback_or_commit`` event: which files, and why."""
    try:
        return record_event(
            target,
            "rollback_or_commit",
            kind="rollback",
            files=[str(f) for f in (files or [])][:200],
            snapshot_id=str(snapshot_id or ""),
            ok=bool(ok),
            error=str(error or ""),
            reason=str(reason or ""),
        )
    except Exception as exc:
        _report_once(exc)
        return False


# ---------------------------------------------------------------------------
# Reading (the CLI and the tests)
# ---------------------------------------------------------------------------


def latest_run_id(workdir: Any) -> Optional[str]:
    """The newest run journal id for *workdir*, or None."""
    base = runs_dir(workdir)
    if base is None or not base.is_dir():
        return None
    try:
        names = sorted(p.name for p in base.glob(f"*{JOURNAL_SUFFIX}"))
    except OSError:
        return None
    return names[-1][: -len(JOURNAL_SUFFIX)] if names else None


def list_runs(workdir: Any) -> List[str]:
    """Every run journal id for *workdir*, oldest first."""
    base = runs_dir(workdir)
    if base is None or not base.is_dir():
        return []
    try:
        return sorted(p.name[: -len(JOURNAL_SUFFIX)] for p in base.glob(f"*{JOURNAL_SUFFIX}"))
    except OSError:
        return []


def read_journal(workdir: Any, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Read one run's journal (default: the newest), oldest first.

    A missing or corrupt journal yields ``[]`` — reading must never
    break the caller.  Never raises.
    """
    try:
        rid = run_id or latest_run_id(workdir)
        if not rid:
            return []
        base = runs_dir(workdir)
        if base is None:
            return []
        target = base / f"{rid}{JOURNAL_SUFFIX}"
        if not target.exists():
            return []
        out: List[Dict[str, Any]] = []
        for line in target.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                out.append(entry)
        return out
    except Exception:
        return []

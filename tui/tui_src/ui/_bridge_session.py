"""BridgeSessionMixin — history persistence and session lifecycle methods.

Contains: load_history, _save_history, save_history, clear_history,
undo_last_user_message, _get_prompt_history_path, load_prompt_history,
update_prompt_history, publish_session_request, publish_session_new,
start_new_session, restore_and_continue.
"""

from __future__ import annotations


import json
import os
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from ._bridge_protocol import AgentBridgeProtocol
from ._core_paths_loader import get_data_dir
from .logging import get_logger

logger = get_logger("bridge")

if TYPE_CHECKING:
    pass

_DEFAULT_AGENT_DIR = get_data_dir()
_AGENT_DIR = _DEFAULT_AGENT_DIR
_DEFAULT_HISTORY_PATH = _DEFAULT_AGENT_DIR / "tui_conversation_history.json"
HISTORY_PATH = _DEFAULT_HISTORY_PATH


def _resolve_data_dir() -> Path:
    """Resolve the TUI data dir dynamically so CODINGAGENT_DATA_DIR overrides always apply."""
    if _AGENT_DIR != _DEFAULT_AGENT_DIR:
        return _AGENT_DIR
    env_dir = os.environ.get("CODINGAGENT_DATA_DIR", "").strip()
    if env_dir:
        # Expand '~' exactly like the core get_data_dir() we fall back to; a
        # '~' set programmatically (env file, systemd unit) is never
        # shell-expanded, and without this the TUI would write history under a
        # literal '~' directory while core writes under the home-expanded one.
        return Path(env_dir).expanduser()
    return get_data_dir()


def _resolve_history_path() -> Path:
    """Resolve tui_conversation_history.json dynamically while honoring legacy monkeypatches."""
    if HISTORY_PATH != _DEFAULT_HISTORY_PATH:
        return HISTORY_PATH
    return _resolve_data_dir() / "tui_conversation_history.json"


class BridgeSessionMixin(AgentBridgeProtocol):
    """Mixin providing history persistence and session lifecycle methods."""

    # SES-W1: versioned history envelope.  Version 1 wraps the list in a dict
    # so future format changes can be detected and migrated at load time.
    _HISTORY_VERSION = 1

    def private_session(self) -> bool:
        return (getattr(getattr(self, "_orchestrator", None), "private", False) is True
                or os.getenv("CODINGAGENT_PRIVATE", "").strip().lower() in {"1", "true", "yes"})

    def load_history(self) -> None:
        """Atomic load on startup (§15.3).

        Supports both the legacy bare-list format (v0) and the current versioned
        envelope format (v1: {"version": 1, "history": [...]}).
        """
        if self.private_session():
            return
        hist_path = _resolve_history_path()
        if not hist_path.exists():
            return
        try:
            raw = json.loads(hist_path.read_text(encoding="utf-8"))
            # v1 versioned envelope
            if isinstance(raw, dict) and "history" in raw:
                entries = raw["history"]
            # v0 legacy bare list — migrate transparently
            elif isinstance(raw, list):
                entries = raw
            else:
                entries = []
            with self._history_lock:
                self.history = [
                    tuple(item)
                    for item in entries
                    if isinstance(item, (list, tuple)) and len(item) == 2
                ]
            logger.info(f"History loaded: {len(self.history)} entries")
        except Exception as e:
            logger.warning(f"History load failed (starting fresh): {e}")

    def _save_history(self) -> None:
        """Atomic write after every agent result (§15.4)."""
        if self.private_session():
            return
        hist_path = _resolve_history_path()
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        # Snapshot history under the lock, then attempt centralized atomic write
        with self._history_lock:
            payload = {"version": self._HISTORY_VERSION, "history": list(self.history)}
        try:
            from src.core.security.redaction import redact_data

            payload = redact_data(payload)
        except Exception:
            logger.warning("Skipped history write: redaction unavailable")
            return

        try:
            from src.core.io_utils import atomic_write_json

            logger.debug("bridge: attempting atomic_write_json for %s", hist_path)
            ok = atomic_write_json(hist_path, payload, logger=logger)
            if ok:
                logger.info("History written atomically: %s", hist_path)
                return
            logger.warning(
                "bridge: atomic_write_json returned False for %s; falling back",
                hist_path,
            )
        except Exception as _e:
            import traceback as _traceback

            logger.debug(
                "bridge: atomic_write_json unavailable or failed for %s; falling back: %s\n%s",
                hist_path,
                _e,
                _traceback.format_exc(),
            )

        # Fallback to legacy temp-file write
        fd, tmp = tempfile.mkstemp(dir=str(hist_path.parent), suffix=".tmp")
        try:
            try:
                fobj = os.fdopen(fd, "w", encoding="utf-8")
            except Exception:
                os.close(fd)
                raise
            with fobj:
                json.dump(payload, fobj, ensure_ascii=False, indent=2)
            os.replace(tmp, str(hist_path))
        except Exception as e:
            logger.error("History save failed: %s", e)
            try:
                os.unlink(tmp)
            except Exception:
                pass

    def save_history(self) -> None:
        """Public save — call at shutdown."""
        self._save_history()

    def clear_history(self) -> None:
        with self._history_lock:
            self.history.clear()
        self._save_history()

    def undo_last_user_message(self) -> bool:
        """Remove the last user message from history (GAP-CMD-1).

        Returns True if a user message was removed, False if no user messages exist.
        REM-05: Release ``_history_lock`` before calling ``_save_history()`` (which
        also acquires ``_history_lock``) to avoid a non-reentrant lock deadlock, and
        sync the undone turn with ``orch.msg_mgr.messages``.
        """
        removed = None
        with self._history_lock:
            # Find the last user message (working backwards)
            for i in range(len(self.history) - 1, -1, -1):
                hist_entry = self.history[i]
                if (
                    isinstance(hist_entry, (list, tuple))
                    and len(hist_entry) >= 2
                    and hist_entry[0] == "user"
                ):
                    # Remove the whole trailing turn — the user message plus every
                    # entry after it — mirroring the msg_mgr sync below.  Popping
                    # only the user tuple orphaned the reply, and a caller-side
                    # cleanup loop then ate earlier turns' replies too.
                    removed = self.history[i]
                    del self.history[i:]
                    break
        if removed is None:
            return False

        # Sync with orchestrator's msg_mgr so the LLM sees the undo too
        orch = getattr(self, "_orchestrator", None)
        msg_mgr = getattr(orch, "msg_mgr", None) if orch is not None else None
        if msg_mgr is not None and isinstance(getattr(msg_mgr, "messages", None), list):
            lock = getattr(orch, "_msg_mgr_lock", None)
            def _pop_last_user() -> None:
                msgs = msg_mgr.messages
                for idx in range(len(msgs) - 1, -1, -1):
                    m = msgs[idx]
                    if isinstance(m, dict) and m.get("role") == "user":
                        del msgs[idx:]
                        break
            try:
                if lock is not None:
                    with lock:
                        _pop_last_user()
                else:
                    _pop_last_user()
            except Exception:
                pass

        self._save_history()
        logger.info(f"Undo: removed user message '{str(removed[1])[:50]}...'")
        return True

    # ── Frecency-scored prompt history (§H6) ─────────────────────────────

    @staticmethod
    def _get_prompt_history_path() -> Path:
        hist_dir = _resolve_data_dir()
        hist_dir.mkdir(parents=True, exist_ok=True)
        return hist_dir / "tui_prompt_history.json"

    def load_prompt_history(self) -> list[str]:
        """Load frecency-scored prompt history.

        Returns list of prompt strings sorted by score (most frequent/recent first).
        Score formula: count / ((1 + hours_ago) ** 0.5). Top 500 entries returned.
        """
        if self.private_session():
            return []
        try:
            p = self._get_prompt_history_path()
            if not p.exists():
                return []
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                return []
            now = time.time()
            entries: list[tuple[float, str]] = []
            for entry in data:
                if not isinstance(entry, dict) or "text" not in entry:
                    continue
                text: str = str(entry["text"])
                count: int = int(entry.get("count", 1))
                last_used: float = float(entry.get("last_used", now))
                hours_ago: float = max(0.0, (now - last_used) / 3600)
                score: float = count / ((1 + hours_ago) ** 0.5)
                entries.append((score, text))
            entries.sort(reverse=True)
            return [t for _, t in entries[:500]]
        except Exception:
            return []

    def update_prompt_history(self, text: str) -> None:
        """Record a prompt submission, update frecency scores, persist atomically."""
        if self.private_session():
            return
        try:
            from src.core.security.redaction import redact_secrets

            text = redact_secrets(text)
        except Exception:
            logger.warning("Skipped prompt history write: redaction unavailable")
            return
        try:
            p = self._get_prompt_history_path()
            now = time.time()
            data: list[dict] = []
            if p.exists():
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(raw, list):
                        data = raw
                except Exception:
                    data = []

            # Update existing entry or insert new one
            found = False
            for entry in data:
                if isinstance(entry, dict) and entry.get("text") == text:
                    entry["count"] = int(entry.get("count", 0)) + 1
                    entry["last_used"] = now
                    found = True
                    break
            if not found:
                data.append({"text": text, "count": 1, "last_used": now})

            # Prune to top 500 by frecency score
            def _score(e: dict) -> float:
                hours_ago = max(0.0, (now - float(e.get("last_used", now))) / 3600)
                return int(e.get("count", 1)) / ((1 + hours_ago) ** 0.5)

            data.sort(key=_score, reverse=True)
            data = data[:500]

            # Prefer central atomic writer; fall back to mkstemp+replace
            try:
                from src.core.io_utils import atomic_write_json

                logger.debug("bridge: attempting atomic_write_json for %s", p)
                ok = atomic_write_json(p, data, logger=logger)
                if ok:
                    logger.debug("bridge: prompt history written atomically: %s", p)
                    return
                logger.warning(
                    "bridge: atomic_write_json returned False for %s; falling back",
                    p,
                )
            except Exception as _e:
                import traceback as _traceback

                logger.debug(
                    "bridge: atomic_write_json unavailable or failed for %s; falling back: %s\n%s",
                    p,
                    _e,
                    _traceback.format_exc(),
                )

            fd, tmp_path = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
                os.replace(tmp_path, str(p))
            except Exception:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        except Exception:
            pass

    def publish_session_request(self) -> None:
        """Publish session.request_state on startup (§10.1 step 6).

        Also triggers the full startup chain via ``_publish_system_settings()``:
        loads config, fires ``orchestrator.startup`` → ``_on_orchestrator_startup``
        → ``_publish_active_provider_status()`` so the banner and sidebar reflect
        the real provider state immediately instead of staying at
        "connecting…" / "disconnected".
        """
        from src.core.messaging.event_types import SessionRequestState

        self._bus.publish_typed(SessionRequestState(session_id="default"))
        # Kick off the startup chain so the UI status indicators are updated.
        self._publish_system_settings()
        # Offload deferred HTTP provider probes so UI startup stays non-blocking.
        if (
            self._orchestrator is not None
            and not getattr(self, "_bg_probe_started", False)
            and hasattr(self, "_thread_pool")
        ):
            self._bg_probe_started = True

            def _run_probe() -> None:
                try:
                    from src.core.inference.llm_manager import get_provider_manager

                    pm = get_provider_manager()
                    if pm is not None and hasattr(pm, "probe_providers"):
                        pm.probe_providers()
                except Exception:
                    pass

            try:
                self._thread_pool.submit(_run_probe)
            except Exception:
                pass

    def publish_session_new(self) -> None:
        """Publish session.new on /new command (§10.3)."""
        from src.core.messaging.event_types import SessionNew

        self._bus.publish_typed(SessionNew(timestamp=time.time()))

    def start_new_session(self) -> None:
        """Public: reset orchestrator task state + publish session.new (§10.3)."""
        if self._orchestrator:
            start_fn = getattr(self._orchestrator, "start_new_task", None)
            if callable(start_fn):
                try:
                    start_fn()
                except Exception as exc:
                    logger.warning(f"start_new_task() failed: {exc}")
        self.publish_session_new()

    def resume_session(
        self, session_id: str, messages: list[dict], working_dir: str = ""
    ) -> None:
        """Resume a saved session by populating history and orchestrator context."""
        if self._agent_running:
            raise RuntimeError("Wait for the current turn to finish")
        if working_dir and Path(working_dir).resolve() != Path(self.working_dir or ".").resolve():
            raise ValueError("Open the saved workspace before resuming this session")
        if self._orchestrator:
            self._orchestrator.start_new_task()
            self._orchestrator._current_task_id = session_id
        with self._history_lock:
            self.history = [
                (m.get("role", ""), m.get("content", ""))
                for m in messages
                if isinstance(m, dict)
            ]
        if self._orchestrator:
            msg_mgr = getattr(self._orchestrator, "msg_mgr", None) or getattr(
                self._orchestrator, "message_manager", None
            )
            if msg_mgr is not None and hasattr(msg_mgr, "messages"):
                try:
                    if hasattr(msg_mgr, "clear"):
                        msg_mgr.clear()
                    else:
                        msg_mgr.messages.clear()
                    for m in messages:
                        if isinstance(m, dict) and m.get("role") and m.get("content"):
                            msg_mgr.append(m["role"], m["content"])
                except Exception as exc:
                    logger.warning(f"Failed to hydrate msg_mgr on session resume: {exc}")

        try:
            from src.core.messaging.event_types import SessionHydrated

            self.publish_typed(
                SessionHydrated(
                    session_id=session_id,
                    message_history=messages,
                    current_task=messages[0].get("content", "") if messages else "",
                    working_dir=working_dir,
                )
            )
        except Exception:
            self.publish(
                "session.hydrated",
                {
                    "session_id": session_id,
                    "message_history": messages,
                    "working_dir": working_dir,
                },
            )

    def restore_and_continue(
        self, last_task: str, continue_state: Optional[dict]
    ) -> bool:
        """Restore previous state (if any) and re-submit the last task. Returns False if already running."""
        orch = self._orchestrator
        if orch and continue_state:
            restore_fn = getattr(orch, "restore_continue_state", None)
            if callable(restore_fn):
                try:
                    restore_fn(continue_state)
                    logger.info("restore_and_continue: state restored")
                except Exception as exc:
                    logger.warning(f"restore_and_continue: restore failed: {exc}")
        return self.send_prompt(last_task)

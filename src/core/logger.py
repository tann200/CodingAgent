"""
Thread-safe logging for the Textual TUI.
"""

import json
import os
import sys
import traceback
from datetime import datetime
from queue import Empty, Queue, Full
from threading import Lock, local as threading_local
from typing import Any, List, Optional, Dict
import logging
from src.core.orchestration.event_bus import get_event_bus


from src.core.messaging.event_types import LogEntry

# Module-level event bus registration slot (optional)
_event_bus = None
_event_bus_lock = Lock()


def set_event_bus(bus) -> None:
    """Register an event bus object that exposes a `publish(event_name, payload)` method.

    The logger will publish `log.entry` events for real-time TUI consumption.
    """
    global _event_bus
    with _event_bus_lock:
        _event_bus = bus


class GUILogger:
    _instance: Optional["GUILogger"] = None
    _lock: Lock = Lock()
    _queue: Queue[Any]
    _logs: List[Dict[str, Any]]
    _max_history: int
    _queue_maxsize: int = 5000

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        # Initialize instance attributes only once
        if not hasattr(self, "_initialized"):
            # bounded queue to avoid unbounded memory growth
            self._queue = Queue(maxsize=self._queue_maxsize)
            self._logs = []
            self._max_history = 1000
            self._initialized = True

    def _format(self, message: Any) -> str:
        """Convert arbitrary objects into a safe string for UI display.

        Prefer JSON for dict-like objects, otherwise fall back to repr(). This
        prevents non-string objects (e.g. SystemMessage, dicts, lists) from
        reaching Textual label rendering and causing MarkupError.
        """
        if isinstance(message, str):
            return message
        try:
            # Try JSON serialization for dict-like structures
            return json.dumps(message, default=lambda o: str(o), ensure_ascii=False)
        except Exception:
            try:
                return repr(message)
            except Exception:
                return str(message)

    def log(self, message: Any, level: str = "INFO", *args: Any) -> None:
        """Log a message.

        Accepts stdlib-like varargs so callers can use format-string + args
        (e.g. guilogger.info("msg %s", value)). If args are provided and
        message is a string, we apply %-formatting. Otherwise extra args are
        appended.
        """
        timestamp = datetime.now().strftime("%H:%M:%S")
        # Support format-string style usage when args are provided.
        if args and isinstance(message, str):
            try:
                safe_msg = message % args
            except Exception:
                safe_msg = message + " " + " ".join(map(str, args))
        elif args:
            # message is not a str but extra args are present — coerce everything
            try:
                safe_msg = self._format(message) + " " + " ".join(map(str, args))
            except Exception:
                safe_msg = self._format(message)
        else:
            safe_msg = self._format(message)
        try:
            from src.core.security.redaction import redact_secrets

            safe_msg = redact_secrets(safe_msg)
        except Exception:
            safe_msg = "[log message redacted: redaction unavailable]"
        entry = {"timestamp": timestamp, "level": level.upper(), "message": safe_msg}

        # Print to stderr so stdout stays reserved for structured CLI output
        # (--output-format json|raw|stream) cleanly.  What goes well is for the log; --debug shows it.
        try:
            if entry["level"] not in ("DEBUG", "INFO") or os.environ.get("CODINGAGENT_DEBUG"):
                print(f"[{timestamp}] [{level.upper()}] {safe_msg}", file=sys.stderr)
        except OSError:
            try:
                sys.stderr.write(f"[{timestamp}] [{level.upper()}] {safe_msg}\n")
            except Exception:
                pass

        # Route through standard logging system for TUI ConsolePanel
        try:
            standard_logger = logging.getLogger("agent_tui")
            standard_level = {
                "DEBUG": logging.DEBUG,
                "INFO": logging.INFO,
                "WARNING": logging.WARNING,
                "ERROR": logging.ERROR,
                "CRITICAL": logging.CRITICAL,
            }.get(level.upper(), logging.INFO)
            standard_logger.log(standard_level, safe_msg)
        except Exception:
            pass  # Don't let logging failures break the application

        # Lightweight dedupe: if the last logged entry (if any) has the same level and message and same timestamp, skip  # noqa: E501
        with self._lock:
            if self._logs:
                last = self._logs[-1]
                if (
                    last.get("level") == entry["level"]
                    and last.get("message") == entry["message"]
                    and last.get("timestamp") == entry["timestamp"]
                ):
                    return
            # Append to persistent history
            self._logs.append(entry)
            if len(self._logs) > self._max_history:
                self._logs = self._logs[-self._max_history :]
        # Always put into the transient queue for real-time consumers
        # Use put_nowait to avoid blocking when queue is full (prevents hang on recursive logging)
        try:
            self._queue.put_nowait(entry)
        except Full:
            pass  # Drop oldest-equivalent: queue full means consumer is behind, discard silently
        # Publish to EventBus for UI consumers if available
        try:
            bus = get_event_bus()
            try:
                bus.publish_typed(LogEntry(level=entry.get("level", "INFO"), message=entry.get("message", "")))
            except Exception:
                # non-fatal: don't let UI failures break logging
                pass
        except Exception:
            pass

    def get_logs(self, clear: bool = False) -> List[Dict[str, Any]]:
        """
        Retrieve log entries.
        - If clear==True: return only the newly queued entries (those not yet drained).
          Do NOT wipe the persistent history; only drain the transient queue.
        - If clear==False: return the persistent history followed by any newly queued
          entries (without modifying internal history).
        """
        queued: List[Dict[str, Any]] = []
        while True:
            try:
                entry: dict[str, Any] = self._queue.get_nowait()
                queued.append(entry)
            except Empty:
                break

        if clear:
            return queued
        with self._lock:
            history_copy = list(self._logs)
        return history_copy + queued

    def clear(self) -> None:
        self._queue = Queue(maxsize=self._queue_maxsize)
        with self._lock:
            self._logs = []

    def info(self, message: Any, *args: Any) -> None:
        self.log(message, "INFO", *args)

    def error(self, message: Any, *args: Any) -> None:
        self.log(message, "ERROR", *args)

    def warning(self, message: Any, *args: Any) -> None:
        self.log(message, "WARNING", *args)

    def debug(self, message: Any, *args: Any) -> None:
        self.log(message, "DEBUG", *args)

    def exception(self, message: Any, *args: Any) -> None:
        """Log an exception with traceback at ERROR level.

        This mirrors the common logging.exception API so callers can use
        guilogger.exception("msg") inside except blocks.
        """
        tb = traceback.format_exc()
        # Support format-string style args similar to logging.exception
        if args and isinstance(message, str):
            try:
                message_fmt = message % args
            except Exception:
                message_fmt = message + " " + " ".join(map(str, args))
        elif args:
            try:
                message_fmt = self._format(message) + " " + " ".join(map(str, args))
            except Exception:
                message_fmt = self._format(message)
        else:
            message_fmt = message

        full_msg = (
            f"{message_fmt}\n{tb}"
            if tb and tb.strip() != "NoneType: None"
            else message_fmt
        )
        self.log(full_msg, "ERROR")

    def isEnabledFor(self, level: int) -> bool:
        """Return whether logging at this level is enabled."""
        try:
            return logging.getLogger("agent_tui").isEnabledFor(level)
        except Exception:
            return False

logger = GUILogger()


class _GUILoggingHandler(logging.Handler):
    # Thread-local re-entrancy guard to prevent recursive logging loops.
    # When GUILogger.log() calls standard_logger.log("agent_tui", ...), that record
    # propagates back through the root logger and re-enters this handler, filling
    # the bounded queue until put() blocks forever.
    _local = threading_local()

    def __init__(self):
        super().__init__()
        self.setLevel(logging.DEBUG)

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(self._local, "active", False):
            return  # Break recursion: already inside emit on this thread
        self._local.active = True
        try:
            msg = self.format(record)
            level = record.levelname
            # forward to guilogger
            try:
                logger.log(msg, level)
            except Exception:
                # Fail-closed fallback: redact and write to stderr (never stdout)
                try:
                    from src.core.security.redaction import redact_secrets

                    safe_msg = redact_secrets(str(msg))
                except Exception:
                    safe_msg = "[REDACTED: logger redaction unavailable]"
                sys.stderr.write(f"[logger_bridge] {level}: {safe_msg}\n")
        except Exception:
            pass
        finally:
            self._local.active = False


_install_handler_lock = Lock()


def install_stdlib_handler(level: int = logging.INFO) -> None:
    """Install a stdlib logging handler that forwards records to the GUILogger.

    Idempotent: calling multiple times will not add duplicate handlers.
    """
    with _install_handler_lock:
        root = logging.getLogger()
        # Check if handler already installed (by attribute)
        for h in list(root.handlers):
            if isinstance(h, _GUILoggingHandler):
                return
        handler = _GUILoggingHandler()
        handler.setLevel(level)
        # optional formatter
        fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        handler.setFormatter(fmt)
        root.addHandler(handler)


# expose install function at module level
__all__ = [
    "GUILogger",
    "logger",
    "install_stdlib_handler",
    "set_event_bus",
]

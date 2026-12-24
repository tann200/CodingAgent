import logging
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Callable, Optional


# Cross-platform log directory — prefer core.paths.get_data_dir() when available
def _get_log_dir() -> Path:
    # Prefer the TUI core-paths loader which handles the src shadowing.
    # Import locally so importing this module does not perform package-relative
    # imports at module-import time (conftest aliases may register this module
    # under a different name before packages exist).  The setup_logging() code
    # below calls this lazily.
    from ._core_paths_loader import get_log_dir as _get_log_dir_helper

    return _get_log_dir_helper()


# NOTE: do not call _get_log_dir() at import time. LOG_DIR/LOG_FILE are set
# lazily by setup_logging() to avoid import-time side effects when tests
# alias tui modules as src.ui.* in conftest.
LOG_DIR: Optional[Path] = None
LOG_FILE: Optional[Path] = None

MAX_BUFFER_LINES = 500

# SEC23-M7: placeholder used when the redaction module cannot be loaded;
# mirrors the fail-closed message from src.core.logger.GUILogger.
REDACTION_UNAVAILABLE = "[log message redacted: redaction unavailable]"


class _RedactingFilter(logging.Filter):
    """SEC23-M7/DE26-10: redact secrets from records before handlers format them.

    ``agent_tui`` runs with ``propagate=False`` and its own
    FileHandler/InMemoryHandler, so root-level wiring cannot protect
    ``agent.log``.  This filter redacts, in place:

    - the fully interpolated message (``record.getMessage()``), covering
      ``record.msg`` and every ``record.args`` entry, string or not
      (DE26-10: non-string args such as exception objects previously
      bypassed the string-only check and were interpolated unredacted
      when the formatter ran);
    - the rendered exception text: ``logging.Formatter.format()``
      appends ``formatException(record.exc_info)`` *after* filters run,
      so the filter pre-renders and redacts ``record.exc_text``, which
      the formatter then honors verbatim (DE26-10: ``logger.exception()``
      tracebacks carrying secrets in exception text previously reached
      ``agent.log`` and the visible TUI console).

    If the redaction module cannot be loaded — or redaction itself raises
    — it fails closed: the record is replaced with a placeholder and any
    traceback is suppressed instead of passing through unredacted.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            # Boundary guard: presentation code may not import src.core
            # directly — the bridge-owned loader resolves the redaction
            # module (and raises when unavailable; we fail closed below).
            from ._redaction_loader import redact_secrets

            # DE26-10: render eagerly so every interpolated value is
            # covered (getMessage() applies %-formatting/str() to
            # non-string args), redact the rendered text, and drop the
            # now-consumed args.
            try:
                rendered = record.getMessage()
            except Exception:
                # Unformattable msg/args combination: keep the raw
                # message text (redacted below) rather than losing the
                # record or passing args through unredacted.
                rendered = str(record.msg)
            record.msg = redact_secrets(rendered)
            record.args = ()

            # DE26-10: pre-render the traceback so the Formatter appends
            # redacted text instead of calling formatException() after
            # this filter has already run.  Skip when exc_text is already
            # set (a second handler's filter pass sees the redacted text).
            if record.exc_info and not record.exc_text:
                record.exc_text = redact_secrets(_render_exc_text(record.exc_info))
        except Exception:
            # Fail closed: never let an unredacted record or traceback
            # through.
            record.msg = REDACTION_UNAVAILABLE
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        return True


def _render_exc_text(exc_info: object) -> str:
    """Render *exc_info* to text, tolerating every documented exc_info form.

    ``LogRecord`` stores ``exc_info`` as the caller passed it (DE26-10
    probe: no stdlib normalization happens before filters run), so a
    record can carry ``True``, a bare exception instance, or a
    ``(type, value, tb)`` tuple.
    """
    import traceback

    if isinstance(exc_info, BaseException):
        exc_info = (type(exc_info), exc_info, exc_info.__traceback__)
    elif exc_info is True:
        exc_info = sys.exc_info()
    if not isinstance(exc_info, tuple) or len(exc_info) != 3:
        return ""
    etype, value, tb = exc_info
    if etype is None and value is None and tb is None:
        return ""
    return "".join(traceback.format_exception(etype, value, tb))


class InMemoryHandler(logging.Handler):
    def __init__(self, maxlen: int = MAX_BUFFER_LINES):
        super().__init__()
        self._lock = threading.RLock()
        self.buffer: deque[str] = deque(maxlen=maxlen)
        self._callbacks: list[Callable[[str], None]] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            with self._lock:
                self.buffer.append(msg)
                callbacks = list(self._callbacks)
            for cb in callbacks:
                try:
                    cb(msg)
                except Exception as _cb_err:
                    # Use handleError so the logging system itself doesn't crash,
                    # but we still surface the failure rather than silently dropping it.
                    sys.stderr.write(f"[logging] callback error: {_cb_err!r}\n")
        except Exception:
            self.handleError(record)

    def register_callback(self, cb: Callable[[str], None]) -> None:
        with self._lock:
            self._callbacks.append(cb)

    def unregister_callback(self, cb: Callable[[str], None]) -> None:
        with self._lock:
            try:
                self._callbacks.remove(cb)
            except ValueError:
                pass

    def get_lines(self) -> list[str]:
        with self._lock:
            return list(self.buffer)


_memory_handler: Optional[InMemoryHandler] = None
_logger: Optional[logging.Logger] = None


def setup_logging(level: int = logging.DEBUG) -> logging.Logger:
    global _memory_handler, _logger
    global LOG_DIR, LOG_FILE, _memory_handler, _logger

    if _logger is not None:
        return _logger

    _logger = logging.getLogger("agent_tui")
    _logger.setLevel(level)
    _logger.propagate = False

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)-7s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    # Ensure the log directory exists; compute lazily.
    try:
        log_dir = _get_log_dir()
    except Exception:
        # Fall back to legacy TUI location if the loader cannot be used.
        log_dir = Path.home() / ".agent_tui"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        LOG_DIR = log_dir
        LOG_FILE = LOG_DIR / "agent.log"

        file_handler = logging.FileHandler(LOG_FILE, mode="a", encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(fmt)
        file_handler.addFilter(_RedactingFilter())  # SEC23-M7
        _logger.addHandler(file_handler)
    except OSError:
        pass

    _memory_handler = InMemoryHandler(maxlen=MAX_BUFFER_LINES)
    _memory_handler.setLevel(logging.DEBUG)
    _memory_handler.setFormatter(fmt)
    _memory_handler.addFilter(_RedactingFilter())  # SEC23-M7
    _logger.addHandler(_memory_handler)

    return _logger


def get_logger(name: str = "") -> logging.Logger:
    parent = setup_logging()
    if name:
        return parent.getChild(name)
    return parent


def get_memory_handler() -> InMemoryHandler:
    setup_logging()
    # LOW-14 fix: assert is stripped by python -O; use an explicit RuntimeError
    # so the caller always gets a meaningful message even in optimised mode.
    if _memory_handler is None:
        raise RuntimeError(
            "get_memory_handler() called before setup_logging() completed"
        )
    return _memory_handler

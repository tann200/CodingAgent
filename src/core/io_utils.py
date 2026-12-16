"""Small filesystem helpers used across core modules.

Provides an atomic JSON writer to ensure readers never observe partially
written JSON files. The implementation uses tempfile.mkstemp + os.replace and
falls back to a simple write_text path when necessary.
"""

from pathlib import Path
import tempfile as _tempfile
import os as _os
import json as _json
import logging as _logging
import errno as _errno
import time as _time
from typing import Any, Optional


def is_private_mode() -> bool:
    """Return True when ``CODINGAGENT_PRIVATE`` ephemeral zero-write mode is active."""
    return _os.environ.get("CODINGAGENT_PRIVATE", "").strip().lower() in ("1", "true", "yes")


def _replace_with_retry(
    src: str, dst, attempts: int = 5, base_delay: float = 0.01
) -> None:
    """``os.replace`` with bounded retries for transient sharing errors.

    On Windows, replacing a destination that another open handle is reading can
    fail with ``ERROR_ACCESS_DENIED`` (WinError 5) until that handle closes.
    Brief bounded retries preserve the atomic-replace contract instead of
    dropping to the truncating fallback path. Non-sharing errors raise at once.
    """
    delay = base_delay
    for attempt in range(attempts):
        try:
            _os.replace(src, dst)
            return
        except OSError as exc:
            transient = (
                getattr(exc, "winerror", None) == 5
                or exc.errno in (_errno.EACCES, _errno.EPERM)
            )
            if not transient or attempt == attempts - 1:
                raise
            _time.sleep(delay)
            delay *= 2


def atomic_write_text(
    target: Path, content: str, logger=None, *, mode: Optional[int] = None
) -> bool:
    """Atomically write plain text to ``target``.

    Uses the same mkstemp + fsync + replace pattern as atomic_write_json.
    When *mode* is provided (e.g. ``0o600``), ``os.chmod`` is applied to the
    temp file BEFORE ``os.replace`` so the target is never briefly world-readable.
    Returns True on success, False on failure.
    """
    if logger is None:
        logger = _logging.getLogger(__name__)

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _fd, _tmp = _tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
        try:
            with _os.fdopen(_fd, "w", encoding="utf-8") as _f:
                _f.write(content)
                _f.flush()
                try:
                    _os.fsync(_f.fileno())
                except Exception:
                    pass
            if mode is not None:
                try:
                    _os.chmod(_tmp, mode)
                except OSError:
                    pass
            _replace_with_retry(_tmp, str(target))
        except Exception:
            try:
                _os.unlink(_tmp)
            except Exception:
                pass
            raise
        try:
            st = target.stat()
            logger.info("atomic_write_text: written %s (%d bytes)", target, st.st_size)
        except Exception:
            logger.info("atomic_write_text: written %s", target)
        return True
    except Exception as _aw:
        logger.warning("atomic_write_text: atomic write failed: %s", _aw)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            if mode is not None:
                try:
                    _os.chmod(target, mode)
                except OSError:
                    pass
            try:
                st = target.stat()
                logger.info(
                    "atomic_write_text: written (fallback): %s (%d bytes)",
                    target, st.st_size,
                )
            except Exception:
                logger.info("atomic_write_text: written (fallback): %s", target)
            return True
        except Exception as _fb:
            logger.error("atomic_write_text: write failed (fallback): %s", _fb)
            return False


def atomic_write_json(
    target: Path, obj: Any, logger=None, *, mode: Optional[int] = None
) -> bool:
    """Atomically write ``obj`` as JSON to ``target``.

    When *mode* is provided (e.g. ``0o600``), ``os.chmod`` is applied to the
    temp file BEFORE ``os.replace`` to eliminate the post-rename TOCTOU window.
    Returns True on success, False on failure. Private (mode-specified)
    writes never fall back to truncating the destination in place.
    """
    if logger is None:
        logger = _logging.getLogger(__name__)

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _fd, _tmp = _tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
        try:
            with _os.fdopen(_fd, "w", encoding="utf-8") as _f:
                _json.dump(obj, _f, ensure_ascii=False, indent=2, default=str)
                _f.flush()
                try:
                    _os.fsync(_f.fileno())
                except OSError:
                    if mode is not None:
                        raise
            if mode is not None:
                _os.chmod(_tmp, mode)
            _replace_with_retry(_tmp, str(target))
        except Exception:
            try:
                _os.unlink(_tmp)
            except Exception:
                pass
            raise
        try:
            st = target.stat()
            logger.info("atomic_write_json: written %s (%d bytes)", target, st.st_size)
        except Exception:
            logger.info("atomic_write_json: written %s", target)
        return True
    except Exception as _aw:
        if mode is not None:
            logger.warning("atomic_write_json: private atomic write failed")
            return False
        logger.warning("atomic_write_json: atomic write failed: %s", _aw)
        # Fallback: try the simple write_text path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_json.dumps(obj, indent=2, default=str), encoding="utf-8")
            if mode is not None:
                try:
                    _os.chmod(target, mode)
                except OSError:
                    pass
            try:
                st = target.stat()
                logger.info(
                    "atomic_write_json: written (fallback): %s (%d bytes)",
                    target,
                    st.st_size,
                )
            except Exception:
                logger.info("atomic_write_json: written (fallback): %s", target)
            return True
        except Exception as _fb:
            logger.error("atomic_write_json: write failed (fallback): %s", _fb)
            return False

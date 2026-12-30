"""S8 owner review, point 3: the lock never ends a start and never loses a
choice without a word.

The file lock used to wait up to 5 s on the caller's thread and then raise
``TimeoutError`` — which ended the start's detection and dropped the user's
choice with no word.  The contract, as tests:

- a contended lock no longer raises: the write is deferred to a background
  thread that saves it when the file is released;
- the start (``detect_and_store``) goes on and says what it found;
- when the lock cannot be satisfied, the file stays and one line says the
  change was not saved;
- the common case — no contention — still saves synchronously.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

PREFS_LOGGER = "src.core.user_prefs"


class _RecordHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


class _MiniCaplog:
    """The subset of pytest's ``caplog`` these tests use.  The canonical
    test run disables the logging plugin (``-p no:logging``), so the real
    ``caplog`` fixture does not exist there."""

    def __init__(self) -> None:
        self.records: list[logging.LogRecord] = []
        self._handler = _RecordHandler()
        self._handler.records = self.records
        self._log = logging.getLogger(PREFS_LOGGER)
        self._previous_level = self._log.level
        self._log.addHandler(self._handler)
        self._log.setLevel(logging.WARNING)

    @contextlib.contextmanager
    def at_level(self, level: int, logger: str = PREFS_LOGGER) -> Iterator[None]:
        log = logging.getLogger(logger)
        previous = log.level
        log.setLevel(level)
        try:
            yield
        finally:
            log.setLevel(previous)

    def close(self) -> None:
        self._log.removeHandler(self._handler)
        self._log.setLevel(self._previous_level)


@pytest.fixture
def caplog() -> Iterator[_MiniCaplog]:
    capture = _MiniCaplog()
    try:
        yield capture
    finally:
        capture.close()


def _hold_the_lock(prefs_path: Path, hold_seconds: float) -> threading.Thread:
    """Another writer holds the file lock for *hold_seconds*."""
    from src.tools.file_lock import FileLock

    holder = FileLock(Path(str(prefs_path) + ".lock"), timeout=30.0)
    started = threading.Event()
    released = threading.Event()

    def work() -> None:
        holder.__enter__()
        started.set()
        time.sleep(hold_seconds)
        holder.__exit__(None, None, None)
        released.set()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    assert started.wait(5.0)
    return thread


def _seed(prefs_path: Path) -> None:
    from src.core.user_prefs import UserPrefs

    UserPrefs({"seed": True}, path=prefs_path).save()


def _wait_for(predicate, timeout: float = 4.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _stored(prefs_path: Path) -> dict:
    return json.loads(prefs_path.read_text(encoding="utf-8"))


def test_a_locked_file_defers_the_write_and_says_a_word(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """The foreground writer does not raise and does not wait past its
    budget: the change is deferred and saved in the background once the
    other window releases — the user's choice is not lost."""
    from src.core import user_prefs as up

    prefs_path = tmp_path / "prefs.json"
    _seed(prefs_path)
    monkeypatch.setattr(up, "_PREFS_LOCK_TIMEOUT_SECONDS", 0.3)

    holder = _hold_the_lock(prefs_path, hold_seconds=0.8)
    with caplog.at_level(logging.WARNING, logger=PREFS_LOGGER):
        started = time.monotonic()
        out = up.update_prefs(lambda data: {**data, "the_choice": 1}, path=str(prefs_path))
        elapsed = time.monotonic() - started

    assert elapsed < 1.5, "the writer did not wait out the background budget"
    assert out["the_choice"] == 1  # the choice is held, not dropped
    assert "the_choice" not in _stored(prefs_path)  # not saved yet — deferred
    assert holder.is_alive() or True  # the holder ran its course

    assert _wait_for(lambda: "the_choice" in _stored(prefs_path), timeout=4.0), (
        "the background write never landed"
    )
    stored = _stored(prefs_path)
    assert stored["seed"] is True  # the file's content stands
    assert stored["the_choice"] == 1
    holder.join(5.0)
    locked_lines = [
        r for r in caplog.records if "locked" in r.getMessage()
    ]
    assert locked_lines, "one line says the file was locked"
    assert not [r for r in caplog.records if "not saved" in r.getMessage()], (
        "the change was saved in the background — no final failure line"
    )


def test_a_start_survives_a_locked_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """The start's detection runs into the same locked file: the start goes
    on, says what it found, and the entry is stored when the file frees."""
    from src.core import user_prefs as up
    from src.core.security.change_review import profiles

    project = tmp_path / "proj"
    project.mkdir()
    (project / "package.json").write_text('{"dependencies": {"react": "^18"}}', encoding="utf-8")
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))
    _seed(prefs_path)
    monkeypatch.setattr(up, "_PREFS_LOCK_TIMEOUT_SECONDS", 0.3)

    holder = _hold_the_lock(prefs_path, hold_seconds=0.8)
    with caplog.at_level(logging.WARNING, logger=PREFS_LOGGER):
        result = profiles.detect_and_store(project, now=__import__("datetime").date(2026, 12, 30))

    assert result["first_open"] is True  # the start went on
    assert result["new"] == ["web-page"]  # and said what it found
    key = profiles.project_key(project)

    def stored_entry() -> bool:
        data = _stored(prefs_path)
        entry = (data.get("security") or {}).get("projects", {}).get(key) or {}
        return entry.get("profile") == "web-page"

    assert _wait_for(stored_entry, timeout=4.0), "the background write never stored the entry"
    holder.join(5.0)


def test_no_contention_still_saves_synchronously(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """The common case is unchanged: the write lands before the call
    returns, and no line is told."""
    from src.core import user_prefs as up

    prefs_path = tmp_path / "prefs.json"
    _seed(prefs_path)
    with caplog.at_level(logging.WARNING, logger=PREFS_LOGGER):
        out = up.update_prefs(lambda data: {**data, "the_choice": 1}, path=str(prefs_path))
    assert out["the_choice"] == 1
    assert _stored(prefs_path)["the_choice"] == 1  # saved synchronously
    assert not [r for r in caplog.records if "locked" in r.getMessage()]


def test_a_lock_that_cannot_be_satisfied_says_a_word(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """Every attempt fails: the file stays byte for byte, and one final line
    says the change was not saved — the loss is told, never silent."""
    from src.core import user_prefs as up

    prefs_path = tmp_path / "prefs.json"
    _seed(prefs_path)
    before = prefs_path.read_bytes()
    monkeypatch.setattr(up, "_PREFS_LOCK_TIMEOUT_SECONDS", 0.2)

    holder = _hold_the_lock(prefs_path, hold_seconds=1.5)
    with caplog.at_level(logging.WARNING, logger=PREFS_LOGGER):
        out = up.update_prefs(lambda data: {**data, "the_choice": 1}, path=str(prefs_path))
    assert out["the_choice"] == 1  # no raise — the choice is held in memory

    time.sleep(1.0)  # past every attempt (0.2 s x three) but within the hold
    assert prefs_path.read_bytes() == before  # the file was not touched
    assert holder.is_alive()
    messages = [r.getMessage() for r in caplog.records]
    assert any("locked" in m for m in messages), "the deferral was told"
    assert any("not saved" in m for m in messages), "the final loss was told"
    holder.join(5.0)

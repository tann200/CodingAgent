"""S8 owner review, point 1 (P0): settings survive a failed read.

``update_prefs(strict=False)`` used to treat an unreadable file as empty and
save it: one failed read at the start (Windows, ``os.replace``) removed
``providers`` and ``selected_model_provider`` from the file.  The contract,
as tests:

- a blocked read is retried for a short time; a save after a successful
  retry keeps every earlier key;
- a read that keeps failing writes nothing — the file stays byte for byte —
  one line tells the user and the start goes on;
- only "file does not exist" counts as empty;
- a start without a change does not touch the file;
- plain reads retry the same way (``UserPrefs.load``), so
  ``get_active_provider_name`` cannot answer "basalt" off a failed read.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

DAY = date(2026, 12, 30)

#: The logger that must tell the user about a failed read — one line.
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


@pytest.fixture
def prefs_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    p = tmp_path / "prefs.json"
    p.write_text(
        json.dumps(
            {
                "selected_model_provider": "desk",
                "providers": {"desk": {"active": True}},
                "modes": {"default": "m1"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODINGAGENT_PREFS", str(p))
    return p


def _block_first_read(monkeypatch: pytest.MonkeyPatch, times: int = 1) -> dict:
    """Make the next *times* ``Path.read_text`` calls raise PermissionError.

    This is the Windows ``os.replace`` block: the file is there, one read
    fails, the next one succeeds.
    """
    real = Path.read_text
    state = {"calls": 0}

    def flaky(self: Path, *args, **kwargs):
        state["calls"] += 1
        if state["calls"] <= times:
            raise PermissionError(13, "blocked by the other window")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky)
    return state


def _block_every_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(self: Path, *args, **kwargs):
        raise PermissionError(13, "blocked by the other window")

    monkeypatch.setattr(Path, "read_text", blocked)


# --- the owner's three named tests -------------------------------------------


def test_one_permission_error_on_read_is_retried_and_nothing_is_lost(
    prefs_file: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """One failed read, then the file: the retry gets it and the save keeps
    every earlier key — ``providers`` and ``selected_model_provider`` stand."""
    from src.core.user_prefs import update_prefs

    _block_first_read(monkeypatch, times=1)
    with caplog.at_level(logging.WARNING, logger=PREFS_LOGGER):
        out = update_prefs(lambda data: {**data, "new_key": 1}, path=str(prefs_file))

    assert out["new_key"] == 1
    stored = json.loads(prefs_file.read_text(encoding="utf-8"))
    assert stored["selected_model_provider"] == "desk"  # not lost
    assert stored["providers"]["desk"]["active"] is True  # not lost
    assert stored["modes"]["default"] == "m1"  # not lost
    assert not [r for r in caplog.records if "could not be read" in r.getMessage()]


def test_a_read_that_keeps_failing_writes_nothing(
    prefs_file: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """The retry is exhausted: the file stays byte for byte, one line tells
    the user, and the call returns instead of raising — the start goes on."""
    from src.core.user_prefs import update_prefs

    before = prefs_file.read_bytes()
    _block_every_read(monkeypatch)
    with caplog.at_level(logging.WARNING, logger=PREFS_LOGGER):
        out = update_prefs(lambda data: {**data, "new_key": 1}, path=str(prefs_file))

    assert isinstance(out, dict)  # no raise — the start goes on
    assert prefs_file.read_bytes() == before  # byte for byte
    stored = json.loads(prefs_file.read_bytes())  # read_text is blocked here
    assert "new_key" not in stored  # the change was not written over the file
    assert stored["selected_model_provider"] == "desk"
    # A thread that an earlier test left may read too; it is not this call.
    failures = [r for r in caplog.records if "could not be read" in r.getMessage() and r.thread == threading.get_ident()]
    assert len(failures) == 1, "one line tells the user about the failed read"


def test_a_start_without_a_change_does_not_touch_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every start runs the detection; a start that finds nothing new must
    not write the file at all."""
    from src.core.security.change_review import profiles
    from src.core import user_prefs as up

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", tmp_path / "home.json")
    monkeypatch.delenv("CODINGAGENT_ON_FAILURE", raising=False)

    project = tmp_path / "proj"
    (project).mkdir()
    (project / "package.json").write_text('{"dependencies": {"react": "^18"}}', encoding="utf-8")

    saves = {"n": 0}
    real_save = up.UserPrefs.save

    def counting_save(self: up.UserPrefs) -> None:
        saves["n"] += 1
        real_save(self)

    monkeypatch.setattr(up.UserPrefs, "save", counting_save)

    first = profiles.detect_and_store(project, now=DAY)
    assert first["first_open"] is True
    assert saves["n"] == 1  # the first open stores the entry
    prefs_path = tmp_path / "prefs.json"
    before = prefs_path.read_bytes()

    second = profiles.detect_and_store(project, now=DAY)
    assert second["first_open"] is False
    assert second["new"] == []  # nothing new was found
    assert prefs_path.read_bytes() == before  # the file was not touched
    assert saves["n"] == 1  # and nothing was written again


# --- the same rules for plain reads and for the empty-file case ---------------


def test_plain_read_retries_too(prefs_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``UserPrefs.load`` — the read behind ``get_active_provider_name`` —
    retries one blocked read instead of answering with an empty file."""
    from src.core.user_prefs import UserPrefs

    _block_first_read(monkeypatch, times=1)
    loaded = UserPrefs.load(path=str(prefs_file))
    assert loaded.data["selected_model_provider"] == "desk"  # not {}
    assert loaded.data["modes"]["default"] == "m1"


def test_only_a_missing_file_counts_as_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that does not exist is the one empty case: the first write
    creates it with the change."""
    from src.core.user_prefs import update_prefs

    p = tmp_path / "prefs.json"
    assert not p.exists()
    out = update_prefs(lambda data: {**data, "k": 1}, path=str(p))
    assert out["k"] == 1
    assert json.loads(p.read_text(encoding="utf-8")) == {"k": 1}


def test_broken_json_is_a_failed_read_not_an_empty_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """Broken JSON is a failed read (not "does not exist"): nothing is
    written over it, one line is told, and the strict read still raises."""
    from src.core.user_prefs import UserPrefs, update_prefs

    p = tmp_path / "prefs.json"
    p.write_text("{truncated", encoding="utf-8")
    before = p.read_bytes()

    with caplog.at_level(logging.WARNING, logger=PREFS_LOGGER):
        out = update_prefs(lambda data: {**data, "x": 1}, path=str(p))
    assert isinstance(out, dict)
    assert p.read_bytes() == before  # byte for byte
    failures = [r for r in caplog.records if "could not be read" in r.getMessage()]
    assert len(failures) == 1

    # the existing contract stands: non-strict reads see nothing, strict raises
    assert UserPrefs.load(path=str(p)).data == {}
    with pytest.raises(OSError, match="^preferences_read_failed$"):
        UserPrefs.load(path=str(p), strict=True)

import asyncio
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import os
from src.core.io_utils import atomic_write_json
from src.core.paths import get_prefs_path
from src.core.security.key_store import DPAPI_PREFIX, protect, reveal

DEFAULT_FILENAME = os.getenv("CODINGAGENT_PREFS") or str(get_prefs_path())
_INITIAL_DEFAULT_FILENAME = DEFAULT_FILENAME

logger = logging.getLogger(__name__)


def _default_prefs_path() -> Path:
    """Resolve the default prefs path, honoring runtime CODINGAGENT_PREFS / CODINGAGENT_DATA_DIR."""
    env_override = os.getenv("CODINGAGENT_PREFS")
    if env_override:
        return Path(env_override)
    if DEFAULT_FILENAME != _INITIAL_DEFAULT_FILENAME:
        return Path(DEFAULT_FILENAME)
    return get_prefs_path()


# ── The one locked read-modify-write on the preferences file ────────────────
#
# set_project_security loads the whole file, changes one part and saves the
# whole file; with no lock, a save made by a window between that load and
# that save is written back over (the owner reproduced it on f8ff6b9: the
# user chose "basalt", and afterwards the file said "old").  update_prefs
# takes the lock — a thread lock in this process and a file lock against
# other processes, so two open windows serialize — loads fresh, applies the
# change and saves.  Every writer of the file goes through it.
#
# S8 review points 1 and 3 (owner, 2026-12-30): a file that could not be
# read is never written over — only a missing file counts as empty — and a
# contended lock never raises on the caller's thread: the write is deferred
# to a background thread and told in one line, so a start or a choice is
# never lost without a word.

_PREFS_LOCK_TIMEOUT_SECONDS = 5.0
#: S8 review point 3: the deferred write makes at most this many further
#: attempts before the last line ("the change was not saved") is told.
_PREFS_LOCK_BACKGROUND_ATTEMPTS = 2
#: S8 review point 1: a blocked read (Windows, os.replace) is retried
#: briefly — with these delays — before it counts as a failed read.
_PREFS_READ_RETRY_DELAYS = (0.05, 0.1, 0.2)
#: The thread of a window waits at most this long for the lock.
_PREFS_WINDOW_PATIENCE_SECONDS = 0.2
#: A window sets this to show the user what the log says.
on_notice: Optional[Callable[[str], None]] = None
#: The changes that wait for the lock, by file, oldest first.
_waiting: Dict[str, List[Tuple[Callable[[Dict[str, Any]], Dict[str, Any]], bool]]] = {}
_waiting_guard = threading.Lock()
_prefs_thread_locks: Dict[str, threading.Lock] = {}
_prefs_thread_locks_guard = threading.Lock()


def _prefs_thread_lock(path: Path) -> threading.Lock:
    """The in-process lock for one prefs path.  The file lock alone does not
    serialize two threads of one process on Windows (the O_EXCL fallback
    refuses to reclaim a lock held by its own process), so both are taken."""
    key = str(path)
    with _prefs_thread_locks_guard:
        lock = _prefs_thread_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _prefs_thread_locks[key] = lock
        return lock


def update_prefs(
    change: Callable[[Dict[str, Any]], Dict[str, Any]],
    *,
    path: Optional[str] = None,
    strict: bool = False,
) -> Dict[str, Any]:
    """The one locked read-modify-write on the preferences file.

    Takes the lock, loads the file fresh, applies *change* — which receives
    the freshly loaded data and returns the data to save — saves the whole
    file, and returns the saved data.  A save another writer made between
    this load and this save is in the fresh data *change* sees: a stale copy
    cannot be written back over it.  Secrets keep their reveal/protect round
    trip, as every other write does.

    *strict* raises when the file cannot be read, as ``UserPrefs.load`` does.
    S8 review point 1: without it, a file that could not be read is kept —
    never written over; only a missing file counts as empty, one line tells
    the user, and the change is applied to the empty view instead.  Data
    that did not change is not written either: a start without a change
    leaves the file alone.

    S8 review point 3: a contended lock never raises ``TimeoutError``.  The
    wait is bounded; when it expires the whole read-modify-write is deferred
    to a background thread that saves it when the file frees — one line is
    told at the deferral, and if every attempt fails a final line says the
    change was not saved.  The returned data is then the change applied to
    a fresh read that is not saved yet.
    """
    p = Path(path) if path else _default_prefs_path()
    from src.tools.file_lock import FileLock

    with _waiting_guard:
        behind_others = str(p) in _waiting
    if behind_others:  # an earlier change still waits: this one goes after it, never before
        return _defer_and_return(change, p, strict)
    patience = _patience()
    thread_lock = _prefs_thread_lock(p)
    if not thread_lock.acquire(timeout=patience):
        return _defer_and_return(change, p, strict)
    try:
        try:
            with FileLock(Path(str(p) + ".lock"), timeout=patience):
                return _locked_rmw(change, p, strict)
        except TimeoutError:
            return _defer_and_return(change, p, strict)
    finally:
        thread_lock.release()


def _patience() -> float:
    """How long the caller may wait for the lock.  The thread of a window runs
    an event loop and draws the screen: it waits only a moment."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _PREFS_LOCK_TIMEOUT_SECONDS
    return min(_PREFS_LOCK_TIMEOUT_SECONDS, _PREFS_WINDOW_PATIENCE_SECONDS)


def _tell(words: str) -> None:
    """The log, and the window when one is open."""
    logger.warning(words)
    if on_notice is not None:
        try:
            on_notice(words)
        except Exception:
            logger.debug("no window for the notice")


def _locked_rmw(
    change: Callable[[Dict[str, Any]], Dict[str, Any]], p: Path, strict: bool
) -> Dict[str, Any]:
    """The read-modify-write under both locks; raises ``TimeoutError`` when
    the file lock cannot be taken in time."""
    prefs = UserPrefs.load(str(p), strict=strict)
    if prefs._read_failed:
        # S8 review point 1: the read failed — the file is kept as it is and
        # nothing is written over it.  The change is applied to the empty
        # view so the caller still receives the data it would have produced.
        _tell(f"The settings file {p} cannot be read. It is kept as it is, and this change is not saved.")
        new = change(prefs.data)
        if isinstance(new, dict):
            prefs.data = new
        return prefs.data
    before = _canonical(prefs.data)
    new = change(prefs.data)
    if not isinstance(new, dict):
        prefs.save()
        return prefs.data
    prefs.data = new
    if _canonical(new) == before:
        # S8 review point 1: the data did not change — the file is not
        # touched.  A start without a change no longer writes.
        return prefs.data
    prefs.save()
    return prefs.data


def _canonical(data: Dict[str, Any]) -> str:
    """A stable rendering of the data, to compare before and after a change."""
    return json.dumps(data, sort_keys=True, default=str)


def _read_prefs_text_with_retry(p: Path) -> str:
    """Read the file, retrying a blocked read briefly (Windows, os.replace).
    A missing file propagates as ``FileNotFoundError`` — the one empty case;
    other errors propagate when every attempt failed."""
    for attempt in range(len(_PREFS_READ_RETRY_DELAYS) + 1):
        try:
            return p.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise
        except OSError:
            if attempt == len(_PREFS_READ_RETRY_DELAYS):
                raise
            time.sleep(_PREFS_READ_RETRY_DELAYS[attempt])
    raise OSError("unreachable")  # pragma: no cover


def _defer_and_return(
    change: Callable[[Dict[str, Any]], Dict[str, Any]], p: Path, strict: bool
) -> Dict[str, Any]:
    """S8 review point 3: the lock belongs to another writer.  One line is
    told; the change is not lost — a background thread saves it; the caller
    gets the change applied to a fresh read that is not saved yet."""
    logger.warning(
        "the preferences file is locked by another writer; "
        "the change will be saved in the background"
    )  # no notice: the next word is only needed when it fails
    best_effort = _deferred_result(change, p, strict)
    _start_background_save(change, p, strict)
    return best_effort


def _deferred_result(
    change: Callable[[Dict[str, Any]], Dict[str, Any]], p: Path, strict: bool
) -> Dict[str, Any]:
    prefs = UserPrefs.load(str(p), strict=strict)
    new = change(prefs.data)
    if isinstance(new, dict):
        prefs.data = new
    return prefs.data


def _start_background_save(
    change: Callable[[Dict[str, Any]], Dict[str, Any]], p: Path, strict: bool
) -> None:
    """The deferred writes of one file run here, in the order they were made —
    never on the window's thread.  One worker for each file.  It is no daemon:
    a program that ends waits for it, so the last choice is not lost."""
    key = str(p)
    with _waiting_guard:
        if key in _waiting:
            _waiting[key].append((change, strict))
            return
        _waiting[key] = [(change, strict)]
    threading.Thread(target=_save_waiting, args=(p,), daemon=False, name="prefs-deferred-save").start()


def _save_waiting(p: Path) -> None:
    from src.tools.file_lock import FileLock

    key = str(p)
    failures = 0
    while True:
        with _waiting_guard:
            if not _waiting.get(key):
                _waiting.pop(key, None)
                return
            change, strict = _waiting[key][0]
        saved, why = False, ""
        thread_lock = _prefs_thread_lock(p)
        if thread_lock.acquire(timeout=_PREFS_LOCK_TIMEOUT_SECONDS):
            try:
                with FileLock(Path(str(p) + ".lock"), timeout=_PREFS_LOCK_TIMEOUT_SECONDS):
                    _locked_rmw(change, p, strict)
                    saved = True
            except TimeoutError:
                pass
            except Exception as exc:
                why = type(exc).__name__
            finally:
                thread_lock.release()
        if saved:
            failures = 0
        elif why:
            _tell(f"A change of the settings was not saved ({why}).")
        else:
            failures += 1
            if failures <= _PREFS_LOCK_BACKGROUND_ATTEMPTS:
                continue
            with _waiting_guard:
                _waiting.pop(key, None)
            _tell("The settings file is still locked by another program; the change was not saved.")
            return
        with _waiting_guard:
            _waiting[key].pop(0)


class UserPrefs:
    def __init__(
        self, data: Optional[Dict[str, Any]] = None, path: Optional[Path] = None
    ):
        self.path = Path(path) if path else _default_prefs_path()
        self.data = data or {}
        # S8 review point 1: set by ``load`` when the file could not be read —
        # the file is kept and nothing is written over it.
        self._read_failed = False
        # CODE_QUALITY_AUDIT #8 fix: the three lines below previously assigned
        # instance attributes that shadow the @property descriptors defined later
        # in this class.  Since the properties already read from self.data, the
        # assignments caused a double-write on every construction (setter invoked
        # from __init__, then the property re-reads the same value from self.data).
        # Removing the redundant assignments lets the @property descriptors handle
        # all reads/writes cleanly; self.data is the single source of truth.
        # Defaults that were previously set here are now handled by the property
        # getters (which return self.data.get(..., default)).
        # N3 (TUI-8): stored api_key values that cannot be revealed (such as
        # after a copy to another computer) are kept here as their original
        # stored strings, so the next save keeps them unless a new key was
        # set.  This is instance state, not part of self.data.
        self._unrevealable: Dict[Tuple[str, str], str] = {}

    @classmethod
    def load(cls, path: Optional[str] = None, *, strict: bool = False) -> "UserPrefs":
        p = Path(path) if path else _default_prefs_path()
        read_failed = False
        try:
            text = _read_prefs_text_with_retry(p)
            d = json.loads(text)
            if not isinstance(d, dict):
                raise ValueError
        except FileNotFoundError:
            d = {}
        except (OSError, ValueError) as exc:
            read_failed = True
            if strict:
                raise OSError("preferences_read_failed") from None
            # S8 review point 1: one line tells the user — the file is kept
            # as it is and this read sees nothing.
            logger.warning(
                "the preferences file could not be read (%s); it is kept as it is",
                type(exc).__name__,
            )
            d = {}
        prefs = cls(data=d, path=p)
        prefs._read_failed = read_failed
        prefs._reveal_stored_api_keys()
        prefs._reveal_stored_jenkins_token()
        return prefs

    def _reveal_stored_api_keys(self) -> None:
        """Reveal every ``providers.*.api_key`` so memory holds plain text.

        A plain key from before encryption reveals itself and stays plain in
        memory; it is encrypted at the next save.  A ``dpapi:`` value that
        cannot be revealed counts as missing: one log line names the
        provider and never the value, and the stored string is kept for the
        next save.
        """
        providers = self.data.get("providers")
        if not isinstance(providers, dict):
            return
        for provider_name in sorted(providers):
            provider = providers[provider_name]
            if not isinstance(provider, dict):
                continue
            stored = provider.get("api_key")
            if not isinstance(stored, str) or not stored:
                continue
            plain = reveal(stored)
            if plain is None:
                self._unrevealable[(provider_name, "api_key")] = stored
                provider["api_key"] = None
                logger.warning(
                    "api key of provider %s could not be revealed; it counts as missing",
                    provider_name,
                )
            else:
                provider["api_key"] = plain

    def _reveal_stored_jenkins_token(self) -> None:
        """Reveal the stored Jenkins token so memory holds plain text.

        The same rule as the provider api keys (TUI-8): a plain token
        reveals itself and stays plain in memory; it is encrypted at the
        next save.  A ``dpapi:`` token that cannot be revealed counts as
        missing: one log line names the setting and never the value, and
        the stored string is kept for the next save.
        """
        jenkins = self.data.get("jenkins")
        if not isinstance(jenkins, dict):
            return
        stored = jenkins.get("token")
        if not isinstance(stored, str) or not stored:
            return
        plain = reveal(stored)
        if plain is None:
            self._unrevealable[("jenkins", "token")] = stored
            jenkins["token"] = None
            logger.warning("the Jenkins token could not be revealed; it counts as missing")
        else:
            jenkins["token"] = plain

    def _protected_data(self) -> Dict[str, Any]:
        """A copy of ``self.data`` with every secret protected for storage.

        ``self.data`` itself is not changed: in memory the key stays plain.
        A value that cannot be revealed keeps its stored string unless a new
        key was set; an already stored ``dpapi:`` value is not protected
        twice.  The Jenkins token (CI-4) follows the same rule as the
        provider api keys.
        """
        out = dict(self.data)
        providers = self.data.get("providers")
        if isinstance(providers, dict):
            new_providers: Dict[str, Any] = {}
            for provider_name, provider in providers.items():
                if not isinstance(provider, dict) or "api_key" not in provider:
                    new_providers[provider_name] = provider
                    continue
                new_provider = dict(provider)
                value = provider["api_key"]
                stored = self._unrevealable.get((provider_name, "api_key"))
                if value is None and stored is not None:
                    new_provider["api_key"] = stored
                elif isinstance(value, str) and value and not value.startswith(DPAPI_PREFIX):
                    new_provider["api_key"] = protect(value)
                new_providers[provider_name] = new_provider
            out["providers"] = new_providers
        jenkins = self.data.get("jenkins")
        if isinstance(jenkins, dict) and "token" in jenkins:
            new_jenkins = dict(jenkins)
            value = jenkins["token"]
            stored = self._unrevealable.get(("jenkins", "token"))
            if value is None and stored is not None:
                new_jenkins["token"] = stored
            elif isinstance(value, str) and value and not value.startswith(DPAPI_PREFIX):
                new_jenkins["token"] = protect(value)
            out["jenkins"] = new_jenkins
        return out

    def save(self) -> None:
        if not atomic_write_json(self.path, self._protected_data(), logger=logger, mode=0o600):
            raise OSError("preferences_write_failed")

    def get_provider_setting(self, provider_name: str, key: str) -> Optional[Any]:
        providers = self.data.get("providers", {})
        p = providers.get(provider_name.lower(), {})
        return p.get(key)

    def set_provider_setting(self, provider_name: str, key: str, value: Any) -> None:
        providers = self.data.setdefault("providers", {})
        p = providers.setdefault(provider_name.lower(), {})
        p[key] = value
        # also update attributes
        if key == "api_key":
            # Save through the one locked read-modify-write (S8 review, point 2):
            # the change is applied to the file's fresh content, so a
            # concurrent save is not written back over.
            p_key = provider_name.lower()

            def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
                entry = data.setdefault("providers", {}).setdefault(p_key, {})
                entry[key] = value
                return data

            update_prefs(_apply, path=str(self.path))

    def has_any_api_keys(self) -> bool:
        providers = self.data.get("providers", {})
        for p in providers.values():
            if p.get("api_key"):
                return True
        return False

    def get_provider_key(self, name: str) -> Optional[str]:
        return self.get_provider_setting(name, "api_key")

    # ---- Jenkins settings of the user (CI-4, day ticket D3) ----

    def get_jenkins_settings(self) -> Dict[str, str]:
        """The saved Jenkins settings: address, user name, token, ca_file."""
        jenkins = self.data.get("jenkins")
        if not isinstance(jenkins, dict):
            return {}
        return {key: value for key, value in jenkins.items() if isinstance(value, str)}

    def set_jenkins_settings(
        self, address: str, user: str, token: str, ca_file: Optional[str] = None
    ) -> None:
        settings: Dict[str, str] = {"address": address, "user": user, "token": token}
        if ca_file:
            settings["ca_file"] = ca_file
        self.data["jenkins"] = settings
        # S8 review, point 2: the locked read-modify-write — the change is
        # applied to the file's fresh content, never over a concurrent save.
        update_prefs(lambda data: {**data, "jenkins": settings}, path=str(self.path))

    def clear_jenkins_settings(self) -> None:
        self.data.pop("jenkins", None)
        update_prefs(
            lambda data: {k: v for k, v in data.items() if k != "jenkins"},
            path=str(self.path),
        )

    def get_mode_model(self, mode: str) -> Optional[str]:
        modes = self.data.get("modes", {})
        return modes.get(mode)

    def set_mode_model(self, mode: str, model: str) -> None:
        modes = self.data.setdefault("modes", {})
        modes[mode] = model
        update_prefs(
            lambda data: {**data, "modes": {**(data.get("modes") or {}), mode: model}},
            path=str(self.path),
        )

    def update_provider_config(self, provider_key: str, **kwargs) -> None:
        providers = self.data.setdefault("providers", {})
        p = providers.setdefault(provider_key, {})
        for k, v in kwargs.items():
            p[k] = v

        def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
            entry = data.setdefault("providers", {}).setdefault(provider_key, {})
            for k, v in kwargs.items():
                entry[k] = v
            return data

        update_prefs(_apply, path=str(self.path))

    # legacy compatibility
    @property
    def selected_model_provider(self) -> Optional[str]:
        return self.data.get("selected_model_provider")

    @selected_model_provider.setter
    def selected_model_provider(self, v: Optional[str]) -> None:
        self.data["selected_model_provider"] = v

    @property
    def selected_model_name(self) -> Optional[str]:
        return self.data.get("selected_model_name")

    @selected_model_name.setter
    def selected_model_name(self, v: Optional[str]) -> None:
        self.data["selected_model_name"] = v

    @property
    def active_mode(self) -> str:
        return self.data.get("active_mode", "default")

    @active_mode.setter
    def active_mode(self, v: str) -> None:
        self.data["active_mode"] = v

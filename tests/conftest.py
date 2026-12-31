import os
import sys
import threading
import queue as _queue
from datetime import date

import pytest

# ruff: noqa: E501

# Ensure the repository root is on sys.path so `import src.*` works during pytest
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


_ORIG_HOME: str | None = os.environ.get("HOME")
_TEMP_HOME_OBJ = None


def pytest_configure(config):
    """Redirect HOME into a scoped TemporaryDirectory only if ~/.coding_agent/logs is non-writable."""
    global _ORIG_HOME, _TEMP_HOME_OBJ
    import tempfile
    from pathlib import Path

    _ORIG_HOME = os.environ.get("HOME")
    try:
        _probe_dir = Path.home() / ".coding_agent" / "logs"
        _probe_dir.mkdir(parents=True, exist_ok=True)
        _probe_file = _probe_dir / ".write_probe"
        with open(_probe_file, "a"):
            pass
        _probe_file.unlink(missing_ok=True)
    except Exception:
        _TEMP_HOME_OBJ = tempfile.TemporaryDirectory(prefix="codingagent_home_")
        os.environ["HOME"] = _TEMP_HOME_OBJ.name


def pytest_unconfigure(config):
    """Restore original HOME environment variable cleanly on pytest teardown."""
    global _TEMP_HOME_OBJ
    if _TEMP_HOME_OBJ is not None:
        if _ORIG_HOME is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = _ORIG_HOME
        _TEMP_HOME_OBJ.cleanup()
        _TEMP_HOME_OBJ = None


# --- DP-14 item 7: flake quarantine expiry gate ---
#
# Quarantine holds a known-flaky test out of the offline baseline (gate
# commands filter with ``-m "not quarantine"``).  The hold is a repair
# window, never a permanent exclusion: every pytest run validates each
# quarantine marker fail-closed — it must carry ``expires=YYYY-MM-DD``
# (the last allowed day) and a non-empty ``reason``, the window may not
# exceed ``_QUARANTINE_MAX_WINDOW_DAYS``, and an expired marker fails the
# run so the test is fixed or deliberately re-quarantined.  The cap and
# the frozen marker inventory are pinned in
# ``tests/unit/test_quality_gate_pins.py``.

_QUARANTINE_MAX_WINDOW_DAYS = 120


def _quarantine_violations(entries, today):
    """Return fail-closed violation messages for quarantine markers.

    ``entries`` is an iterable of ``(nodeid, marker_kwargs)`` pairs.
    ``today`` is injected so the check is deterministic under test.
    """
    violations = []
    for nodeid, kwargs in entries:
        expires_raw = kwargs.get("expires")
        reason = kwargs.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            violations.append(
                f"{nodeid}: @pytest.mark.quarantine requires a non-empty reason=..."
            )
        try:
            expires = date.fromisoformat(expires_raw)
        except (TypeError, ValueError):
            violations.append(
                f"{nodeid}: quarantine expires={expires_raw!r} is missing or "
                "not an ISO date (YYYY-MM-DD)"
            )
            continue
        window = (expires - today).days
        if window < 0:
            violations.append(
                f"{nodeid}: quarantine expired on {expires.isoformat()} "
                f"(today {today.isoformat()}); fix the test or re-quarantine "
                "with a fresh expires= date and reason"
            )
        elif window > _QUARANTINE_MAX_WINDOW_DAYS:
            violations.append(
                f"{nodeid}: quarantine window {window}d exceeds the "
                f"{_QUARANTINE_MAX_WINDOW_DAYS}d cap (expires "
                f"{expires.isoformat()}); quarantine cannot defer a test "
                "indefinitely"
            )
    return violations


#: R1: the live server tests are off by default.  They were never meant to
#: run here: without a server they fail, and with one they disturb it.  The
#: CI command excludes them by marker anyway; a bare local suite skips them
#: instead of failing.  ``CODINGAGENT_LIVE_TESTS=1`` opens the gate.
_LIVE_MARKERS = ("strata", "basalt")
_LIVE_ENV = "CODINGAGENT_LIVE_TESTS"
_LIVE_ON = ("1", "true", "yes", "on")


def pytest_collection_modifyitems(config, items):
    """DP-14 item 7: enforce quarantine marker hygiene and expiry.

    Runs on every pytest invocation (collection always reaches
    ``modifyitems``), so an expired or malformed quarantine marker fails
    the whole run — CI and local alike — instead of silently rotting.

    R1: the same hook keeps the live server tests off unless
    ``CODINGAGENT_LIVE_TESTS`` says otherwise.
    """
    entries = []
    for item in items:
        for marker in item.iter_markers("quarantine"):
            entries.append((item.nodeid, dict(marker.kwargs)))
    violations = _quarantine_violations(entries, date.today())
    if violations:
        pytest.exit(
            "quarantine marker violations (DP-14 expiry gate):\n"
            + "\n".join(f"  - {v}" for v in violations),
            returncode=1,
        )
    if os.getenv(_LIVE_ENV, "").strip().lower() not in _LIVE_ON:
        for item in items:
            if any(item.get_closest_marker(name) is not None for name in _LIVE_MARKERS):
                item.add_marker(
                    pytest.mark.skip(reason=f"live server test: set {_LIVE_ENV}=1 to run it")
                )


# Minimal synchronous Thread and ThreadPoolExecutor replacements used by
# the sync_threads fixture. These run submitted callables inline so tests
# that opt in via the fixture/marker become deterministic even when code
# under test uses ThreadPoolExecutor.
class _SyncThread:
    def __init__(
        self,
        group=None,
        target=None,
        name=None,
        args=(),
        kwargs=None,
        *,
        daemon=None,
    ):
        self.group = group
        self._target = target
        self.name = name or "SyncThread"
        self._args = args or ()
        self._kwargs = kwargs or {}
        self.daemon = daemon
        self.ident = None
        self._started = False
        self._finished = False

    def start(self):
        self._started = True
        self.ident = 0
        if self._target:
            try:
                self._target(*self._args, **self._kwargs)
            finally:
                self._finished = True
        else:
            self._finished = True

    def join(self, timeout=None):
        return None

    def is_alive(self):
        return self._started and not self._finished


class _SyncFuture:
    def __init__(self, fn, *args, **kwargs):
        try:
            self._result = fn(*args, **kwargs)
            self._exception = None
        except Exception as e:
            self._result = None
            self._exception = e

    def result(self, timeout=None):
        if self._exception:
            raise self._exception
        return self._result

    def add_done_callback(self, cb):
        try:
            cb(self)
        except Exception:
            # Callbacks must not raise inside tests
            pass

    def cancel(self):
        return False

    def cancelled(self):
        return False

    def done(self):
        return True


class _SyncThreadPoolExecutor:
    def __init__(self, max_workers=None, thread_name_prefix=""):
        # Parameters ignored; synchronous executor runs tasks inline
        pass

    def submit(self, fn, *args, **kwargs):
        return _SyncFuture(fn, *args, **kwargs)

    def map(self, fn, *iterables, timeout=None, chunksize=1):
        for args in zip(*iterables):
            yield fn(*args)

    def shutdown(self, wait=True, cancel_futures=False):
        return None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.shutdown()


@pytest.fixture
def sync_threads(monkeypatch):
    """Monkeypatch threading.Thread so .start() runs the target synchronously.

    Use in tests that need background workers to execute inline for determinism:

        def test_x(sync_threads):
            ...

    The patched Thread supports (target, args=(), kwargs=None, daemon=None).
    """
    import threading as _threading
    import concurrent.futures as _futures

    monkeypatch.setattr(_threading, "Thread", _SyncThread)
    # Replace ThreadPoolExecutor so executor.submit(...) executes inline
    monkeypatch.setattr(_futures, "ThreadPoolExecutor", _SyncThreadPoolExecutor)
    yield


@pytest.fixture(autouse=True)
def _apply_sync_threads_marker(request, monkeypatch):
    """Autouse helper: if a test is marked with @pytest.mark.sync_threads
    apply the same threading.Thread patch as the sync_threads fixture.

    This lets tests opt-in via marker instead of requesting the fixture.
    """
    marker = request.node.get_closest_marker("sync_threads")
    if not marker:
        # Nothing to do for unmarked tests
        yield
        return

    import threading as _threading
    import concurrent.futures as _futures

    monkeypatch.setattr(_threading, "Thread", _SyncThread)
    monkeypatch.setattr(_futures, "ThreadPoolExecutor", _SyncThreadPoolExecutor)
    yield


@pytest.fixture(autouse=True)
def _ignore_personal_skills(monkeypatch):
    """Keep skills that a developer installed for other agents out of the tests."""
    monkeypatch.setattr(
        "src.core.context.agent_brain_loading.USER_SKILL_DIRS",
        ((".codingagent/skills", "~/.codingagent"),),
    )


@pytest.fixture(autouse=True)
def _no_sandbox_setting_of_this_computer(request, monkeypatch):
    """Tests must not depend on ``"sandbox"`` in the real user config of the developer."""
    if "real_sandbox_setting" not in request.fixturenames:
        monkeypatch.setattr("src.tools.sandbox_setting._user_value", lambda: None)


@pytest.fixture
def real_sandbox_setting():
    """Read ``"sandbox"`` from the user config file, which the test has to replace."""


@pytest.fixture(autouse=True)
def _reset_tools_config():
    """Autouse fixture to reset src.tools.tools_config module-level state.

    This prevents tests from leaking mutated module-level configuration
    (context dir name, autonomous mode, etc.) between test cases which
    causes order-dependent failures. If the tools_config module is not
    importable in the current test environment we silently skip.
    """
    try:
        # Import lazily so tests that don't include src.tools still run.
        from src.tools import tools_config
    except Exception:
        # Nothing to do if the module isn't available
        yield
        return

    # Reset before the test and again after to be defensive.
    tools_config.reset_to_defaults()
    try:
        yield
    finally:
        try:
            tools_config.reset_to_defaults()
        except Exception:
            # Best-effort; don't fail tests if reset cannot run during teardown
            pass


@pytest.fixture
def configure_tools_config():
    """Fixture to configure src.tools.tools_config during a test.

    Yields a callable that accepts keyword args passed to tools_config.configure.
    Resets tools_config to defaults on teardown. If the module is not importable
    a no-op callable is yielded instead.
    """
    try:
        from src.tools import tools_config
    except Exception:
        # If the module isn't available, yield a no-op configurator
        yield lambda **kwargs: None
        return

    def _do_config(**kwargs):
        try:
            tools_config.configure(**kwargs)
        except Exception:
            # Best-effort; don't let test setup crash
            pass

    yield _do_config

    # Teardown: ensure defaults restored
    try:
        tools_config.reset_to_defaults()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _isolate_offline_provider_probes(request, monkeypatch):
    """Prevent unsolicited host network/loopback provider probes during offline tests.

    Tests marked ``real_llm`` or a live local-provider marker (``strata``,
    ``basalt``) keep live probing enabled.
    Tests that explicitly call ``ProviderManager.probe_providers()`` directly also
    continue to run normally.
    """
    if any(
        request.node.get_closest_marker(m) is not None
        for m in ("real_llm", "strata", "basalt")
    ):
        yield
        return
    monkeypatch.setenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", "1")
    yield


@pytest.fixture(autouse=True, scope="session")
def _protect_providers_json():
    """Preserve src/config/providers.json across test runs."""
    from pathlib import Path

    p = Path(__file__).resolve().parent.parent / "src" / "config" / "providers.json"
    if not p.exists():
        yield
        return
    original = p.read_text(encoding="utf-8")
    try:
        yield
    finally:
        try:
            if p.read_text(encoding="utf-8") != original:
                p.write_text(original, encoding="utf-8")
        except Exception:
            pass


@pytest.fixture(autouse=True)
def _approvals_of_projects_stay_in_the_test(tmp_path_factory, monkeypatch):
    """FE30-1: the note of what a trusted project may start lies in the home folder of the user."""
    if not os.environ.get("CODINGAGENT_DATA_DIR"):
        store = tmp_path_factory.getbasetemp() / "approved_project_settings.json"
        from src.core.security import project_approval

        real = project_approval._store
        monkeypatch.setattr(project_approval, "_store", lambda: real() if os.environ.get("CODINGAGENT_DATA_DIR") else store)


@pytest.fixture(autouse=True)
def _nothing_is_allowed_for_the_session():
    from src.tools import session_approvals

    session_approvals.forget()
    yield
    session_approvals.forget()


@pytest.fixture(autouse=True)
def _no_app_exe_rule_leaks_into_the_next_test():
    """SEC-4/N4: ``main()`` sets ``NoDefaultCurrentDirectoryInExePath`` with a
    bare ``os.environ`` write and never restores it -- the rule is the app
    process's.  A test that called ``main()`` would otherwise leave it to
    every later test of the same worker, and Windows then stops resolving a
    relative executable against the current folder: the relative-spawn test
    of test_bash_relative_executable_resolution.py failed with WinError 2 in
    the parallel full runs.  Every test starts with the environment the
    session started with, whatever an earlier test left behind."""
    from src.tools.windows_programs import ONLY_FROM_PATH

    had = ONLY_FROM_PATH in os.environ
    value = os.environ.get(ONLY_FROM_PATH)
    yield
    if had:
        os.environ[ONLY_FROM_PATH] = value
    else:
        os.environ.pop(ONLY_FROM_PATH, None)

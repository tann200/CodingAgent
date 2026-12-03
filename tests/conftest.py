import os
import sys
import threading
import queue as _queue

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


def recv_json_ws_factory():
    """Return a recv helper for blocking TestClient WebSocket objects.

    Usage in tests: add `recv_json_ws` as a function argument and call
    `recv_json_ws(ws, timeout=2.0)` to receive a JSON message with a timeout.
    """

    def _recv_json_ws(ws, timeout=2.0):
        q = _queue.Queue()

        def _worker():
            try:
                res = ws.receive_json()
                q.put((True, res))
            except Exception as e:
                q.put((False, e))

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        try:
            ok, val = q.get(timeout=timeout)
            if ok:
                return val
            raise val
        except _queue.Empty:
            raise TimeoutError("WebSocket receive timed out")

    return _recv_json_ws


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
def recv_json_ws():
    return recv_json_ws_factory()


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

    Tests marked ``real_llm``, ``ollama``, or ``lmstudio`` keep live probing enabled.
    Tests that explicitly call ``ProviderManager.probe_providers()`` directly also
    continue to run normally.
    """
    if any(
        request.node.get_closest_marker(m) is not None
        for m in ("real_llm", "ollama", "lmstudio")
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

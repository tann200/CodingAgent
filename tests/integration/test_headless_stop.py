"""HL-1 named acceptance test: a stopped headless run cleans up.

Card: ``docs/TASKLIST.md`` — "HL-1 — Stop cleanly" (plan:
``docs/analysis/2026-12-26-headless-plan.md``).

A scripted model server changes a file and then stops answering. The stop
signal must end the process within 10 s, leave the file as it was, and the
last output line must say ``aborted`` — also while a shell command runs.
The ticket loop must ask a timed-out run to stop before killing it, and a
hard kill's leftovers must be restored before the next attempt.

Stop delivery: the scenario children run the real CLI (``runpy`` on
``src.main``) with an in-process watcher thread that fires
``signal.raise_signal(SIGINT)`` once its evidence appears.  CPython
delivers the Python-level handler on the main thread — the asyncio loop
``run_headless`` drives — and this needs no console.  Harness contexts
without a usable console cannot deliver real CTRL_BREAK/SIGINT events to
a child process (verified: targeted ``GenerateConsoleCtrlEvent`` is
silently dropped), so the watcher keeps the scenario deterministic
everywhere; real console delivery is covered by the probe-gated Part B
test.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.cli import ticket_loop
from src.cli.ticket_loop import _default_spawn, run_ticket_loop
from src.tools.todo_tools import manage_todo

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def ticketing_plugin_enabled(monkeypatch):
    """AU-3 seam: ``manage_todo``'s create accepts ticket dicts only when
    the ticketing plugin is named in ``plugin_tools``.  The ticket-loop
    tests here create ticket dicts in-process, so enable it file-wide;
    plain-string behavior is identical in both modes.  The real ``get`` is
    wrapped so other config keys keep their real values.
    """
    from src.core import config_loader

    real_get = config_loader.get

    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return ["src.plugins.ticketing"]
        return real_get(key, default, *args, **kwargs)

    monkeypatch.setattr(config_loader, "get", fake_get)

STOP_TIMEOUT_S = 10.0  # card: "Within 10 s the process has ended"
_START_WAIT_S = 120.0  # generous: child startup + first model call + tool run


def _is_nt() -> bool:
    return os.name == "nt"


def _tool_call_body(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "chatcmpl-hl1",
        "object": "chat.completion",
        "model": "scripted",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_hl1",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _plain_body(text: str) -> Dict[str, Any]:
    return {
        "id": "chatcmpl-hl1",
        "object": "chat.completion",
        "model": "scripted",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": text},
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class _ScriptedModel:
    """Loopback OpenAI-compatible server: one scripted tool call, then stall.

    Robust to extra engine calls: the first request without a tool result
    gets the scripted tool call, later ones a plain-text answer; any request
    carrying a tool result stalls until released ("the model stops
    answering").
    """

    def __init__(self, tool_name: str, tool_args: Dict[str, Any]) -> None:
        self._tool_name = tool_name
        self._tool_args = tool_args
        self._plain_calls = 0
        self.release = threading.Event()
        self.stalled = threading.Event()
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                if self.path != "/v1/chat/completions":
                    self.send_error(404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    payload = json.loads(raw or b"{}")
                except json.JSONDecodeError:
                    payload = {}
                messages = payload.get("messages") or []
                has_tool_result = any(
                    isinstance(m, dict) and m.get("role") == "tool" for m in messages
                )
                if has_tool_result:
                    outer.stalled.set()
                    # The model stops answering: hold the connection open.
                    outer.release.wait(600)
                    self.send_error(504)
                    return
                outer._plain_calls += 1
                if outer._plain_calls == 1:
                    body = _tool_call_body(outer._tool_name, outer._tool_args)
                else:
                    body = _plain_body("still working")
                _send_json(self, body)

            def do_GET(self) -> None:
                if self.path.rstrip("/") == "/hl1/status":
                    # The child's stop watcher polls this to learn when the
                    # model actually stopped answering.
                    _send_json(self, {"stalled": outer.stalled.is_set()})
                elif self.path.rstrip("/").endswith("/models"):
                    _send_json(
                        self,
                        {"object": "list", "data": [{"id": "scripted", "object": "model"}]},
                    )
                else:
                    self.send_error(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    @property
    def server_root(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=5)


def _send_json(handler: BaseHTTPRequestHandler, body: Dict[str, Any]) -> None:
    raw = json.dumps(body).encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def _child_env(data_dir: Path) -> Dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "CODINGAGENT_DATA_DIR": str(data_dir),
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            "LLM_MANAGER_ENABLE_MODEL_FALLBACK": "0",
            "LLM_PROVIDER_FALLBACK_ENABLED": "0",
            "CODINGAGENT_DISABLE_BACKGROUND_PROBES": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )
    return env


def _write_provider_prefs(data_dir: Path, base_url: str) -> None:
    """Isolated user prefs: point a bundled openai_compat provider at the server.

    The ProviderManager loads the bundled catalog only, so the scripted
    endpoint rides the per-provider ``base_url`` prefs override — the same
    mechanism the TUI settings screen uses.  ``litellm``'s bundled default
    is a dead port (127.0.0.1:4000), so a failed override fails closed
    instead of touching a real server.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    prefs = {
        "providers": {"litellm": {"base_url": base_url}},
        "selected_model_provider": "litellm",
        "selected_model_name": "scripted",
    }
    (data_dir / "prefs.json").write_text(json.dumps(prefs), encoding="utf-8")


def _write_child_script(
    path: Path,
    *,
    task: str,
    workdir: Path,
    trigger: str,
    server_root: Optional[str] = None,
    flag: Optional[Path] = None,
) -> None:
    """Write the child-side runner: the real CLI plus an in-process stop watcher.

    ``runpy`` executes ``src.main`` exactly as ``python -m src.main`` would
    (same flags, same envelope, same exit code) on the main thread, while a
    watcher thread fires ``signal.raise_signal(SIGINT)`` once its evidence
    appears — no console signal delivery needed.
    """
    if trigger == "model_stall":
        watcher = (
            "def _wait_for_stop():\n"
            "    url = " + json.dumps((server_root or "") + "/hl1/status") + "\n"
            "    deadline = time.monotonic() + 100\n"
            "    while time.monotonic() < deadline:\n"
            "        try:\n"
            "            with urllib.request.urlopen(url, timeout=2) as resp:\n"
            "                if json.loads(resp.read()).get('stalled'):\n"
            "                    break\n"
            "        except Exception:\n"
            "            pass\n"
            "        time.sleep(0.2)\n"
            "    _stop_main_thread()\n"
        )
    else:
        watcher = (
            "def _wait_for_stop():\n"
            "    flag = " + json.dumps(str(flag)) + "\n"
            "    deadline = time.monotonic() + 100\n"
            "    while time.monotonic() < deadline and not os.path.exists(flag):\n"
            "        time.sleep(0.2)\n"
            "    time.sleep(1.0)  # let the command settle into its long sleep\n"
            "    _stop_main_thread()\n"
        )
    script = (
        "import json, os, runpy, signal, sys, threading, time, urllib.request\n"
        f"sys.path.insert(0, {json.dumps(str(REPO_ROOT))})\n"
        # On POSIX a signal raised by this helper thread does not wake the
        # main thread; a real Ctrl+C or kill does.  Windows has no pthread_kill.
        "def _stop_main_thread():\n"
        "    if hasattr(signal, 'pthread_kill'):\n"
        "        signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)\n"
        "    else:\n"
        "        signal.raise_signal(signal.SIGINT)\n"
        + watcher
        + "\nsys.argv = [\n"
        '    "src.main",\n'
        '    "--task", ' + json.dumps(task) + ",\n"
        '    "--workdir", ' + json.dumps(str(workdir)) + ",\n"
        '    "--provider", "litellm",\n'
        '    "--model", "scripted",\n'
        '    "--autonomous",\n'
        '    "--autonomous-permissive",\n'
        '    "--output-format", "json",\n'
        "]\n"
        "threading.Thread(target=_wait_for_stop, daemon=True).start()\n"
        'runpy.run_module("src.main", run_name="__main__")\n'
    )
    path.write_text(script, encoding="utf-8")


def _spawn_run(script: Path, env: Dict[str, str], stderr_log: Path) -> subprocess.Popen:
    # The child's stderr goes to a file: on failure the test can show what
    # the run actually said instead of guessing behind a DEVNULL.
    stderr_log.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [sys.executable, str(script)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=stderr_log.open("wb"),
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _stderr_tail(stderr_log: Path, lines: int = 40) -> str:
    try:
        text = stderr_log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "<no child stderr log>"
    return "\n".join(text.splitlines()[-lines:])


def _final_envelope(proc: subprocess.Popen) -> Optional[Dict[str, Any]]:
    text = proc.stdout.read() if proc.stdout else ""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return None
    try:
        parsed = json.loads(lines[-1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _reap(proc: Optional[subprocess.Popen]) -> None:
    if proc is not None and proc.poll() is None:
        proc.kill()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass


# ---------------------------------------------------------------------------
# Part A: a stopped headless run cleans up
# ---------------------------------------------------------------------------


@pytest.mark.timeout(180)
def test_stop_during_model_call_restores_file_and_reports_aborted(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    data_dir = tmp_path / "ca-data"
    model = _ScriptedModel("write_file", {"path": "scratch.txt", "content": "x"})
    model.start()
    proc: Optional[subprocess.Popen] = None
    stderr_log = tmp_path / "child-stderr.log"
    try:
        _write_provider_prefs(data_dir, model.base_url)
        script = tmp_path / "child_run.py"
        _write_child_script(
            script,
            task="Create scratch.txt containing the letter x.",
            workdir=ws,
            trigger="model_stall",
            server_root=model.server_root,
        )
        proc = _spawn_run(script, _child_env(data_dir), stderr_log)
        # The run went back to the model with the tool result; it now waits
        # on a server that never answers, with the unverified edit on disk.
        # The child's watcher fires the stop signal on the same evidence.
        assert model.stalled.wait(_START_WAIT_S), (
            "the run never reached its second model call; child stderr:\n"
            + _stderr_tail(stderr_log)
        )
        assert (ws / "scratch.txt").exists(), "the scripted edit never landed"

        try:
            rc = proc.wait(timeout=STOP_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            pytest.fail(
                f"the run did not end within {STOP_TIMEOUT_S:.0f} s of the stop "
                "signal; child stderr:\n" + _stderr_tail(stderr_log)
            )
        assert rc == 130, "a stopped run exits with 130"
        envelope = _final_envelope(proc)
        assert envelope is not None, "the run printed no final envelope"
        assert envelope.get("status") == "aborted"
        assert not (ws / "scratch.txt").exists(), "the unverified change must be gone"
    finally:
        _reap(proc)
        model.stop()


@pytest.mark.timeout(180)
def test_stop_during_shell_command_ends_run_and_command(tmp_path):
    # The kill path needs a contained shell backend (Win32 job object,
    # bwrap, or an enforcing sandbox-exec): every such backend registers the
    # child process for cancellation.  Autonomous runs never fall back to
    # unconfined execution, so without a backend there is nothing to kill.
    try:
        from src.tools.sandbox import sandbox_available

        contained = bool(sandbox_available())
    except Exception:
        contained = False
    if not contained:
        pytest.skip("no contained shell backend on this host")

    ws = tmp_path / "ws"
    ws.mkdir()
    data_dir = tmp_path / "ca-data"
    # The scripted command marks its own start, then sleeps far past the stop
    # window. Plain quoted argv, no shell metacharacters (Windows refuses
    # operators by default).
    (ws / "hl1_slow.py").write_text(
        "import sys, time\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text('started', encoding='utf-8')\n"
        "time.sleep(300)\n",
        encoding="utf-8",
    )
    # Bare ``python``: the bash safety allowlist takes command names, not
    # full interpreter paths; the sandbox prepends the venv bin dir to PATH.
    command = 'python "hl1_slow.py" "cmd-started.flag"'
    model = _ScriptedModel("bash", {"command": command})
    model.start()
    proc: Optional[subprocess.Popen] = None
    stderr_log = tmp_path / "child-stderr.log"
    try:
        _write_provider_prefs(data_dir, model.base_url)
        script = tmp_path / "child_run.py"
        _write_child_script(
            script,
            task="Run the slow helper script.",
            workdir=ws,
            trigger="shell_command",
            flag=ws / "cmd-started.flag",
        )
        proc = _spawn_run(script, _child_env(data_dir), stderr_log)
        deadline = time.monotonic() + _START_WAIT_S
        while not (ws / "cmd-started.flag").exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert (ws / "cmd-started.flag").exists(), (
            "the scripted shell command never started; child stderr:\n"
            + _stderr_tail(stderr_log)
        )
        # The child's watcher fires the stop signal ~1 s after the flag;
        # the run — and the command inside it — must end within the card's
        # window from here.
        try:
            rc = proc.wait(timeout=STOP_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            pytest.fail(
                f"the run did not end within {STOP_TIMEOUT_S:.0f} s of the stop "
                "signal — an in-flight shell command outlived the stop; child "
                "stderr:\n" + _stderr_tail(stderr_log)
            )
        assert rc == 130, "a stopped run exits with 130"
        envelope = _final_envelope(proc)
        assert envelope is not None, "the run printed no final envelope"
        assert envelope.get("status") == "aborted"
    finally:
        _reap(proc)
        model.stop()


# ---------------------------------------------------------------------------
# Part A (handler mechanics): two-stage stop, handler restoration
# ---------------------------------------------------------------------------


@pytest.mark.timeout(60)
def test_second_stop_signal_hard_exits_130(tmp_path):
    script = tmp_path / "double_stop.py"
    script.write_text(
        "import os, signal, sys, threading, time\n"
        f"sys.path.insert(0, {json.dumps(str(REPO_ROOT))})\n"
        "from src.cli.headless_runner import _install_headless_stop_handlers\n"
        "event = threading.Event()\n"
        "installed = _install_headless_stop_handlers(event, object())\n"
        "assert installed, 'handlers must install on the main thread'\n"
        "signal.raise_signal(signal.SIGTERM)\n"
        "deadline = time.monotonic() + 10\n"
        "while not event.is_set() and time.monotonic() < deadline:\n"
        "    time.sleep(0.05)\n"
        "assert event.is_set(), 'the first stop signal must set the cancel event'\n"
        "signal.raise_signal(signal.SIGTERM)\n"  # second: hard exit 130
        "time.sleep(3)\n"
        "print('SECOND-SIGNAL-DID-NOT-HARD-EXIT', flush=True)\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=50,
    )
    assert proc.returncode == 130, (
        f"the second stop signal must hard-exit 130; got {proc.returncode}; "
        f"stdout={proc.stdout!r}"
    )


def test_stop_handlers_restore_previous_handlers():
    from src.cli.headless_runner import (
        _install_headless_stop_handlers,
        _restore_headless_stop_handlers,
    )

    previous = signal.getsignal(signal.SIGTERM)
    event = threading.Event()
    installed = _install_headless_stop_handlers(event, object())
    assert installed is not None, "handlers install on the main thread"
    assert signal.getsignal(signal.SIGTERM) is not previous
    _restore_headless_stop_handlers(installed)
    assert signal.getsignal(signal.SIGTERM) is previous


# ---------------------------------------------------------------------------
# Part B: the ticket loop asks a timed-out run to stop before killing it
# ---------------------------------------------------------------------------


def _console_stop_deliverable() -> bool:
    """Probe whether a targeted stop signal reaches a fresh child here.

    POSIX SIGINT delivery does not depend on a console.  On Windows a
    targeted ``CTRL_BREAK_EVENT`` is only delivered when the context has a
    usable console; a piped harness context silently drops it.
    """
    if not _is_nt():
        return True
    child = (
        "import signal, sys, time\n"
        "signal.signal(signal.SIGBREAK, lambda s, f: sys.exit(0))\n"
        "time.sleep(30)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", child],
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(1.0)  # let the child install its handler
        os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
        try:
            proc.wait(timeout=5)
            return proc.returncode == 0
        except subprocess.TimeoutExpired:
            return False
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass


@pytest.mark.timeout(60)
def test_ticket_loop_stop_request_precedes_the_hard_kill(tmp_path, monkeypatch):
    """The driver asks the run to stop first and hard-kills only after the
    grace window — independent of whether this context can deliver the
    console signal (a piped harness cannot, and must still get the ask)."""
    child = "import time\ntime.sleep(300)\n"  # ignores everything; outlives the grace window
    sent: List[Any] = []
    real_kill = os.kill
    stop_sig = signal.CTRL_BREAK_EVENT if _is_nt() else signal.SIGINT

    def _recording_kill(pid: int, sig: int) -> None:
        sent.append((pid, sig))
        if sig == stop_sig:
            return  # swallow the stop request: the child must survive to the kill
        real_kill(pid, sig)

    monkeypatch.setattr(ticket_loop.os, "kill", _recording_kill)
    with pytest.raises(subprocess.TimeoutExpired):
        _default_spawn(
            [sys.executable, "-c", child],
            str(tmp_path),
            timeout=1,
            graceful_timeout=1,
        )
    stop_calls = [entry for entry in sent if entry[1] == stop_sig]
    assert len(stop_calls) == 1, "the driver must ask the run to stop exactly once"
    if not _is_nt():
        # POSIX: the hard kill (proc.kill) also flows through os.kill, so the
        # ordering is directly observable — the ask must come first.
        kill_idx = next(i for i, e in enumerate(sent) if e[1] == signal.SIGKILL)
        stop_idx = next(i for i, e in enumerate(sent) if e[1] == stop_sig)
        assert stop_idx < kill_idx, "the driver killed the run before asking it to stop"


@pytest.mark.timeout(90)
def test_ticket_loop_asks_a_timed_out_run_to_stop_before_killing_it(tmp_path):
    if not _console_stop_deliverable():
        pytest.skip(
            "this context cannot deliver a targeted console stop signal; "
            "the ask-then-kill contract is covered by the test above"
        )
    if _is_nt():
        child = (
            "import signal, sys, time\n"
            "signal.signal(signal.SIGBREAK, lambda s, f: (open('stopped', 'w').close(), sys.exit(0)))\n"
            "time.sleep(300)\n"
        )
    else:
        child = (
            "import signal, sys, time\n"
            "signal.signal(signal.SIGINT, lambda s, f: (open('stopped', 'w').close(), sys.exit(0)))\n"
            "time.sleep(300)\n"
        )
    t0 = time.monotonic()
    # The attempt counts as timed out either way; the marker proves that the
    # child stopped by itself and was not killed.
    with pytest.raises(subprocess.TimeoutExpired):
        _default_spawn([sys.executable, "-c", child], str(tmp_path), timeout=1)
    elapsed = time.monotonic() - t0
    assert (tmp_path / "stopped").exists()
    assert elapsed < 25, "the graceful window degenerated into a hard kill"


# ---------------------------------------------------------------------------
# Part C: a hard kill's leftovers are restored before the next attempt
# ---------------------------------------------------------------------------

_STEP_ID = "step_20261226_000000_000000"


def _make_killed_run_leftovers(ws: Path, *, corrupt: bool = False) -> None:
    """Simulate a run killed after an edit: step journal + edited file."""
    from src.core.orchestration.rollback_manager import create_rollback_manager

    count = ws / "count.txt"
    count.write_text("original\n", encoding="utf-8")
    rb = create_rollback_manager(str(ws))
    if corrupt:
        rb.snapshot_dir.mkdir(parents=True, exist_ok=True)
        (rb.snapshot_dir / f"{_STEP_ID}.json").write_text("{not json", encoding="utf-8")
        return
    rb.snapshot_files(["count.txt"], snapshot_id=_STEP_ID)
    count.write_text("edited by the killed run\n", encoding="utf-8")
    rb.record_post_mutation_state(_STEP_ID)


def test_hard_kill_recovery_restores_the_leftover_step(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    _make_killed_run_leftovers(ws)
    error = ticket_loop._restore_after_hard_kill(str(ws))
    assert error is None
    assert (ws / "count.txt").read_text(encoding="utf-8") == "original\n"


def test_hard_kill_recovery_fails_closed_on_a_corrupt_journal(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    _make_killed_run_leftovers(ws, corrupt=True)
    error = ticket_loop._restore_after_hard_kill(str(ws))
    assert error is not None
    assert _STEP_ID in error


def _driver_args(tmp_path: Path, **overrides: Any) -> SimpleNamespace:
    base = dict(
        workdir=str(tmp_path),
        goal_file=None,
        approve=None,
        approve_bash=None,
        retries=2,
        max_blocks=1,
        max_tickets=0,
        timeout=5,
        provider=None,
        model=None,
        dry_run=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_ticket_loop_restores_killed_run_files_before_retrying(tmp_path):
    manage_todo("create", str(tmp_path), steps=[{"description": "slow ticket"}])
    _make_killed_run_leftovers(tmp_path)
    calls: List[List[str]] = []

    def spawn_stub(cmd, cwd, timeout):
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)
        return 0

    rc = run_ticket_loop(_driver_args(tmp_path, retries=2), spawn_fn=spawn_stub)
    # The hard-killed attempt's leftovers were restored before the retry,
    # and the loop went on to spend the second attempt.
    assert (tmp_path / "count.txt").read_text(encoding="utf-8") == "original\n"
    assert len(calls) == 2
    assert rc == 1  # the ticket never completed: attempts exhausted -> blocked


def test_ticket_loop_stops_when_killed_run_files_cannot_be_restored(tmp_path):
    manage_todo("create", str(tmp_path), steps=[{"description": "slow ticket"}])
    _make_killed_run_leftovers(tmp_path, corrupt=True)
    calls: List[List[str]] = []

    def spawn_stub(cmd, cwd, timeout):
        calls.append(cmd)
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    rc = run_ticket_loop(_driver_args(tmp_path, retries=3), spawn_fn=spawn_stub)
    assert rc == 1
    assert len(calls) == 1, (
        "the loop must stop instead of retrying over unrestored leftovers"
    )

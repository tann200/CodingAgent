"""Shutdown at real runner boundaries; no live provider or wall-clock sleeps."""
import asyncio
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _isolate_tui_env, _wait_until
from tui.tui_src.ui.app import AgentApp


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["model", "tool", "verify", "rollback_failure"])
async def test_quit_during_turn(tmp_path, monkeypatch, stage):
    _isolate_tui_env(monkeypatch, tmp_path)
    path = tmp_path / "example.py"
    path.write_text("VALUE = 1\n")
    app = AgentApp(working_dir=tmp_path, trusted=True)
    bridge = app._bridge
    orch = bridge._orchestrator
    entered, release = threading.Event(), threading.Event()
    calls = []
    late = Mock()
    orch.event_bus.subscribe("test.late", late)

    def pause():
        entered.set()
        assert release.wait(10)
        orch.event_bus.publish("test.late", {})

    def model(n):
        calls.append(n)
        if stage == "model":
            pause()

    def verify(*args, **kwargs):
        pause()
        return {"tests": {"status": "ok"}}

    _bind_scripted_llm(monkeypatch, app, [
        "```yaml\nname: read_file\narguments:\n  path: example.py\n```",
        "```yaml\nname: edit_file_atomic\narguments:\n  path: example.py\n"
        "  old_string: VALUE = 1\n  new_string: VALUE = 2\n```",
        "Updated the value.",
    ], on_call=model)
    monkeypatch.setattr("src.core.orchestration.graph.nodes.verification_node.run_custom_verify_yaml", verify)
    if stage == "tool":
        from src.core.orchestration import tool_execution_pipeline as pipeline
        dispatch = pipeline._dispatch_tool_call

        def delayed(orch, name, *args):
            if name == "edit_file_atomic":
                pause()
            return dispatch(orch, name, *args)

        monkeypatch.setattr(pipeline, "_dispatch_tool_call", delayed)
    if stage == "rollback_failure":
        # FA26-21: the chokepoint passes a ``reason`` keyword; accept it.
        monkeypatch.setattr(orch.rollback_manager, "rollback", lambda _sid, **_kw: {"ok": False, "failed_files": ["example.py"]})
    rollback = Mock(wraps=orch.rollback_step_transaction)
    monkeypatch.setattr(orch, "rollback_step_transaction", rollback)
    async with app.run_test(size=(120, 40)) as pilot:
        try:
            assert bridge.send_prompt("Change VALUE to 2 in example.py")
            assert await _wait_until(pilot, entered.is_set, timeout=8)
            before = list(calls)
            pool = bridge._thread_pool
            history = list(bridge.history)
            app.action_quit_app()
            assert not bridge.send_prompt("late injection")
            assert bridge._cancel_event.is_set()
            assert not bridge._pending_injections
        finally:
            release.set()
        await asyncio.wait_for(asyncio.shield(app._shutdown_completion), timeout=5)
        assert not bridge._agent_running
        assert not bridge.send_prompt("late submission")
        assert bridge._thread_pool is pool
        assert bridge.history == history
        assert before == calls
        late.assert_not_called()
        if stage in ("verify", "rollback_failure"):
            rollback.assert_called_once()
        if stage == "rollback_failure":
            assert orch._step_snapshot_id
            assert path.read_text() == "VALUE = 2\n"
        else:
            assert path.read_text() == "VALUE = 1\n"
            assert not orch._step_snapshot_id


@pytest.mark.skipif(os.name != "posix", reason="POSIX sandbox process-group contract")
def test_shutdown_reaps_registered_process(tmp_path, monkeypatch):
    from src.core.orchestration import tool_execution_pipeline as pipeline
    from src.core.orchestration.orchestrator import Orchestrator
    from src.tools.sandbox import _run_subprocess_proc_group

    registered = threading.Event()
    original = pipeline.register_current_tool_process
    children = []

    def capture(proc):
        original(proc)
        children.append(proc)
        registered.set()

    def run(*args):
        return _run_subprocess_proc_group(
            [sys.executable, "-c", "import signal; signal.pause()"],
            cwd=tmp_path, timeout=6,
        )

    monkeypatch.setattr(pipeline, "register_current_tool_process", capture)
    monkeypatch.setattr(pipeline, "execute_tool_impl", run)
    orch = Orchestrator(working_dir=tmp_path)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(orch.execute_tool, {})
        try:
            assert registered.wait(3)
        finally:
            orch.close()
        assert future.result(timeout=3).returncode < 0
        assert children[0].poll() is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("quit_first", [False, True])
@pytest.mark.parametrize("failure", [False, True])
async def test_single_responsive_shutdown(tmp_path, monkeypatch, quit_first, failure):
    _isolate_tui_env(monkeypatch, tmp_path)
    app = AgentApp(working_dir=tmp_path, trusted=True)
    bridge = app._bridge
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = threading.Event()
    heartbeat = asyncio.Event()
    snapshot = Mock()
    save = Mock()
    late = Mock()
    original = bridge.cleanup
    calls = []

    def blocked(timeout):
        calls.append(timeout)
        loop.call_soon_threadsafe(entered.set)
        release.wait(5)
        original(timeout=timeout)
        if failure:
            raise RuntimeError("controlled failure")

    monkeypatch.setattr(bridge, "cleanup", blocked)
    monkeypatch.setattr(bridge, "save_history", save)
    monkeypatch.setattr(app, "_save_session_snapshot", snapshot)

    async def pulse():
        await asyncio.wait_for(entered.wait(), 2)
        try:
            assert not app._shutdown_completion.done()
            assert not release.is_set()
            assert not snapshot.called
            heartbeat.set()
        finally:
            release.set()

    async with app.run_test() as pilot:
        await pilot.pause()
        task = asyncio.create_task(pulse())
        if quit_first:
            bridge._schedule_callback(late)
            app.action_quit_app()
            app.action_quit_app()
        else:
            await app.on_unmount()
        await task
    assert heartbeat.is_set()
    assert len(calls) == 1
    assert 0 < calls[0] <= app._shutdown_timeout
    snapshot.assert_called_once()
    save.assert_called_once()
    late.assert_not_called()


@pytest.mark.asyncio
async def test_expired_ui_deadline_does_not_restart_cleanup(tmp_path, monkeypatch):
    _isolate_tui_env(monkeypatch, tmp_path)
    app = AgentApp(working_dir=tmp_path, trusted=True)
    release, finished = threading.Event(), threading.Event()
    monkeypatch.setattr(app, "_shutdown_timeout", 0.1)

    def blocked():
        release.wait(5)
        finished.set()

    save = Mock(side_effect=blocked)
    monkeypatch.setattr(app._bridge, "save_history", save)
    try:
        async with app.run_test():
            await asyncio.wait_for(app.on_unmount(), timeout=1)
            assert not finished.is_set()
            await app.on_unmount()
    finally:
        release.set()
    assert await asyncio.to_thread(finished.wait, 2)
    save.assert_called_once()

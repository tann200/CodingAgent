"""DP-4a: startup failures must survive until mount without relying on a bus."""

import builtins
from importlib import import_module
from unittest.mock import Mock

import pytest

from tests.e2e.test_tui_system_e2e import _isolate_tui_env
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.mock_eventbus import MockEventBus


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["import", "dependency", "typed", "loop", "event", "orchestrator", "bootstrap"])
async def test_production_unavailable(monkeypatch, tmp_path, fault):
    _isolate_tui_env(monkeypatch, tmp_path)
    secret = "synthetic-secret-734"
    detail = f"[bold]{secret}[/]\x1b[2J" * 100
    log = Mock()
    # Other isolation tests reload bridge modules. Patch the live constructor's module.
    core_bridge = import_module("tui.tui_src.ui.core_bridge")
    monkeypatch.setattr(core_bridge, "logger", log)
    typed = Mock()
    pool = Mock()
    if fault in ("import", "dependency"):
        original = builtins.__import__

        def blocked(name, *args, **kwargs):
            if name == "src.core.orchestration.orchestrator":
                raise ModuleNotFoundError(detail, name=name if fault == "import" else "nested_dependency")
            return original(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", blocked)
    elif fault == "loop":
        from src.core.messaging.bus import MessageBus

        initialize = MessageBus._initialize_loop

        def broken_loop(bus):
            initialize(bus)
            pool.loop = bus._loop
            raise RuntimeError(detail)

        monkeypatch.setattr(MessageBus, "_initialize_loop", broken_loop)
    elif fault == "bootstrap":
        def fail(orch, *_):
            orch._graph_executor = pool
            raise RuntimeError(detail)

        monkeypatch.setattr("src.core.orchestration.orchestrator_bootstrap.bootstrap_orchestrator", fail)
    else:
        target = {
            "typed": "src.core.messaging.bus.MessageBus",
            "event": "src.core.orchestration.event_bus.EventBus",
            "orchestrator": "src.core.orchestration.orchestrator.Orchestrator",
        }[fault]
        if fault == "event":
            monkeypatch.setattr("src.core.messaging.bus.MessageBus", Mock(return_value=typed))
        monkeypatch.setattr(target, Mock(side_effect=RuntimeError(detail)))

    app = AgentApp(working_dir=tmp_path)
    bridge = app._bridge
    assert bridge.startup_error and not bridge.mock_backend
    assert bridge._bus is bridge._typed_bus is bridge._orchestrator is None
    submit = Mock()
    monkeypatch.setattr(bridge._thread_pool, "submit", submit)
    save = Mock()
    monkeypatch.setattr(bridge, "save_history", save)
    async with app.run_test() as pilot:
        await pilot.pause()
        banner = app.query_one("#startup_error")
        assert banner.is_on_screen and banner.visible
        assert "Backend unavailable" in str(banner.render())
        assert len(bridge.startup_error) < 120 and secret not in str(banner.render())
        assert app.query_one("#user_input").disabled
        await pilot.press("h", "i", "enter")
        area = app.query_one("#user_input")
        app.post_message(area.Submitted(text="late", text_area=area))
        await pilot.pause()
        assert not bridge.send_prompt("blocked")
        assert not bridge.is_running() and not bridge.history
        assert not app._queued_messages and not bridge._pending_injections
        submit.assert_not_called()
    save.assert_not_called()
    assert log.warning.called and secret not in str(log.mock_calls)
    if fault == "event":
        typed.shutdown.assert_called_once()
    if fault == "bootstrap":
        pool.shutdown.assert_called_once()
    if fault == "loop":
        assert pool.loop.is_closed()


@pytest.mark.asyncio
@pytest.mark.parametrize("mock_backend", [True, False])
async def test_explicit_mode(monkeypatch, tmp_path, mock_backend):
    _isolate_tui_env(monkeypatch, tmp_path)
    if mock_backend:
        core_bridge = import_module("tui.tui_src.ui.core_bridge")
        monkeypatch.setattr(core_bridge, "_make_scoped_buses", lambda: pytest.fail("production bus"))
        monkeypatch.setattr(core_bridge, "_make_orchestrator", lambda *a, **k: pytest.fail("production backend"))
    app = AgentApp(working_dir=tmp_path, mock_backend=mock_backend)
    bridge = app._bridge
    async with app.run_test():
        assert not bridge.startup_error and not app.query_one("#user_input").disabled
        assert isinstance(bridge._bus, MockEventBus) is mock_backend
        assert (bridge._orchestrator is None) is mock_backend
        submit = Mock()
        monkeypatch.setattr(bridge._thread_pool, "submit", submit)
        assert bridge.send_prompt("hello")
        submit.assert_called_once()

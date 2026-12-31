"""What the message box needs from the backend: commands after ``!`` (TUI-35)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ._bridge_protocol import AgentBridgeProtocol
from ._bridge_ui_services import _load_backend_module
from .logging import get_logger

logger = get_logger("bridge_box")

_TYPED, _TYPED_PATH = "src.tools.typed_command", "src/tools/typed_command.py"
_BUS, _BUS_PATH = "src.core.orchestration.event_bus", "src/core/orchestration/event_bus.py"
_MOST_OUTPUTS = 5


class BridgeBoxMixin(AgentBridgeProtocol):
    _command_outputs: tuple[str, ...] = ()
    _sent_during_run: tuple[str, ...] = ()

    def _ready_for_a_run(self) -> tuple[ThreadPoolExecutor, int]:
        """Under the agent lock: nothing runs, and from now on something does."""
        self._cancel_event = threading.Event()  # a worker may still hold the fence of the run before
        self._agent_running = True
        self._run_seq = int(getattr(self, "_run_seq", 0) or 0) + 1
        self._pending_injections.clear()
        self._sent_during_run = ()
        pool = getattr(self, "_thread_pool", None)
        if pool is None:
            pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bridge")
            self._thread_pool = pool
        return pool, self._run_seq

    def run_command(self, command: str) -> bool:
        """Start a command that the user typed; ``False`` while something else runs."""
        if getattr(self, "_init_failed", False) or not self._orchestrator:
            return False
        with self._agent_lock:
            if getattr(self, "_closed", False) or self._agent_running:
                return False
            pool, _seq = self._ready_for_a_run()
            try:
                pool.submit(self._run_command, command)
            except RuntimeError:
                self._agent_running = False
                return False
        return True

    def _run_command(self, command: str) -> None:
        from .bus import AgentRunningEvent, WorkerError

        bus = _load_backend_module(_BUS, _BUS_PATH)
        token = bus.set_active_event_bus(self._bus)
        try:
            self._post(AgentRunningEvent(running=True, command=True))
            self._ensure_deferred_init()
            self._orchestrator.cancel_event = self._cancel_event
            for_the_model, refused = _load_backend_module(_TYPED, _TYPED_PATH).run_typed_command(self._orchestrator, command)
            if refused:
                self._post(WorkerError(message=refused))
            elif not self._cancel_event.is_set():
                self._command_outputs = (*self._command_outputs, for_the_model)[-_MOST_OUTPUTS:]
        except Exception as exc:
            logger.error("command: %s", type(exc).__name__)
            self._post(WorkerError(message=f"The command could not be run ({type(exc).__name__})."))
        finally:
            bus.reset_active_event_bus(token)
            self._run_ended()

    def take_command_outputs(self) -> str:
        """What the commands since the last prompt said; it goes to the model once."""
        outputs, self._command_outputs = self._command_outputs, ()
        return "\n\n".join(outputs)

"""Cooperative resource shutdown with one monotonic wait budget."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable


def lifecycle_lock(owner: Any) -> Any:
    """Serialize short state transitions, even for partially initialized owners."""
    return vars(owner).setdefault("_lifecycle_lock", threading.RLock())


class ShutdownBudget:
    def __init__(self, timeout: float):
        self.deadline = time.monotonic() + max(0.0, timeout)
        self.incomplete: list[str] = []

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def failed(self, name: str) -> None:
        self.incomplete.append(name)
        logging.getLogger(__name__).warning("Incomplete shutdown: %s", name)

    def join(self, name: str, thread: threading.Thread | None) -> None:
        if thread is None:
            return
        try:
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=self.remaining())
            if thread.is_alive():
                self.failed(name)
        except Exception:
            self.failed(name)

    def run(self, name: str, stop: Callable[[], Any]) -> None:
        """Bound a blocking stop without claiming a timed-out worker exited."""
        completed = threading.Event()

        def finish() -> None:
            try:
                if stop() is not False:
                    completed.set()
            except Exception:
                logging.getLogger(__name__).warning("Shutdown failed: %s", name)

        worker = threading.Thread(target=finish, daemon=True, name=f"{name}-shutdown")
        try:
            worker.start()
            worker.join(timeout=self.remaining())
        except RuntimeError:
            self.failed(name)
            return
        if not completed.is_set():
            self.failed(name)

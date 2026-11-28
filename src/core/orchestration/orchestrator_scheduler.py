"""Scheduler bootstrap helper for the orchestrator."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import threading
import time
from typing import Any

from src.core.logger import logger as guilogger
from src.core.messaging.event_types import SchedulerDistillRequest

_SUPPRESS_SCHEDULER_TLS = threading.local()


@contextmanager
def suppress_scheduler_init():
    """Suppress global scheduler job mutations during scoped per-request orchestrators."""
    prev = getattr(_SUPPRESS_SCHEDULER_TLS, "active", False)
    _SUPPRESS_SCHEDULER_TLS.active = True
    try:
        yield
    finally:
        _SUPPRESS_SCHEDULER_TLS.active = prev


def _init_scheduler(orch: Any) -> None:
    """Initialize and start the lightweight scheduler for the orchestrator.

    Kept as a small, standalone helper so bootstrap_orchestrator() remains
    a thin wrapper. This function is conservative and fails silently on any
    error to avoid impacting startup.
    """
    if getattr(_SUPPRESS_SCHEDULER_TLS, "active", False) or getattr(
        orch, "_skip_scheduler", False
    ):
        return
    try:
        import os as _os

        from src.core.scheduler import worker as _sched

        _hb = int(_os.getenv("CODINGAGENT_SCHEDULER_HEARTBEAT") or _os.getenv("CODING_AGENT_SCHEDULER_HEARTBEAT", "60") or 60)
        _dist_int = int(_os.getenv("CODINGAGENT_DISTILL_INTERVAL") or _os.getenv("CODING_AGENT_DISTILL_INTERVAL", "600") or 600)

        bus = orch.event_bus

        def _publish_distill_request() -> None:
            try:
                bus.publish_typed(SchedulerDistillRequest(source="scheduler", time=time.time()))
            except Exception:
                try:
                    guilogger.warning("Scheduler: failed to publish distill_request")
                except Exception:
                    pass

        try:
            from src.core.config_loader import get as _cfg_get
            _sched_cfg = _cfg_get("scheduler_jobs", {}) or {}
        except Exception:
            _sched_cfg = {}

        _pd_cfg = (
            _sched_cfg.get("periodic_distill_request", {})
            if isinstance(_sched_cfg, dict)
            else {}
        )
        _pd_enabled = _pd_cfg.get("enabled", True)
        _pd_interval = int(_pd_cfg.get("interval", _dist_int))

        from src.core.io_utils import is_private_mode
        from src.tools.tools_config import get_context_dir_name

        wd = getattr(orch, "working_dir", None)
        path = None
        if wd and not (is_private_mode() or getattr(orch, "private", False)):
            root = Path(wd).resolve()
            candidate = root / get_context_dir_name() / "scheduler_state.json"
            if candidate.resolve().is_relative_to(root):
                path = candidate
        _sched.set_state_path(path)
        _sched.register_job_factory(
            "periodic_distill_request", _publish_distill_request, _pd_interval,
            enabled=_pd_enabled, restore=True,
        )
        _sched.start_scheduler(orch, heartbeat_interval=_hb)
        orch._scheduler = _sched
        try:
            orch.lifecycle_manager.on_shutdown(
                "stop_scheduler", lambda _sid: _sched.stop_scheduler()
            )
        except Exception:
            pass
    except Exception:
        # Never fail orchestrator bootstrap because scheduler init failed.
        pass

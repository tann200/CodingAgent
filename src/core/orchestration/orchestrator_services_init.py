"""Service-layer bootstrap helpers for the orchestrator."""

from __future__ import annotations

import threading as _threading
from typing import Any


def _init_services(orch: Any) -> None:
    """Initialise token monitor, preview service, plan mode, cost tracker, and tool service."""
    try:
        orch._model_check_thread = _threading.Thread(
            target=orch._background_model_check, name="orch-model-check", daemon=True
        )
        orch._model_check_thread.start()
    except Exception:
        try:
            orch._background_model_check()
        except Exception:
            pass

    orch._publish_active_config()

    from src.core.orchestration.token_budget import get_token_budget_monitor

    orch.token_monitor = get_token_budget_monitor()

    from src.core.orchestration.plan_mode import PlanMode

    orch.plan_mode = PlanMode(orchestrator=orch)
    orch._plan_approval_event = None  # type: ignore[attr-defined]
    orch._plan_approved = False  # type: ignore[attr-defined]

    orch.explore_mode = False  # type: ignore[attr-defined]
    orch.current_role = None  # type: ignore[attr-defined]
    orch.role_manager = None  # type: ignore[attr-defined]
    orch._permission_gate = None  # type: ignore[attr-defined]
    orch._permission_granted = False  # type: ignore[attr-defined]

    from src.core.orchestration.preview_coordinator import PreviewCoordinator

    orch.preview_coordinator = PreviewCoordinator()
    try:
        orch.preview_coordinator.attach(orch.event_bus)
    except Exception:
        pass

    from src.core.orchestration.project_settings import get_active_settings as _get_ps
    from src.core.orchestration.session_cost_tracker import SessionCostTracker

    _active_ps = _get_ps()
    _budget_ceiling = _active_ps.budget_ceiling_usd if _active_ps is not None else None
    orch.cost_tracker = SessionCostTracker(
        working_dir=orch.working_dir,
        event_bus=orch.event_bus,
        budget_ceiling_usd=_budget_ceiling,
    )

    orch._mcp_server = None

    try:
        from src.core.mcp.manager import McpServerManager

        orch._mcp_manager = McpServerManager(
            registry=orch.tool_registry,
            event_bus=orch.event_bus,
            working_dir=orch.working_dir,
            trusted=getattr(orch, "trusted", None),
        )
        orch.mcp_manager = orch._mcp_manager
    except Exception:
        orch._mcp_manager = None
        orch.mcp_manager = None

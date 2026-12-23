"""Config reload registration for the orchestrator bootstrap."""

from __future__ import annotations

from typing import Any, Optional

import weakref

from src.core.logger import logger as guilogger
from src.core.messaging.event_types import ConfigReloaded
from src.core.shutdown import lifecycle_lock


def register_config_reload_handlers(orch: Any) -> None:
    """Register a callback with the ConfigReloader to refresh runtime state.

    This function is intentionally safe to call in tests and avoids heavy
    imports until the callback actually runs.

    The callback is stored on ``orch._config_reload_callback`` so it can be
    removed by :func:`unregister_config_reload_handlers` when the orchestrator
    is closed.  Callbacks reject work once the orchestrator is closed
    (``orch._closed`` is true).
    """
    # Avoid registering the same callback multiple times for the same
    # orchestrator instance. Use a weak set to avoid leaking memory when
    # orchestrator instances are garbage collected.
    try:
        if not hasattr(register_config_reload_handlers, "_registered"):
            register_config_reload_handlers._registered = weakref.WeakSet()  # type: ignore[attr-defined]
        if orch in register_config_reload_handlers._registered:  # type: ignore[attr-defined]
            return
        register_config_reload_handlers._registered.add(orch)  # type: ignore[attr-defined]
    except Exception:
        # If weakref operations fail for any reason, proceed (best-effort).
        pass

    try:
        from src.core.config_hot_reload import get_config_reloader

        orch_ref = weakref.ref(orch)
        reloader = get_config_reloader(initial_load=False)

        def _callback(changed_paths: Optional[set]) -> None:
            live_orch = orch_ref()
            if live_orch is None:
                try:
                    reloader.remove_callback(_callback)
                except Exception:
                    pass
                return
            # Reject work once the owning orchestrator has been closed.
            if getattr(live_orch, "_closed", False) is True:
                try:
                    reloader.remove_callback(_callback)
                except Exception:
                    pass
                return
            _on_config_reloaded(live_orch, changed_paths)

        # Store the callback on the orch so it can be unregistered on close.
        orch._config_reload_callback = _callback  # type: ignore[attr-defined]

        try:
            reloader.add_callback(_callback)
        except Exception:
            guilogger.debug("Failed to register config reloader callback")
    except Exception:
        # No config reloader available; skip registration silently
        pass


def unregister_config_reload_handlers(orch: Any) -> None:
    """Remove the config reload callback for an orchestrator instance.

    Safe to call multiple times and safe when the callback was never
    registered.  After unregistration, config reload events no longer trigger
    provider reloads, registry rebuilds, or top-level events for this
    orchestrator.
    """
    callback = getattr(orch, "_config_reload_callback", None)
    if callback is not None:
        try:
            from src.core.config_hot_reload import get_config_reloader

            reloader = get_config_reloader(initial_load=False)
            reloader.remove_callback(callback)
        except Exception:
            pass
        try:
            delattr(orch, "_config_reload_callback")
        except Exception:
            pass

    # Remove from the idempotency tracking set so a future re-registration
    # of a (possibly recycled) orch object is allowed.
    try:
        registered = getattr(register_config_reload_handlers, "_registered", None)
        if registered is not None:
            registered.discard(orch)
    except Exception:
        pass


def _on_config_reloaded(orch: Any, changed_paths: Optional[set]) -> None:
    lock = lifecycle_lock(orch)
    if getattr(orch, "_closed", False) is True:
        return
    guilogger.info("Orchestrator: config reloader callback invoked")
    # 1) Reload AgentBrainManager caches
    try:
        from src.core.orchestration.agent_brain import get_agent_brain_manager

        try:
            get_agent_brain_manager().reload()
        except Exception:
            guilogger.warning(
                "AgentBrainManager.reload failed during config reload"
            )
    except Exception:
        guilogger.debug("AgentBrainManager not available to reload")

    # 2) Clear toolset loader cache so updated YAMLs are re-read
    try:
        from src.config.toolsets import loader as _ts_loader

        try:
            _ts_loader.clear_cache()
        except Exception:
            guilogger.warning(
                "toolsets.loader.clear_cache failed during config reload"
            )
    except Exception:
        guilogger.debug("toolsets.loader not available to clear cache")

    # 3) Rebuild the tool registry, apply all filters/overrides, then swap atomically
    try:
        from src.core.orchestration.registry_builder import example_registry

        try:
            new_reg = example_registry()
            if getattr(orch, "_closed", False) is True:
                return
            if new_reg:
                # Re-apply project tool overrides on the staging registry before swap
                _wd_str = str(getattr(orch, "working_dir", ""))
                if _wd_str:
                    try:
                        from src.core.config_loader import get_project_tool_overrides
                        from src.core.orchestration.deferred_init import is_trusted as _is_ws_trusted

                        _tool_overrides = get_project_tool_overrides(
                            _wd_str, trusted=_is_ws_trusted(orch)
                        )
                        for _tool_name, _enabled in _tool_overrides.items():
                            if not _enabled:
                                try:
                                    new_reg.deregister(_tool_name)
                                except Exception:
                                    pass
                    except Exception:
                        pass

                # Re-register MCP tools into staging registry before swap
                mcp_mgr = getattr(orch, "mcp_manager", None) or getattr(orch, "_mcp_manager", None)
                if mcp_mgr and hasattr(mcp_mgr, "re_register_tools"):
                    try:
                        import asyncio
                        res = mcp_mgr.re_register_tools(new_reg)
                        if asyncio.iscoroutine(res):
                            try:
                                loop = asyncio.get_running_loop()
                                loop.create_task(res)
                            except RuntimeError:
                                asyncio.run(res)
                    except Exception as mcp_exc:
                        guilogger.debug("MCP tools re-registration failed: %s", mcp_exc)

                # Re-apply active CLI permission context before publishing new_reg.
                # SEC-03 (Nov28 audit): fail closed — if the deny filter cannot be
                # applied, never publish the unfiltered staging registry; keep the
                # current registry and skip only the swap (provider reload continues).
                _swap_blocked = False
                try:
                    from src.tools.permission_context import _ACTIVE_CONTEXT as _pctx
                    from src.core.orchestration.tool_registry import ToolRegistry as _CoreTR

                    if _pctx is not None and not _pctx.is_empty():
                        _filtered = _pctx.filter_registry(new_reg)
                        if isinstance(_filtered, _CoreTR):
                            new_reg = _filtered
                        else:
                            _swap_blocked = True
                            guilogger.error(
                                "Permission filter returned %s — refusing to publish "
                                "unfiltered registry on config reload",
                                type(_filtered).__name__,
                            )
                except Exception as _filter_exc:
                    _swap_blocked = True
                    guilogger.error(
                        "Permission filter failed closed on config reload (%s) — "
                        "keeping current registry",
                        _filter_exc,
                    )
                if not _swap_blocked:
                    if hasattr(new_reg, "set_orchestrator"):
                        new_reg.set_orchestrator(orch)

                    # Atomic swap: readers never observe an unfiltered intermediate registry
                    with lock:
                        if getattr(orch, "_closed", False) is True:
                            return
                        orch.tool_registry = new_reg
                    guilogger.info(
                        "Orchestrator: tool registry rebuilt and swapped atomically from config reload"
                    )
        except Exception:
            guilogger.warning(
                "Failed to rebuild tool registry during config reload"
            )
    except Exception:
        guilogger.debug("registry_builder.example_registry not available")

    # 4) Reinitialize providers so provider changes take effect
    if getattr(orch, "_closed", False) is True:
        return
    try:
        from src.core.inference.llm_manager import (
            reload_provider_manager_sync,
            get_provider_manager,
            _ensure_provider_manager_initialized_sync,
        )

        try:
            pm = get_provider_manager()
            if pm and getattr(orch, "_closed", False) is not True:
                if getattr(pm, "_event_bus", None) is None:
                    pm.set_event_bus(orch.event_bus)
                if getattr(orch, "_closed", False) is True:
                    return
                if hasattr(pm, "reload"):
                    reload_provider_manager_sync()
                else:
                    _ensure_provider_manager_initialized_sync()
        except Exception:
            if getattr(orch, "_closed", False) is True:
                return
            _ensure_provider_manager_initialized_sync()
            guilogger.warning(
                "ProviderManager reload failed during config reload"
            )
    except Exception:
        guilogger.debug("llm_manager ProviderManager not available for reload")

    # 5) Publish a top-level event so UIs or other subsystems can react.
    try:
        with lock:
            if getattr(orch, "_closed", False) is not True:
                orch.event_bus.publish_typed(ConfigReloaded(changed_paths=list(changed_paths or [])))
    except Exception:
        guilogger.debug(
            "Failed to publish orchestrator-level config.reloaded event"
        )

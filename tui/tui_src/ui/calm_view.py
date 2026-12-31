"""What is always visible around the conversation: enough to know what goes on, and nothing twice."""

from __future__ import annotations

import os
import re
import sys
from typing import Any, Mapping

from rich.markup import escape
from textual.widgets import Label, Static

from ._bridge_approvals import turbo
from ._bridge_ui_services import BridgeUiServicesMixin

_FINE = {"connected", "reachable", "model ready", "configured"}
_ASKING = {"checking…", "initializing…"}


def short_number(value: int) -> str:
    return f"{value / 1000:.1f}k".replace(".0k", "k") if value >= 1000 else str(value)


def topic_of(text: str) -> str:
    """The first words of a conversation as its name."""
    words = " ".join(re.sub(r"[`*#]", "", text).split())
    return words if len(words) <= 60 else words[:60].rsplit(" ", 1)[0] + "…"


def mode_words(app: Any) -> str:
    return "PLAN" if app.active_role == "strategic" else "TURBO" if turbo() else "BUILD"


def model_words(app: Any) -> str:
    model = str(app.query_one("#sb_model_info", Static).render()).strip()
    return "" if model in ("", "—") else model


def show_mode_line(app: Any) -> None:
    """Under the message box: mode, model, server, context, and whether changes need a yes."""
    from .components.status_bar import ROLE_COLORS

    provider, _, state = str(app.query_one("#sb_provider", Static).render()).partition(": ")
    if state in _ASKING:  # nobody knows yet: no alarm
        provider, state = f"{provider} ({state})", "configured"
    server = escape(provider) if state in _FINE else f"[bold #ff5555]{escape(provider)}{f' ({escape(state)})' if state else ''}[/]"
    fast = mode_words(app) == "TURBO"
    color = "#ff8800" if fast else ROLE_COLORS.get(app.active_role, "#3b82f6")
    mode = f"[bold {color}]{mode_words(app)}[/]" + (" [dim](reads only)[/]" if app.active_role == "strategic" else " [dim](asks nothing)[/]" if fast else "")
    parts = [mode, escape(model_words(app)), f"[dim]{server}[/]" if state in _FINE else server]
    limit = int(app.context_window or 0)
    if app.total_tokens and limit and not app.query_one("#right_sidebar").display:  # one place for one number
        parts.append(f"[dim]{short_number(app.total_tokens)} of {short_number(limit)} ({app.total_tokens / limit * 100:.0f}%)[/]")
    autonomous, permissive = BridgeUiServicesMixin.get_autonomy_state()
    if autonomous:
        parts.append("[bold #ff8800]\\[auto][/]" + (" [bold #ff5555]\\[permissive][/]" if permissive else ""))
    app.query_one("#mode_line", Static).update("  ·  ".join(part for part in parts if part))


def is_in_use(app: Any, provider: str) -> bool:
    """True for the chosen server, and for the one that the window shows; true for any as long as none is chosen."""
    try:
        active = BridgeUiServicesMixin.active_provider_name()
        shown = str(app.query_one("#sb_provider", Static).render()).partition(": ")[0]
    except Exception:  # noqa: BLE001 -- while the window opens or closes
        return True
    names = {name.strip().lower().replace(" ", "_").replace("-", "_") for name in (active, shown)}
    return not active or provider.strip().lower().replace(" ", "_").replace("-", "_") in names


def answer_is_known(app: Any, provider: str) -> bool:
    try:
        shown, _, state = str(app.query_one("#sb_provider", Static).render()).partition(": ")
    except Exception:  # noqa: BLE001 -- while the window opens or closes
        return False  # nothing drawn yet is not an answer already on screen
    return shown.lower() == provider.lower() and state in ("not connected", "connected", "reachable", "model ready")


def learn_from_the_run(app: Any, receipt: Mapping[str, Any]) -> None:
    """A message that was answered, or not, says more about the server than the check at the start."""
    provider = str(app.query_one("#sb_provider", Static).render()).partition(": ")[0]
    failed = "llm_call_failed" in str(receipt.get("reason") or "")
    if provider and (failed or receipt.get("outcome") == "success"):
        app._update_provider_status_widgets(provider, "disconnected" if failed else "model_ready")
    if failed:  # it may have been started again at another port
        app._bridge.schedule_served_model_check()


def show_sidebar(app: Any) -> None:
    """Parts of the sidebar without content take no room."""
    app.query_one("#sb_session").display = bool(app.pending_tasks or app.queue_size)
    source = getattr(app, "_context_source", "")
    app.query_one("#sb_context_title", Label).update("CONTEXT" + (f" [dim]{escape(source)}[/]" if source else ""))
    app.query_one("#sb_context").display = False  # tokens in and out: /status has them
    app.query_one("#sb_cost").display = app._session_cost > 0
    for name in ("#sb_files_title", "#sb_files"):
        app.query_one(name).display = bool(app._modified_files)
    app.query_one("#sb_topic", Label).update(app._session_custom_title or getattr(app, "_topic", "") or "New conversation")


def show_mcp_servers(app: Any, running: bool = False) -> None:
    servers = BridgeUiServicesMixin.list_mcp_servers(app._bridge.working_dir or None)
    lines = []
    for server in servers:
        on = server.get("enabled", True) is not False
        state = "on" if on and running else "ready" if on else "off"
        lines.append(f"[{'#22c55e' if on and running else 'dim'}]•[/] {escape(str(server.get('name') or '?'))} [dim]{state}[/]")
    app.query_one("#sb_mcp", Static).update("\n".join(lines))
    for name in ("#sb_mcp_title", "#sb_mcp"):
        app.query_one(name).display = bool(servers)


def refresh(app: Any) -> None:
    """Called after every change of the status; parts that are not there yet, or a test double, are skipped."""
    for show in (show_mode_line, show_sidebar):
        try:
            show(app)
        except Exception:  # noqa: BLE001, S112 -- the display never stops the work
            continue


_SETTLED_S = 0.3


def resized(app: Any, width: int) -> None:
    """Fit the window to its size, and once more when the size has settled.

    While the edge is dragged, sizes come faster than they are drawn, and the last one can get lost.
    """
    _fit(app, width)
    if (waiting := getattr(app, "_settle_timer", None)) is not None:
        waiting.stop()
    app._settle_timer = app.set_timer(_SETTLED_S, lambda: _settled(app))


def _terminal_size(app: Any) -> Any:
    """From the terminal itself: ``COLUMNS`` and ``LINES`` in the environment do not follow it."""
    from textual.geometry import Size

    for stream in () if app.is_headless else (sys.__stdout__, sys.__stderr__, sys.__stdin__):
        try:
            return Size(*os.get_terminal_size(stream.fileno()))  # type: ignore[union-attr]
        except (AttributeError, OSError, ValueError):
            continue
    return app.size


def _settled(app: Any) -> None:
    from textual.events import Resize

    try:
        real = _terminal_size(app)
        if real != app.size:  # the last signal got lost: this goes the usual way, and settles again
            app.post_message(Resize(real, real))
            return
    except Exception:  # noqa: BLE001, S110 -- while the window closes, or a terminal that cannot say
        pass
    _fit(app, int(app.size.width))


def _fit(app: Any, width: int) -> None:
    """Fit the sidebar, and draw all again: the Windows console leaves parts of the old size on the screen."""
    try:
        app._apply_responsive_sidebar(width)
        if (driver := getattr(app, "_driver", None)) is not None:
            driver.write("\x1b[2J\x1b[?25l")
        app.screen.refresh(layout=True)
        app.call_after_refresh(refresh, app)  # the sidebar came or went, and with it the place of the context
    except Exception:  # noqa: BLE001, S110 -- while the window opens or closes
        pass


def end_words(app: Any, seconds: float) -> str:
    """The quiet line under an answer."""
    parts = [mode_words(app), model_words(app), f"{seconds:.1f} s" if 0 < seconds < 10 else f"{int(seconds)} s" if seconds else ""]
    return "  ·  ".join(part for part in parts if part)

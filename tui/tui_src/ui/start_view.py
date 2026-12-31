"""The view before the first message: name, message box and project in the middle, nothing else."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from textual.containers import VerticalScroll
from textual.widget import Widget
from textual.widgets import Static

_HINTS = "/project other project    /sessions earlier conversation    shift+tab plan    /help"


class ChatLog(VerticalScroll):
    """The conversation. Whatever is put into it ends the start view, so nothing can stay hidden behind it."""

    def mount(self, *widgets: Any, **places: Any) -> Any:
        show_start_view(self.app, False)
        return super().mount(*widgets, **places)

    def set_reactive(self, reactive: Any, value: Any) -> None:
        """Following new output puts a short conversation at a negative place: at the bottom of a big window."""
        if reactive in (Widget.scroll_y, Widget.scroll_target_y):
            value = max(0, value)
        super().set_reactive(reactive, value)


def branch_of(folder: str | Path) -> str:
    """The Git branch of *folder*, read from its files; empty without one."""
    try:
        for place in (start := Path(folder).resolve(), *start.parents):
            git = place / ".git"
            if git.is_file():  # a worktree
                git = (place / git.read_text(encoding="utf-8").partition("gitdir:")[2].strip()).resolve()
            if (git / "HEAD").is_file():
                head = (git / "HEAD").read_text(encoding="utf-8").strip()
                return head.removeprefix("ref: refs/heads/") if head.startswith("ref:") else head[:8]
    except (OSError, UnicodeDecodeError):
        pass
    return ""


def add_start_view(app: Any) -> None:
    app.mount(Static("CodingAgent", id="start_title", markup=False), before="#user_input")
    app.mount(Static("", id="start_info", markup=False), after="#mode_line")
    show_start_view(app, True)


def show_start_view(app: Any, shown: bool) -> None:
    """Switch between the start and the conversation."""
    work = app.query_one("#main_workspace")
    if work.has_class("start") == shown:
        return
    work.set_class(shown, "start")
    if shown:
        refresh_start_view(app)


def _look_for_an_update(app: Any) -> None:
    """In the background, at most one question a day; the answer is a line of the start view."""
    from ._bridge_tools import update_words

    app._update_words = ""

    def ask() -> None:
        app._update_words = update_words()
        tell = getattr(app._bridge, "_schedule_callback", None)
        if app._update_words and callable(tell):
            tell(lambda: refresh_start_view(app))

    threading.Thread(target=ask, daemon=True, name="update-check").start()


def refresh_start_view(app: Any) -> None:
    if not hasattr(app, "_update_words"):
        _look_for_an_update(app)
    folder = str(Path(app._bridge.working_dir or ".").resolve())
    branch = branch_of(folder)
    left = app._bridge.stopped_work() or getattr(app, "_left_by_a_stop", "")
    app._left_by_a_stop = left  # it is told once; this view may be drawn again
    for info in app.query("#start_info"):
        info.update(f"{folder}{f'   ({branch})' if branch else ''}\n\n{f'{left}{chr(10)}{chr(10)}' if left else ''}{_HINTS}{f'{chr(10)}{chr(10)}{app._update_words}' if app._update_words else ''}")


def show_branch(app: Any) -> None:
    branch = branch_of(app._bridge.working_dir or ".")
    for shown in app.query("#sb_git").results(Static):  # none while the window closes
        shown.update(f"● {branch}" if branch else "○ no Git branch")

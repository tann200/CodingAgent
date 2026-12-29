"""The view before the first message: name, message box and project in the middle, nothing else."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from textual.containers import VerticalScroll
from textual.widgets import Static

_HINTS = "/project other project    /sessions earlier conversation    shift+tab plan    /help"


class ChatLog(VerticalScroll):
    """The conversation. Whatever is put into it ends the start view, so nothing can stay hidden behind it."""

    def mount(self, *widgets: Any, **places: Any) -> Any:
        show_start_view(self.app, False)
        return super().mount(*widgets, **places)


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
    app.mount(Static("", id="start_info", markup=False), after="#user_input")
    show_start_view(app, True)


def show_start_view(app: Any, shown: bool) -> None:
    """Switch between the start and the conversation."""
    work = app.query_one("#main_workspace")
    if work.has_class("start") == shown:
        return
    work.set_class(shown, "start")
    if shown:
        refresh_start_view(app)


def refresh_start_view(app: Any) -> None:
    """Mode and model, then the project; they change while the start is shown."""
    folder = str(Path(app._bridge.working_dir or ".").resolve())
    branch = branch_of(folder)
    mode = "PLAN (reads only)" if app.active_role == "strategic" else "BUILD"
    model = str(app.query_one("#provider_banner", Static).render()).strip()
    for info in app.query("#start_info"):
        info.update(f"{mode}  ·  {model}\n{folder}{f'   ({branch})' if branch else ''}\n\n{_HINTS}")


def show_branch(app: Any) -> None:
    branch = branch_of(app._bridge.working_dir or ".")
    app.query_one("#sb_git", Static).update(f"● {branch}" if branch else "○ no Git branch")

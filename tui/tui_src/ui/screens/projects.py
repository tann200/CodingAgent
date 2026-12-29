"""Choose the project to work on: known projects, a folder that is typed, or one dragged into the window."""

from __future__ import annotations

import os
from pathlib import Path
from typing import ClassVar

from textual import on
from textual.app import App, ComposeResult
from textual.binding import BindingType
from textual.containers import Container
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from .._bridge_ui_services import BridgeUiServicesMixin
from ..plain_console import driver_for

_MOST_FOLDERS = 60


def typed_folder(text: str) -> Path | None:
    """The path in *text*. A folder that is dragged into a window may arrive in quotes."""
    text = text.strip()
    if text.startswith("& "):  # PowerShell
        text = text[2:].strip()
    text = text.strip("\"'")
    if not text:
        return None
    path = Path(os.path.expanduser(text))
    return path if path.is_absolute() else None


def folders_for(text: str, known: list[str]) -> list[str]:
    """Known projects that contain the words, or the folders below a path that is typed."""
    path = typed_folder(text)
    if path is None:
        words = text.lower().split()
        return [p for p in known if all(word in p.lower() for word in words)]
    whole = path.is_dir()
    parent, start = (path, "") if whole else (path.parent, path.name.lower())
    try:
        inside = sorted((p for p in parent.iterdir() if p.is_dir() and not p.name.startswith(".")), key=lambda p: p.name.lower())
    except OSError:
        inside = []
    return ([str(path)] if whole else []) + [str(p) for p in inside if p.name.lower().startswith(start)][:_MOST_FOLDERS]


class ProjectScreen(ModalScreen[str | None]):
    """Answers with the folder of the project, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "close", "Close"),
        ("down", "move(1)", "Down"),
        ("up", "move(-1)", "Up"),
        ("tab", "complete", "Complete"),
    ]
    DEFAULT_CSS = """
    ProjectScreen { align: center middle; }
    #projects { width: 90; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: $surface; border: tall $primary; }
    #projects_title { text-style: bold; }
    #projects_list { height: auto; max-height: 10; margin-bottom: 1; }
    #projects_error { color: $error; height: auto; }
    #projects_hint { color: $text-muted; }
    """

    def __init__(self, current: str = "", text: str = "") -> None:
        super().__init__()
        self._current, self._text = current, text
        recent = BridgeUiServicesMixin.recent_projects()
        self._known = recent + BridgeUiServicesMixin.nearby_projects()
        self._shown: list[str] = []

    def compose(self) -> ComposeResult:
        with Container(id="projects"):
            yield Label("Which project do you want to work on?", id="projects_title")
            yield Input(self._text, placeholder="Type a name or a path, or drag a folder into this window", id="projects_input")
            yield Static("", id="projects_error", markup=False)
            yield OptionList(id="projects_list", markup=False)
            yield Static("↑/↓ choose   Enter open   Tab go into the folder   Esc close", id="projects_hint", markup=False)

    def on_mount(self) -> None:
        self.query_one("#projects_list", OptionList).can_focus = False
        self._show(self._text)
        self.query_one(Input).focus()

    def _show(self, text: str) -> None:
        self._shown = folders_for(text, self._known)
        listed = self.query_one("#projects_list", OptionList)
        listed.clear_options()
        same = os.path.normcase(self._current)
        listed.add_options([Option(f"{Path(p).name or p}   {p}{'   (open now)' if os.path.normcase(p) == same else ''}") for p in self._shown])
        listed.display = bool(self._shown)
        listed.highlighted = 0 if self._shown else None
        self.query_one("#projects_error", Static).update("")

    @on(Input.Changed, "#projects_input")
    def _typed(self, event: Input.Changed) -> None:
        self._show(event.value)

    @on(Input.Submitted, "#projects_input")
    def _entered(self, event: Input.Submitted) -> None:
        self._show_if_stale(event.value)
        index = self.query_one("#projects_list", OptionList).highlighted
        self._open(self._shown[index] if index is not None and index < len(self._shown) else event.value)

    def _show_if_stale(self, text: str) -> None:
        if self._shown != folders_for(text, self._known):
            self._show(text)

    @on(OptionList.OptionSelected, "#projects_list")
    def _clicked(self, event: OptionList.OptionSelected) -> None:
        self._open(self._shown[event.option_index])

    def _open(self, text: str) -> None:
        path = typed_folder(text)
        if path is not None and BridgeUiServicesMixin.is_project(path):
            self.dismiss(str(path.resolve()))
            return
        problem = "This is a whole drive or your home folder. Choose one project in it." if path and path.is_dir() else "There is no such folder."
        self.query_one("#projects_error", Static).update(problem if text.strip() else "Type or choose a folder first.")

    def action_move(self, step: int) -> None:
        listed = self.query_one("#projects_list", OptionList)
        if self._shown:
            listed.highlighted = ((listed.highlighted or 0) + step) % len(self._shown)

    def action_complete(self) -> None:
        index = self.query_one("#projects_list", OptionList).highlighted
        if index is not None and self._shown:
            field = self.query_one(Input)
            field.value = self._shown[index].rstrip("\\/") + os.sep
            field.cursor_position = len(field.value)

    def action_close(self) -> None:
        self.dismiss(None)


class ProjectApp(App[str | None]):
    """The first start: nothing is known yet, so the list of projects is the first window."""

    TITLE = "CodingAgent"

    def __init__(self) -> None:
        super().__init__(driver_class=driver_for(App))

    def on_mount(self) -> None:
        self.push_screen(ProjectScreen(), self.exit)

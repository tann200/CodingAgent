"""One list with search for all models: loaded ones first, and what cannot be used last, with the reason."""

from __future__ import annotations

from typing import Any, ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from .._bridge_ui_services import BridgeUiServicesMixin
from .server import ServerScreen

_ADD = "+ Add a server"


class ModelScreen(ModalScreen[tuple[str, str] | None]):
    """Answers with the provider and the model, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "close", "Close"),
        ("down", "move(1)", "Down"),
        ("up", "move(-1)", "Up"),
        ("pagedown", "move(10)", "Down"),
        ("pageup", "move(-10)", "Up"),
        Binding("ctrl+e", "change", "Change the server", priority=True),
    ]
    DEFAULT_CSS = """
    ModelScreen { align: center middle; }
    #models { width: 96; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: $surface; border: tall $primary; }
    #models_title { text-style: bold; }
    #models_list { height: auto; max-height: 16; margin: 1 0; }
    #models_hint { color: $text-muted; }
    """

    def __init__(self, provider: str = "", model: str = "", text: str = "") -> None:
        super().__init__()
        self._provider, self._model, self._text = provider, model, text
        self._rows: list[Any] = []
        self._shown: list[Any] = []
        self._asked = 0
        self._wanted = ""  # a server that was just added: its first model gets the mark
        self._moved = False

    def compose(self) -> ComposeResult:
        with Container(id="models"):
            yield Label("Which model do you want to use?", id="models_title")
            yield Input(self._text, placeholder="Type a part of the name", id="models_input")
            yield OptionList(id="models_list", markup=False)
            yield Static("↑/↓ choose   Enter use   Ctrl+E change address or key   Esc close", id="models_hint", markup=False)

    def on_mount(self) -> None:
        self.query_one("#models_list", OptionList).can_focus = False
        self.query_one(Input).focus()
        self._ask()

    def _ask(self) -> None:
        self._asked += 1
        number, current = self._asked, self._provider
        self._rows = BridgeUiServicesMixin.model_choices(current, online=False)
        self._show()

        def work() -> None:
            rows = BridgeUiServicesMixin.model_choices(current, online=True)
            self.app.call_from_thread(self._answered, number, rows)

        self.run_worker(work, thread=True, exit_on_error=False)

    def _answered(self, number: int, rows: list[Any]) -> None:
        if number == self._asked and self.is_attached:
            self._rows = rows
            self._show()

    def _show(self) -> None:
        listed, text = self.query_one("#models_list", OptionList), self.query_one(Input).value.strip()
        before = self._marked() if self._moved else None
        words = text.lower().split()
        self._shown = [row for row in self._rows if all(word in f"{row.label} {row.model} {row.note}".lower() for word in words)]
        options = []
        for row in self._shown:
            used = "   (in use)" if row.model and (row.provider, row.model) == (self._provider, self._model) else ""
            note = f"   {row.note}" if row.note else ""
            options.append(f"{row.model}   {row.label}{note}{used}" if row.model else f"{row.label}:{note[2:]}")
        if text and not any(row.model for row in self._shown) and self._provider:
            options.append(f'Use "{text}" on {self._provider}, though it is not in the list')
        listed.clear_options()
        listed.add_options([Option(line) for line in [*options, _ADD]])
        self._mark(before)

    def _mark(self, before: Any) -> None:
        """The row of before, if the user went to it; else the new server, the model in use, or the first row."""
        def place(fits: Any) -> int | None:
            return next((i for i, row in enumerate(self._shown) if fits(row)), None)

        found = None
        if before is not None:
            found = place(lambda row: (row.provider, row.model) == (before.provider, before.model))
        if found is None and self._wanted:
            found = place(lambda row: row.provider == self._wanted)
        if found is None:
            found = place(lambda row: (row.provider, row.model) == (self._provider, self._model))
        self.query_one("#models_list", OptionList).highlighted = found or 0

    def _marked(self) -> Any:
        index = self.query_one("#models_list", OptionList).highlighted
        return self._shown[index] if index is not None and index < len(self._shown) else None

    @on(Input.Changed, "#models_input")
    def _typed(self) -> None:
        self._moved = False
        self._show()

    @on(Input.Submitted, "#models_input")
    def _entered(self) -> None:
        self._choose(self.query_one("#models_list", OptionList).highlighted or 0)

    @on(OptionList.OptionSelected, "#models_list")
    def _clicked(self, event: OptionList.OptionSelected) -> None:
        self._choose(event.option_index)

    def _choose(self, index: int) -> None:
        last = self.query_one("#models_list", OptionList).option_count - 1
        if index < len(self._shown):
            row = self._shown[index]
            if row.model:
                self.dismiss((row.provider, row.model))
            else:
                self._change(row)
        elif index == last:
            self.app.push_screen(ServerScreen(), self._server_done)
        else:
            self.dismiss((self._provider, self.query_one(Input).value.strip()))

    def _change(self, row: Any) -> None:
        """The address or the key of the server in *row*."""
        if row.own:
            self.app.push_screen(ServerScreen(row.provider), self._server_done)
            return
        if row.provider == "github_copilot":
            from ..features.oauth.screen import DeploymentSelectScreen

            self.app.push_screen(DeploymentSelectScreen(), lambda _: self._ask())
            return
        from ..features.settings.screen import ProviderConfigScreen

        address = BridgeUiServicesMixin.load_provider_credentials(row.provider).get("base_url", "")
        self.app.push_screen(ProviderConfigScreen(row.provider, row.label, existing_base_url=address), lambda _: self._ask())

    def _server_done(self, done: tuple[str, str] | None) -> None:
        if done is None:
            return
        what, key = done
        self.app._own_server_changed(what, key)  # type: ignore[attr-defined]
        self._wanted = key if what == "saved" else ""
        self._moved = False
        self.query_one(Input).value = ""
        self._ask()

    def action_move(self, step: int) -> None:
        listed = self.query_one("#models_list", OptionList)
        self._moved = True
        if abs(step) == 1:
            listed.highlighted = ((listed.highlighted or 0) + step) % listed.option_count
        else:
            listed.highlighted = max(0, min(listed.option_count - 1, (listed.highlighted or 0) + step))

    def action_change(self) -> None:
        row = self._marked()
        if row is not None:
            self._change(row)

    def action_close(self) -> None:
        self.dismiss(None)

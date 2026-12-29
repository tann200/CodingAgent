"""Add a server that speaks the OpenAI protocol, test it, change it or remove it."""

from __future__ import annotations

from typing import Any, ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from .._bridge_ui_services import BridgeUiServicesMixin


class ServerScreen(ModalScreen[tuple[str, str] | None]):
    """Answers with what happened and the key of the server, such as ``("saved", "my_box")``, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [("escape", "close", "Close")]
    DEFAULT_CSS = """
    ServerScreen { align: center middle; }
    #server { width: 80; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: $surface; border: tall $primary; }
    #server Label { margin-top: 1; }
    #server #server_title { text-style: bold; margin-top: 0; }
    #server_words { height: auto; margin: 1 0; }
    #server_words.good { color: $success; }
    #server_words.bad { color: $error; }
    #server_actions { height: auto; }
    #server_actions Button { margin-right: 1; min-width: 10; }
    """

    def __init__(self, key: str = "") -> None:
        super().__init__()
        self._key = key
        self._saved: dict[str, Any] = BridgeUiServicesMixin.own_server(key) if key else {}
        self._tries = 0
        self._remove_asked = False

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="server", can_focus=False):
            yield Label(f"Server {self._key}" if self._key else "Add a server", id="server_title", markup=False)
            yield Static("Any program or service with the OpenAI protocol: llama.cpp, vLLM, LM Studio, Ollama, LiteLLM ...", markup=False)
            yield Label("Address")
            yield Input(str(self._saved.get("base_url") or ""), placeholder="http://127.0.0.1:8080/v1", id="server_address")
            yield Label("Name")
            yield Input(self._key, placeholder="such as my-server", id="server_name")
            yield Label("API key, only if the server wants one")
            yield Input(password=True, placeholder="saved; type to change it" if self._saved.get("has_key") else "", id="server_key")
            yield Static("", id="server_words", markup=False)
            with Horizontal(id="server_actions"):
                yield Button("Test", id="server_test")
                yield Button("Save", variant="primary", id="server_save")
                if self._key:
                    yield Button("Remove", variant="error", id="server_remove")
                yield Button("Cancel", id="server_cancel")

    def on_mount(self) -> None:
        self.query_one("#server_address", Input).focus()

    def _typed(self, name: str) -> str:
        return self.query_one(f"#server_{name}", Input).value.strip()

    def _say(self, words: str, kind: str = "") -> None:
        shown = self.query_one("#server_words", Static)
        shown.set_classes(kind)
        shown.update(words)

    @on(Input.Submitted)
    def _entered(self) -> None:
        self.focus_next()

    @on(Input.Changed)
    def _changed(self) -> None:
        self._tries += 1  # an answer for what was typed before does not count any more
        self._wait(False)

    @on(Button.Pressed, "#server_test")
    def _test(self) -> None:
        self._ask(save=False)

    @on(Button.Pressed, "#server_save")
    def _save(self) -> None:
        self._ask(save=True)

    def _wait(self, waiting: bool) -> None:
        for button in ("#server_test", "#server_save"):
            self.query_one(button, Button).disabled = waiting

    def _ask(self, *, save: bool) -> None:
        self._tries += 1
        attempt, name, address, key = self._tries, self._typed("name"), self._typed("address"), self._typed("key")
        self._say("Asking the server ...")
        self._wait(True)

        def work() -> None:
            answer = BridgeUiServicesMixin.ask_server(address, key, self._key)
            self.app.call_from_thread(self._answered, attempt, answer, name, key, save)

        self.run_worker(work, thread=True, exit_on_error=False)

    def _answered(self, attempt: int, answer: Any, name: str, key: str, save: bool) -> None:
        if attempt != self._tries or not self.is_attached:
            return
        self._wait(False)
        self._say(answer.words, "good" if answer.ok else "bad")
        if not save or not answer.base_url:
            return
        if not answer.ok and not answer.can_wait:
            return
        try:
            saved = BridgeUiServicesMixin.save_own_server(name, answer.base_url, key, answer.models, self._key)
        except ValueError as exc:
            self._say(str(exc), "bad")
            self.query_one("#server_name", Input).focus()
            return
        except OSError:
            self._say("The settings of the user could not be written. Nothing was saved.", "bad")
            return
        self.dismiss(("saved", saved))

    @on(Button.Pressed, "#server_remove")
    def _remove(self) -> None:
        if not self._remove_asked:
            self._remove_asked = True
            self.query_one("#server_remove", Button).label = "Sure?"
            self._say(f"Remove {self._key} with its address and key? Press the button again.", "bad")
            return
        try:
            BridgeUiServicesMixin.remove_own_server(self._key)
        except (ValueError, OSError):
            self._say("The settings of the user could not be written. Nothing was removed.", "bad")
            return
        self.dismiss(("removed", self._key))

    @on(Button.Pressed, "#server_cancel")
    def action_close(self) -> None:
        self.dismiss(None)

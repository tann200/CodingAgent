"""/mcp screen: the servers with their state in words, and add/test/on/off/remove.

Follows the list-with-search pattern of ``screens/models.py`` and the
form-with-Test pattern of ``screens/server.py``.  No src.core imports —
the bridge adapters in ``_bridge_mcp.py`` are the only backend path.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar, Optional

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container, Horizontal
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Select, Static
from textual.widgets.option_list import Option

from ..._bridge_mcp import BridgeMcpMixin

_ADD = "+ Add a server"
_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_UNSAFE_RE = re.compile(r"[;&$`\\|<>]")


def _row_text(row: dict[str, Any]) -> str:
    """One server as words: ``name — state, N tools``."""
    tools = int(row.get("tools") or 0)
    line = f"{row.get('name', '?')} — {row.get('state') or 'not connected'}"
    if tools:
        line += f", {tools} tool" + ("s" if tools != 1 else "")
    return line


class McpScreen(ModalScreen[None]):
    """Lists the MCP servers with their state in words; Esc closes."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "close", "Close"),
        ("down", "move(1)", "Down"),
        ("up", "move(-1)", "Up"),
        ("pagedown", "move(10)", "Down"),
        ("pageup", "move(-10)", "Up"),
        Binding("ctrl+a", "add", "Add a server", priority=True),
        Binding("ctrl+t", "test", "Test the server", priority=True),
        Binding("ctrl+o", "toggle_server", "Turn on or off", priority=True),
        Binding("ctrl+r", "remove", "Remove", priority=True),
    ]
    DEFAULT_CSS = """
    McpScreen { align: center middle; }
    #mcp_box { width: 90; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: $surface; border: tall $primary; }
    #mcp_title { text-style: bold; }
    #mcp_list { height: auto; max-height: 14; margin: 1 0; }
    #mcp_words { height: auto; margin-bottom: 1; color: $text-muted; }
    #mcp_hint { color: $text-muted; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[dict[str, Any]] = []
        self._shown: list[dict[str, Any]] = []
        self._tries = 0
        self._remove_asked = False
        self._remove_target = ""

    def compose(self) -> ComposeResult:
        with Container(id="mcp_box"):
            yield Label("MCP servers", id="mcp_title")
            yield Input(placeholder="Type a part of the name", id="mcp_search")
            yield OptionList(id="mcp_list", markup=False)
            yield Static("", id="mcp_words")
            yield Static(
                "↑/↓ choose   Enter test   Ctrl+O on/off   Ctrl+R remove   "
                "Ctrl+A add   Esc close",
                id="mcp_hint",
                markup=False,
            )

    # -- data ------------------------------------------------------------

    def _bridge(self) -> Any:
        return getattr(self.app, "_bridge", None)

    def _workdir(self) -> Any:
        bridge = self._bridge()
        orch = getattr(bridge, "_orchestrator", None) if bridge is not None else None
        return getattr(orch, "working_dir", None) or getattr(
            bridge, "working_dir", None
        )

    def _orchestrator(self) -> Any:
        bridge = self._bridge()
        return getattr(bridge, "_orchestrator", None)

    def on_mount(self) -> None:
        self.query_one("#mcp_list", OptionList).can_focus = False
        self.query_one(Input).focus()
        self._reload()

    def _reload(self, keep: str = "") -> None:
        self._rows = BridgeMcpMixin.mcp_server_rows(
            self._workdir(), self._orchestrator()
        )
        self._show(keep)

    def _say(self, words: str) -> None:
        self.query_one("#mcp_words", Static).update(words)

    def _show(self, keep: str = "") -> None:
        listed = self.query_one("#mcp_list", OptionList)
        text = self.query_one("#mcp_search", Input).value.strip()
        words = text.lower().split()
        self._shown = [
            row
            for row in self._rows
            if all(
                word in f"{row.get('name')} {row.get('state')}".lower()
                for word in words
            )
        ]
        listed.clear_options()
        lines = [_row_text(row) for row in self._shown]
        listed.add_options([Option(line) for line in [*lines, _ADD]])
        if text and not self._shown:
            self._say(
                f'No server matches "{text}". Clear the search box to see '
                "every server."
            )
        elif not self._rows:
            self._say("No servers yet. Press Ctrl+A to add one.")
        else:
            self._say("")
        if keep:
            found = next(
                (
                    i
                    for i, row in enumerate(self._shown)
                    if row.get("name") == keep
                ),
                None,
            )
            listed.highlighted = found if found is not None else 0
        else:
            listed.highlighted = 0

    def _marked(self) -> Optional[dict[str, Any]]:
        listed = self.query_one("#mcp_list", OptionList)
        index = listed.highlighted
        if index is not None and index < len(self._shown):
            return self._shown[index]
        return None

    # -- events ----------------------------------------------------------

    @on(Input.Changed, "#mcp_search")
    def _typed(self) -> None:
        self._remove_asked = False
        self._remove_target = ""
        self._show()

    @on(Input.Submitted, "#mcp_search")
    def _entered(self) -> None:
        self._activate(self.query_one("#mcp_list", OptionList).highlighted or 0)

    @on(OptionList.OptionSelected, "#mcp_list")
    def _clicked(self, event: OptionList.OptionSelected) -> None:
        self._activate(event.option_index)

    def _activate(self, index: int) -> None:
        if index < len(self._shown):
            self._run_test(self._shown[index])
        else:
            self._open_add()

    # -- actions ---------------------------------------------------------

    def action_move(self, step: int) -> None:
        listed = self.query_one("#mcp_list", OptionList)
        if abs(step) == 1:
            listed.highlighted = (
                (listed.highlighted or 0) + step
            ) % listed.option_count
        else:
            listed.highlighted = max(
                0, min(listed.option_count - 1, (listed.highlighted or 0) + step)
            )

    def action_add(self) -> None:
        self._open_add()

    def _open_add(self) -> None:
        self.app.push_screen(McpAddScreen(), self._add_done)

    def _add_done(self, result: Any) -> None:
        self._remove_asked = False
        self._remove_target = ""
        keep = str(result.get("name") or "") if isinstance(result, dict) else ""
        self._reload(keep)
        if keep:
            self._say(f"'{keep}' is saved. It connects when a session starts.")

    def action_test(self) -> None:
        row = self._marked()
        if row is None:
            self._say("Choose a server with ↑/↓ first, then press Ctrl+T.")
            return
        self._run_test(row)

    def _run_test(self, row: dict[str, Any]) -> None:
        name = str(row.get("name") or "?")
        entry = dict(row.get("entry") or {"name": name})
        self._tries += 1
        number = self._tries
        self._say(f"Testing {name} ...")

        def work() -> None:
            answer = BridgeMcpMixin.mcp_test_entry(name, entry)
            self.app.call_from_thread(self._test_answered, number, answer)

        self.run_worker(work, thread=True, exit_on_error=False)

    def _test_answered(self, number: int, answer: Any) -> None:
        if number == self._tries and self.is_attached:
            self._say(str(answer.get("words") or ""))

    def action_toggle_server(self) -> None:
        row = self._marked()
        if row is None:
            self._say("Choose a server with ↑/↓ first, then press Ctrl+O.")
            return
        name = str(row.get("name") or "?")
        enabled = bool(row.get("enabled", True))
        now_on = not enabled
        changed = BridgeMcpMixin.mcp_set_enabled(name, now_on, self._workdir())
        if not changed:
            self._say(
                f"No server named '{name}' is in the configuration any more. "
                "The list is out of date — press Esc and open /mcp again."
            )
            return
        row["enabled"] = now_on
        row["state"] = "not connected" if now_on else "off"
        self._remove_asked = False
        self._remove_target = ""
        self._show(name)
        self._say(f"{name} is {'on' if now_on else 'off'}.")

    def action_remove(self) -> None:
        row = self._marked()
        if row is None:
            self._say("Choose a server with ↑/↓ first, then press Ctrl+R.")
            return
        name = str(row.get("name") or "?")
        if not self._remove_asked or self._remove_target != name:
            self._remove_asked = True
            self._remove_target = name
            self._say(f"Press Ctrl+R again to remove '{name}'.")
            return
        removed = BridgeMcpMixin.mcp_remove_server(name, self._workdir())
        self._remove_asked = False
        self._remove_target = ""
        if not removed:
            self._say(
                f"No server named '{name}' is in the configuration any more. "
                "The list is out of date — press Esc and open /mcp again."
            )
            return
        self._rows = [
            item for item in self._rows if str(item.get("name")) != name
        ]
        self._show("")
        self._say(f"{name} is removed.")

    def action_close(self) -> None:
        self.dismiss(None)


class McpAddScreen(ModalScreen[Optional[dict[str, Any]]]):
    """A form: name, program or address, and scope; Test before Save."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "close", "Close"),
    ]
    DEFAULT_CSS = """
    McpAddScreen { align: center middle; }
    #mcp_add_box { width: 80; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: $surface; border: tall $primary; }
    #mcp_add_box Label { margin-top: 1; }
    #mcp_add_title { text-style: bold; margin-top: 0; }
    #mcp_add_words { height: auto; margin: 1 0; }
    #mcp_add_words.good { color: $success; }
    #mcp_add_words.bad { color: $error; }
    #mcp_add_actions { height: auto; }
    #mcp_add_actions Button { margin-right: 1; }
    """

    def __init__(self, name: str = "", command: str = "", scope: str = "workspace") -> None:
        super().__init__()
        self._preset_name = name
        self._preset_command = command
        self._preset_scope = scope if scope in ("user", "workspace") else "workspace"
        self._tries = 0
        self._pending: Optional[dict[str, Any]] = None

    def compose(self) -> ComposeResult:
        with Container(id="mcp_add_box"):
            yield Label("Add an MCP server", id="mcp_add_title", markup=False)
            yield Input(
                value=self._preset_name,
                placeholder="Name, for example: shop",
                id="mcp_add_name",
            )
            yield Input(
                value=self._preset_command,
                placeholder="Program or address, for example: npx -y shop-mcp",
                id="mcp_add_command",
            )
            yield Label("For")
            yield Select(
                [("This project", "workspace"), ("All projects", "user")],
                value=self._preset_scope,
                id="mcp_add_scope",
            )
            yield Static(
                "Test first: the words below say what the server has.",
                id="mcp_add_words",
                markup=False,
            )
            with Horizontal(id="mcp_add_actions"):
                yield Button("Suggestions", id="mcp_add_suggest")
                yield Button("Test", id="mcp_add_test")
                yield Button("Save", id="mcp_add_save", variant="primary")
                yield Button("Cancel", id="mcp_add_cancel")

    def on_mount(self) -> None:
        self.query_one("#mcp_add_name", Input).focus()

    def _typed(self, name: str) -> str:
        return self.query_one(f"#mcp_add_{name}", Input).value.strip()

    def _say(self, words: str, kind: str = "") -> None:
        shown = self.query_one("#mcp_add_words", Static)
        shown.set_classes(kind)
        shown.update(words)

    @on(Input.Changed)
    def _changed(self) -> None:
        self._tries += 1  # an answer for what was typed before does not count

    @on(Input.Submitted)
    def _entered(self) -> None:
        self.focus_next()

    def _validate(self) -> Optional[dict[str, Any]]:
        """The entry from the form, or None with words saying what to fix."""
        name = self._typed("name")
        command = self._typed("command")
        scope = str(self.query_one("#mcp_add_scope", Select).value or "workspace")
        if not name:
            self._say(
                "Give the server a name first, for example: shop. "
                "Use only letters, digits, - and _.",
                "bad",
            )
            return None
        if not _NAME_RE.match(name):
            self._say(
                f"'{name}' is not a usable name. "
                "Use only letters, digits, - and _.",
                "bad",
            )
            return None
        if not command:
            self._say(
                "Type the program or address that starts the server, "
                "for example: npx -y shop-mcp.",
                "bad",
            )
            return None
        if _UNSAFE_RE.search(command):
            self._say(
                "The command contains unsafe characters (& ; $ ` \\ | < >). "
                "Remove them or replace them, then test again.",
                "bad",
            )
            return None
        entry: dict[str, Any]
        if command.lower().startswith(("http://", "https://")):
            entry = {"url": command, "transport": "http"}
        else:
            entry = {"cmd": command.split(), "transport": "stdio"}
        entry.update(
            {"name": name, "scope": scope, "enabled": True, "auto_register_tools": True}
        )
        return entry

    def _wait(self, waiting: bool) -> None:
        for button in ("#mcp_add_test", "#mcp_add_save"):
            self.query_one(button, Button).disabled = waiting

    @on(Button.Pressed, "#mcp_add_test")
    def _test(self) -> None:
        entry = self._validate()
        if entry is None:
            return
        name = str(entry["name"])
        self._tries += 1
        attempt = self._tries
        self._say(f"Testing {name} ...")
        self._wait(True)

        def work() -> None:
            answer = BridgeMcpMixin.mcp_test_entry(name, dict(entry))
            self.app.call_from_thread(self._test_answered, attempt, answer)

        self.run_worker(work, thread=True, exit_on_error=False)

    def _test_answered(self, attempt: int, answer: Any) -> None:
        if attempt != self._tries or not self.is_attached:
            return
        self._wait(False)
        self._say(
            str(answer.get("words") or ""),
            "good" if answer.get("ok") else "bad",
        )

    @on(Button.Pressed, "#mcp_add_save")
    def _save(self) -> None:
        entry = self._validate()
        if entry is None:
            return
        self._pending = entry
        where = "this project" if entry["scope"] == "workspace" else "all projects"
        command = " ".join(entry.get("cmd") or []) or str(entry.get("url") or "")
        self.app.push_screen(
            McpTrustScreen(
                server_name=str(entry["name"]),
                command=command,
                where=where,
            ),
            self._trust_answered,
        )

    def _trust_answered(self, confirmed: Any) -> None:
        if not confirmed or not self._pending:
            self._say("Nothing was saved. Change the form or press Cancel.", "bad")
            return
        entry = self._pending
        try:
            BridgeMcpMixin.mcp_save_server(
                str(entry["name"]), entry, self._workdir()
            )
        except (ValueError, OSError) as exc:
            self._say(
                f"The server was not saved: {exc}. Fix the form and try again.",
                "bad",
            )
            return
        self.dismiss({"saved": True, "name": str(entry["name"])})

    @on(Button.Pressed, "#mcp_add_suggest")
    def _suggest(self) -> None:
        self.app.push_screen(McpPresetScreen(), self._preset_chosen)

    def _preset_chosen(self, name: Any) -> None:
        if not name:
            return
        for preset in BridgeMcpMixin.mcp_presets():
            if preset.get("name") == name:
                entry = preset.get("entry") or {}
                cmd = entry.get("cmd") or []
                command = (
                    " ".join(str(part) for part in cmd)
                    if cmd
                    else str(entry.get("url") or "")
                )
                self.query_one("#mcp_add_name", Input).value = str(name)
                self.query_one("#mcp_add_command", Input).value = command
                scope = str(entry.get("scope") or "workspace")
                if scope in ("user", "workspace"):
                    self.query_one("#mcp_add_scope", Select).value = scope
                self._say(
                    "The form is filled from the suggestion. "
                    "Test it before saving."
                )
                return

    def _workdir(self) -> Any:
        bridge = getattr(self.app, "_bridge", None)
        orch = (
            getattr(bridge, "_orchestrator", None) if bridge is not None else None
        )
        return getattr(orch, "working_dir", None) or getattr(
            bridge, "working_dir", None
        )

    @on(Button.Pressed, "#mcp_add_cancel")
    def action_close(self) -> None:
        self.dismiss(None)


class McpPresetScreen(ModalScreen[Optional[str]]):
    """Catalog suggestions; choosing one only fills the add form."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "close", "Close"),
        ("down", "move(1)", "Down"),
        ("up", "move(-1)", "Up"),
        ("pagedown", "move(10)", "Down"),
        ("pageup", "move(-10)", "Up"),
    ]
    DEFAULT_CSS = """
    McpPresetScreen { align: center middle; }
    #mcp_preset_box { width: 90; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: $surface; border: tall $primary; }
    #mcp_preset_title { text-style: bold; }
    #mcp_preset_list { height: auto; max-height: 14; margin: 1 0; }
    #mcp_preset_words { height: auto; margin-bottom: 1; color: $text-muted; }
    #mcp_preset_hint { color: $text-muted; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[dict[str, Any]] = []
        self._shown: list[dict[str, Any]] = []

    def compose(self) -> ComposeResult:
        with Container(id="mcp_preset_box"):
            yield Label("Suggestions", id="mcp_preset_title")
            yield Input(placeholder="Type a part of the name or description", id="mcp_preset_search")
            yield OptionList(id="mcp_preset_list", markup=False)
            yield Static("", id="mcp_preset_words")
            yield Static(
                "↑/↓ choose   Enter fill the form   Esc cancel",
                id="mcp_preset_hint",
                markup=False,
            )

    def on_mount(self) -> None:
        self.query_one("#mcp_preset_list", OptionList).can_focus = False
        self.query_one(Input).focus()
        self._rows = BridgeMcpMixin.mcp_presets()
        self._show()

    def _say(self, words: str) -> None:
        self.query_one("#mcp_preset_words", Static).update(words)

    def _show(self) -> None:
        listed = self.query_one("#mcp_preset_list", OptionList)
        text = self.query_one("#mcp_preset_search", Input).value.strip()
        words = text.lower().split()
        self._shown = [
            row
            for row in self._rows
            if all(
                word
                in f"{row.get('name')} {row.get('description')}".lower()
                for word in words
            )
        ]
        listed.clear_options()
        lines = [
            f"{row.get('name')} — {row.get('description') or 'no description'}"
            for row in self._shown
        ]
        listed.add_options([Option(line) for line in lines])
        listed.highlighted = 0
        if text and not self._shown:
            self._say(
                f'No suggestion matches "{text}". Clear the search box.'
            )
        else:
            self._say("")

    def _marked(self) -> Optional[dict[str, Any]]:
        listed = self.query_one("#mcp_preset_list", OptionList)
        index = listed.highlighted
        if index is not None and index < len(self._shown):
            return self._shown[index]
        return None

    @on(Input.Changed, "#mcp_preset_search")
    def _typed(self) -> None:
        self._show()

    @on(Input.Submitted, "#mcp_preset_search")
    def _entered(self) -> None:
        self._choose()

    @on(OptionList.OptionSelected, "#mcp_preset_list")
    def _clicked(self, event: OptionList.OptionSelected) -> None:
        index = event.option_index
        listed = self.query_one("#mcp_preset_list", OptionList)
        listed.highlighted = index if index < len(self._shown) else None
        self._choose()

    def _choose(self) -> None:
        row = self._marked()
        self.dismiss(str(row.get("name")) if row else None)

    def action_move(self, step: int) -> None:
        listed = self.query_one("#mcp_preset_list", OptionList)
        if abs(step) == 1:
            listed.highlighted = (
                (listed.highlighted or 0) + step
            ) % max(1, listed.option_count)
        else:
            listed.highlighted = max(
                0, min(listed.option_count - 1, (listed.highlighted or 0) + step)
            )

    def action_close(self) -> None:
        self.dismiss(None)


class McpTrustScreen(ModalScreen[bool]):
    """The question of trust: a server runs with the rights of the user."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "close", "Close"),
    ]
    DEFAULT_CSS = """
    McpTrustScreen { align: center middle; }
    #mcp_trust_box { width: 78; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: $surface; border: tall $warning; }
    #mcp_trust_msg { margin-bottom: 1; }
    #mcp_trust_btns { align: right middle; height: auto; }
    #mcp_trust_btns Button { margin-left: 1; }
    """

    def __init__(self, server_name: str, command: str, where: str) -> None:
        super().__init__()
        self._server_name = server_name
        self._command = command
        self._where = where

    def compose(self) -> ComposeResult:
        with Container(id="mcp_trust_box"):
            yield Static(
                f"Add and trust this MCP server for {self._where}?\n\n"
                f"Server: {self._server_name}\n"
                f"Command: {self._command}\n\n"
                "The server runs with the rights of the user: it can read "
                "and change your files and use the network. "
                "Nothing is saved until you say yes.",
                id="mcp_trust_msg",
                markup=False,
            )
            with Horizontal(id="mcp_trust_btns"):
                yield Button("Trust and add", id="mcp_trust_yes", variant="warning")
                yield Button("Cancel", id="mcp_trust_no", variant="default")

    @on(Button.Pressed, "#mcp_trust_yes")
    def _yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#mcp_trust_no")
    def _no(self) -> None:
        self.dismiss(False)

    def action_close(self) -> None:
        self.dismiss(False)

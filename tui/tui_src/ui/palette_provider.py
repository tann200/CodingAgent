"""What ``Ctrl+P`` shows: our commands in groups, with their keys (TUI-32).

Without a word the list is short: one line for each command.  Themes, skills, models and the
commands of Textual (screenshot, maximize) come only when somebody looks for them.
"""

from __future__ import annotations

from functools import partial
from typing import Any, Callable, List, Tuple

from textual.command import DiscoveryHit, Hit, Hits, Provider
from textual.content import Content
from textual.system_commands import SystemCommandsProvider

from .events import PaletteCommand, SlashCommand

# group -> (label, slash_or_action, help_text)
PALETTE_GROUPS: Tuple[Tuple[str, Tuple[Tuple[str, str, str], ...]], ...] = (
    ("Session", (
        ("New Session (/new)", "slash:new", "Start a fresh conversation session"),
        ("Sessions Browser", "action_open_sessions", "Browse and restore saved sessions"),
        ("Timeline (/timeline)", "slash:timeline", "Open session message timeline"),
        ("Rename Session (/rename)", "slash:rename", "Give this session a name"),
        ("Fork Session (/fork)", "slash:fork", "Fork current session to an independent copy"),
        ("Export Conversation (/export)", "slash:export", "Export conversation to Markdown"),
        ("Compact Context (/compact)", "slash:compact", "Compact conversation history deterministically"),
    )),
    ("Work", (
        ("Copy Answer (/copy)", "slash:copy", "Copy the last answer"),
        ("Git Diff (/diff)", "slash:diff", "Show working-directory git diff"),
        ("Undo Last Message (/undo)", "slash:undo", "Take the last message back, with the files that it changed"),
        ("Redo (/redo)", "slash:redo", "Bring back what undo took, until the next message"),
        ("Continue Task (/continue)", "slash:continue", "Restore and resume previous task"),
        ("Unfinished Work (/unfinished)", "slash:unfinished", "List unfinished work, or go on with one"),
        ("To-do List (/tasks)", "slash:tasks", "Show the to-do list of the agent"),
        ("Prompt Queue (/queue)", "slash:queue", "Inspect, pop, clear, or enqueue follow-up prompts"),
        ("Interrupt Agent (/interrupt)", "slash:interrupt", "Cancel currently running agent turn"),
        ("Turbo (/turbo)", "slash:turbo", "Run commands without asking, until you switch it off"),
        ("Git Worktree (/worktree)", "slash:worktree", "List or manage git worktrees"),
    )),
    ("Model", (
        ("Model (/model)", "slash:model", "Choose a model, or add a server"),
        ("Fast Model (/fast)", "slash:fast", "Switch to fastest/smallest configured model"),
        ("Reasoning Effort (/reasoning)", "slash:reasoning", "Inspect or set reasoning budget (off|low|medium|high)"),
    )),
    ("View", (
        ("Toggle Sidebar", "action_toggle_sidebar", "Show or hide right status sidebar"),
        ("Toggle Console", "action_toggle_console", "Show or hide debug console panel"),
        ("Thoughts (/thoughts)", "slash:thoughts", "Show or hide the thoughts of the model"),
        ("Theme (/theme)", "slash:theme", "List or switch TUI theme"),
        ("Clear Chat (/clear)", "slash:clear", "Clear visible chat panel (keeps session history)"),
    )),
    ("Setup", (
        ("Help (/help)", "slash:help", "Show all available slash commands"),
        ("Open Project (/project)", "slash:project", "Work on another project"),
        ("Settings", "action_open_settings", "Open provider and TUI settings"),
        ("Local Setup (/setup)", "action_open_setup", "Guided first-run loopback runtime setup"),
        ("Status (/status)", "slash:status", "Inspect provider, model, policy tier & toolset"),
        ("Doctor (/doctor)", "slash:doctor", "Diagnose local models, context & flat tool schemas"),
        ("Skills (/skills)", "slash:skills", "List discovered workspace, user & bundled skills"),
        ("MCP Servers (/mcp)", "slash:mcp", "List or manage MCP server connections"),
        ("External Editor", "action_open_editor", "Show configured $EDITOR / $VISUAL"),
        ("Quit (/quit)", "slash:quit", "Exit CodingAgent"),
    )),
)
STATIC_PALETTE_COMMANDS: Tuple[Tuple[str, str, str], ...] = tuple(row for _group, rows in PALETTE_GROUPS for row in rows)

#: Where a slash command and a key of the window do the same.
_KEY_OF_SLASH = {
    "slash:copy": "copy_answer", "slash:model": "open_model_picker", "slash:quit": "quit_app", "slash:turbo": "toggle_turbo",
}
_NAME_WIDTH = 32


def key_of(app: Any, action: str) -> str:
    """The key that does the same, read from the window: a changed key is shown as it is now."""
    wanted = _KEY_OF_SLASH.get(action) or action.removeprefix("action_")
    for key, bound in app._bindings:
        if bound.action == wanted:
            return "+".join(part.capitalize() for part in str(key).split("+"))
    return "Esc Esc" if action == "slash:interrupt" else ""


class SearchedSystemCommands(SystemCommandsProvider):
    """The commands of Textual itself: only for who looks for them."""

    async def discover(self) -> Hits:
        nothing: Tuple[DiscoveryHit, ...] = ()
        for hit in nothing:
            yield hit


class CodingAgentCommands(Provider):
    """Slash commands, actions of the window, themes, skills and models."""

    _entries: List[Tuple[str, Callable[[], Any], str]] | None = None

    async def discover(self) -> Hits:
        for group, rows in PALETTE_GROUPS:
            for number, (label, action, _help) in enumerate(rows):
                yield DiscoveryHit(
                    Content.assemble(
                        (f"{'' if number else group:<9}", "bold"), f"{label:<{_NAME_WIDTH}}", (key_of(self.app, action), "dim")
                    ),
                    partial(self.app.post_message, PaletteCommand(action)),
                    text=label,
                )

    def _collect_entries(self) -> List[Tuple[str, Callable[[], Any], str]]:
        app: Any = self.app
        entries: List[Tuple[str, Callable[[], Any], str]] = []
        for label, action, help_text in STATIC_PALETTE_COMMANDS:
            key = key_of(app, action)
            entries.append((label, partial(app.post_message, PaletteCommand(action)), f"{help_text} ({key})" if key else help_text))

        for theme_name in sorted(getattr(app, "available_themes", {}).keys()):
            entries.append(
                (
                    f"Theme: {theme_name}",
                    partial(app.post_message, SlashCommand("theme", theme_name)),
                    f"Switch UI theme to {theme_name}",
                )
            )

        from ._bridge_ui_services import BridgeUiServicesMixin

        try:
            bridge = getattr(app, "_bridge", None)
            wdir = getattr(bridge, "working_dir", None) if bridge is not None else None
            for meta in BridgeUiServicesMixin.list_skills(wdir).values():
                entries.append(
                    (
                        f"Skill: /{meta.name}",
                        partial(app.post_message, SlashCommand("skills", meta.name)),
                        f"[{meta.source_scope}] {meta.description}",
                    )
                )
        except Exception:
            pass

        try:
            active = BridgeUiServicesMixin.active_provider_name()
            # Without a login or a key a service is not set up; a known local server only when it was chosen or added.
            usable = {
                row.provider for row in BridgeUiServicesMixin.model_choices(active, online=False)
                if row.model or row.own or row.provider == active
            }
            for item in app._settings.get_all_models_flat():
                model_id, provider = str(item.get("model") or ""), str(item.get("provider_id") or "")
                if model_id and provider in usable:
                    entries.append(
                        (
                            f"Model: {model_id} ({item.get('provider_name') or provider})",
                            partial(app._use_model, provider, model_id),
                            f"Switch active model to {model_id}",
                        )
                    )
        except Exception:
            pass
        return entries

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        q_clean = (query or "").strip().lower()
        if self._entries is None:
            self._entries = self._collect_entries()
        for label, callback, help_text in self._entries:
            score = matcher.match(label)
            if score == 0 and q_clean and (q_clean in help_text.lower() or q_clean in label.lower()):
                score = 0.5
            if score > 0:
                yield Hit(score, matcher.highlight(label), callback, help=help_text)

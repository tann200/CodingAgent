"""DP-13a guard: every advertised TUI interaction has mapped, resolving evidence.

The data lives in :mod:`tests.e2e.tui_action_inventory`. This module turns it
into executable coverage and fails when a key, palette entry or slash command is
advertised without a named test, resolves to a dead handler, or is dispatched
twice.
"""

from __future__ import annotations

import importlib
import inspect
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from tests.e2e import tui_action_inventory as inv
from tests.e2e.test_tui_system_e2e import _isolate_tui_env, _wait_until
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components.chat_input import SLASH_COMMANDS, SLASH_COMMAND_DESCRIPTIONS, commands_for
from tui.tui_src.ui.events import SlashCommand
from tui.tui_src.ui.palette_provider import CodingAgentCommands, STATIC_PALETTE_COMMANDS
from tui.tui_src.ui.slash_command_registry import _SIMPLE_COMMANDS, resolve_simple_slash_handler

# (key, action) pairs exercised by ``test_binding_key_dispatches_once``; the
# guard below keeps this list in lockstep with BINDING_COVERAGE.
BINDING_KEY_CASES: tuple[tuple[str, str], ...] = (
    ("shift+tab", "toggle_plan_mode"),
    ("alt+y", "approve_active_permission"),
    ("alt+a", "approve_active_permission_always"),
    ("alt+n", "deny_active_permission"),
    ("ctrl+b", "toggle_sidebar"),
    ("ctrl+t", "toggle_turbo"),
    ("ctrl+l", "toggle_console"),
    ("ctrl+o", "show_commands"),
    ("ctrl+s", "open_settings"),
    ("f2", "open_model_picker"),
    ("f6", "open_profile_settings"),
    ("alt+c", "copy_answer"),
    ("ctrl+r", "open_sessions"),
    ("ctrl+q", "quit_app"),
)

_SELF = "tests/e2e/test_tui_action_inventory.py"


def _binding_action(binding: object) -> str:
    if isinstance(binding, tuple):
        return str(binding[1])
    return str(getattr(binding, "action"))


def _binding_key(binding: object) -> str:
    if isinstance(binding, tuple):
        return str(binding[0])
    return str(getattr(binding, "key"))


def _resolve_reference(reference: str) -> object:
    """Import ``path/to/test_file.py::Name::method`` and return the target."""

    file_part, _, selector = reference.partition("::")
    module = importlib.import_module(file_part[: -len(".py")].replace("/", "."))
    target: object = module
    for name in selector.split("::"):
        target = getattr(target, name)
    return target


def _all_coverage() -> list[tuple[str, inv.Coverage]]:
    rows: list[tuple[str, inv.Coverage]] = []
    for label, coverage in inv.BINDING_COVERAGE.items():
        rows.append((f"binding:{label}", coverage))
    for label, coverage in inv.INPUT_GESTURE_COVERAGE.items():
        rows.append((f"gesture:{label}", coverage))
    for label, coverage in inv.PALETTE_ACTION_COVERAGE.items():
        rows.append((f"palette:{label}", coverage))
    for label, coverage in inv.SLASH_COVERAGE.items():
        rows.append((f"slash:{label}", coverage))
    for label, coverage in inv.SCREEN_COVERAGE.items():
        rows.append((f"screen:{label[0]}/{label[1]}", coverage))
    return rows


# ---------------------------------------------------------------------------
# Static inventory guards: no advertised interaction may be unmapped.
# ---------------------------------------------------------------------------


def test_every_binding_action_is_inventoried() -> None:
    advertised = {_binding_action(b) for b in AgentApp.BINDINGS}
    assert advertised == set(inv.BINDING_COVERAGE), (
        "BINDINGS and BINDING_COVERAGE drifted; add/remove a row for "
        f"{advertised.symmetric_difference(inv.BINDING_COVERAGE)}"
    )


def test_binding_keys_are_unique() -> None:
    keys = [_binding_key(b) for b in AgentApp.BINDINGS if _binding_key(b)]
    duplicates = {key for key in keys if keys.count(key) > 1}
    assert not duplicates, f"duplicate key bindings dispatch twice: {duplicates}"


def test_binding_dispatch_cases_cover_all_keys() -> None:
    assert sorted(BINDING_KEY_CASES) == sorted(
        (_binding_key(b), _binding_action(b)) for b in AgentApp.BINDINGS
    )


def test_palette_entries_map_to_real_targets() -> None:
    actions = inv.palette_actions()
    labels = [label for label, _, _ in STATIC_PALETTE_COMMANDS]
    assert len(labels) == len(set(labels))
    assert set(inv.PALETTE_ACTION_COVERAGE) <= set(actions)
    duplicates = {action for action in actions if actions.count(action) > 1}
    assert not duplicates, f"palette advertises duplicate dispatch targets: {duplicates}"

    unmapped: list[str] = []
    for action in actions:
        if action.startswith("slash:"):
            target = action[len("slash:") :].split(maxsplit=1)[0]
            if target not in inv.SLASH_COVERAGE:
                unmapped.append(action)
            continue
        stripped = action[len("action_") :] if action.startswith("action_") else action
        if stripped in inv.BINDING_COVERAGE:
            continue
        if action in inv.PALETTE_ACTION_COVERAGE:
            continue
        unmapped.append(action)
    assert not unmapped, f"palette entries without inventory rows: {unmapped}"


def test_palette_slash_targets_are_dispatchable() -> None:
    for target in inv.palette_slash_targets():
        assert target in inv.SLASH_COVERAGE, target
        resolved = resolve_simple_slash_handler(AgentApp, target)
        assert resolved is not None or target in inv.EXPLICIT_SLASH_COMMANDS, target


def test_palette_actions_resolve_to_real_methods() -> None:
    for action in inv.palette_actions():
        if action.startswith("slash:"):
            continue
        assert callable(getattr(AgentApp, action, None)), (
            f"palette advertises {action} but AgentApp has no such callable"
        )


def test_binding_actions_resolve_to_real_methods() -> None:
    for action in inv.BINDING_COVERAGE:
        assert callable(getattr(AgentApp, f"action_{action}", None)), (
            f"binding advertises {action} but AgentApp.action_{action} is missing"
        )


def test_slash_commands_fully_mapped_without_duplicate_dispatch() -> None:
    implemented = inv.EXPLICIT_SLASH_COMMANDS | inv.registry_slash_commands()
    assert implemented == set(inv.SLASH_COVERAGE)
    assert inv.documented_slash_commands() == implemented
    assert inv.readme_slash_commands() <= implemented
    overlap = set(inv.EXPLICIT_SLASH_COMMANDS) & inv.registry_slash_commands()
    assert not overlap, f"commands dispatched by two paths: {overlap}"


def test_registry_handlers_resolve_to_callables() -> None:
    for command in inv.registry_slash_commands():
        resolved = resolve_simple_slash_handler(AgentApp, command)
        assert resolved is not None, f"/{command} has no registry handler"
        assert callable(resolved.handler), f"/{command} handler is not callable"
        name = _SIMPLE_COMMANDS[command][0]
        assert name in dir(AgentApp), f"/{command} points at missing {name}"


def test_documented_aliases_target_implemented_commands() -> None:
    for alias, target in inv.DOCUMENTED_SLASH_ALIASES.items():
        assert alias in inv.SLASH_COVERAGE, alias
        assert target in inv.SLASH_COVERAGE, target
        assert alias in inv.registry_slash_commands(), alias
        assert target in inv.registry_slash_commands(), target
        assert _SIMPLE_COMMANDS[alias] == _SIMPLE_COMMANDS[target]


def test_autocomplete_commands_are_implemented() -> None:
    assert len(SLASH_COMMANDS) == len(set(SLASH_COMMANDS))
    assert set(SLASH_COMMANDS) == set(SLASH_COMMAND_DESCRIPTIONS)
    assert inv.autocomplete_commands() == set(inv.SLASH_COVERAGE)


def test_screen_controls_match_coverage_rows() -> None:
    controls = set(inv.SCREEN_CONTROLS)
    assert len(controls) == len(inv.SCREEN_CONTROLS), "duplicate screen control ids"
    assert controls == set(inv.SCREEN_COVERAGE), (
        "screen control rows drifted; diff="
        f"{controls.symmetric_difference(inv.SCREEN_COVERAGE)}"
    )


def test_readme_keys_are_real_bindings_or_gestures() -> None:
    documented = inv.documented_readme_keys()
    assert documented, "README key table not parsed"
    binding_keys = {_binding_key(b) for b in AgentApp.BINDINGS}
    known = binding_keys | set(inv.INPUT_GESTURE_COVERAGE)
    unmapped = {key for key in documented if key not in known}
    assert not unmapped, f"README advertises unknown keys: {unmapped}"


# ---------------------------------------------------------------------------
# Evidence guards: every named test must exist and explain cancel/error.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("label,coverage", _all_coverage(), ids=[row[0] for row in _all_coverage()])
def test_coverage_row_has_resolving_evidence(label: str, coverage: inv.Coverage) -> None:
    error = coverage.validation_error()
    assert error is None, f"{label}: {error}"
    assert coverage.test is not None
    success = _resolve_reference(coverage.test)
    assert callable(success), f"{label}: {coverage.test} is not callable"
    if coverage.error:
        failure = _resolve_reference(coverage.error)
        assert callable(failure), f"{label}: {coverage.error} is not callable"
    if coverage.deferred:
        assert coverage.deferred.startswith("DP-"), label


def test_no_orphan_coverage_references_to_this_module() -> None:
    """Guard against renaming SELF tests without updating every row."""

    for label, coverage in _all_coverage():
        for reference in (coverage.test, coverage.error):
            if reference and reference.startswith(f"{_SELF}::"):
                assert _resolve_reference(reference) is not None, (label, reference)


# ---------------------------------------------------------------------------
# Executable coverage for interactions whose named test lives here.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_static_palette_callbacks_dispatch_once(tmp_path, monkeypatch):
    """Follow provider callbacks through PaletteCommand, stopping before side effects."""
    _isolate_tui_env(monkeypatch, tmp_path)
    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        seen = []
        post = app.post_message

        def capture(message):
            if isinstance(message, SlashCommand):
                seen.append(f"slash:{message.command} {message.args}".strip())
                return True
            return post(message)

        monkeypatch.setattr(app, "post_message", capture)
        for action in inv.palette_actions():
            if not action.startswith("slash:"):
                monkeypatch.setattr(app, action, lambda name=action: seen.append(name))
        entries = CodingAgentCommands(app.screen)._collect_entries()
        for label, action, _ in STATIC_PALETTE_COMMANDS:
            callbacks = [callback for title, callback, _ in entries if title == label]
            assert len(callbacks) == 1, label
            callbacks[0]()
            await pilot.pause()
            assert seen == [action], label
            seen.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("key,action", BINDING_KEY_CASES, ids=[case[0] for case in BINDING_KEY_CASES])
async def test_binding_key_dispatches_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, action: str
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    app = AgentApp(working_dir=tmp_path, trusted=True)
    calls: list[str] = []
    monkeypatch.setattr(app, f"action_{action}", lambda: calls.append(action))
    async with app.run_test(size=(130, 40)) as pilot:
        await pilot.click("#user_input")
        await pilot.press(key)
        await pilot.pause()
    assert calls == [action], (key, action, calls)


@pytest.mark.asyncio
async def test_double_escape_interrupts_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    app = AgentApp(working_dir=tmp_path, trusted=True)
    interrupt = Mock()
    monkeypatch.setattr(app._bridge, "force_interrupt", interrupt)
    async with app.run_test(size=(130, 40)) as pilot:
        await pilot.click("#user_input")
        await pilot.press("escape")
        interrupt.assert_not_called()
        await pilot.press("escape")
        await pilot.pause()
    assert interrupt.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["tab", "enter"])
async def test_file_completion_keeps_chat_focus(tmp_path, monkeypatch, key):
    _isolate_tui_env(monkeypatch, tmp_path)
    (tmp_path / "example.py").write_text("value = 1\n", encoding="utf-8")
    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        await pilot.click("#user_input")
        await pilot.press("at", *"exam", key, "x")
        area = app.query_one("#user_input")
        assert area.text == "@example.py x"
        assert app.focused is area
        assert not app._bridge.history


@pytest.mark.asyncio
async def test_slash_tab_completes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        text_area = app.query_one("#user_input")
        await pilot.click("#user_input")
        await pilot.press("slash", "h", "e", "tab")
        assert text_area.text == "/help"
        assert app.focused is text_area
        await pilot.press(*(["backspace"] * 4), "s", "tab")
        matches = commands_for("/s")  # without the second names (TUI-32)
        assert text_area.text == matches[0]
        for expected in matches[1:] + matches[:1]:
            await pilot.press("tab")
            assert text_area.text == expected
        assert app.focused is text_area
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: bool(app.query(".system_msg")), timeout=3)
        assert text_area.text == ""
        assert not app._bridge.history


@pytest.mark.asyncio
@pytest.mark.parametrize("command", sorted(inv.EXPLICIT_SLASH_COMMANDS))
async def test_explicit_slash_command_dispatches_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """Every explicitly dispatched slash command reaches a real effect once."""

    _isolate_tui_env(monkeypatch, tmp_path)
    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        if command in ("help", "status"):
            probe = AsyncMock()
            monkeypatch.setattr(app, "_mount_chat_widget", probe)
        elif command == "clear":
            probe = Mock()
            monkeypatch.setattr(app, "_clear_chat_panel", probe)
        elif command in ("new", "reset"):
            probe = Mock()
            monkeypatch.setattr(app._bridge, "start_new_session", probe)
        elif command == "compact":
            probe = Mock(return_value=False)
            monkeypatch.setattr(app._bridge, "compact_context", probe)
        elif command == "continue":
            app._last_task_text = "probe task"
            probe = Mock()
            monkeypatch.setattr(app._bridge, "restore_and_continue", probe)
        elif command in ("undo", "redo"):
            probe = AsyncMock()
            monkeypatch.setattr(app, f"_slash_{command}", probe)
        elif command == "revert":
            probe = AsyncMock()
            monkeypatch.setattr(app, "_slash_revert", probe)
        elif command == "interrupt":
            probe = Mock()
            monkeypatch.setattr(app._bridge, "force_interrupt", probe)
        elif command == "settings":
            probe = Mock()
            monkeypatch.setattr(app, "action_open_settings", probe)
        elif command == "setup":
            probe = Mock()
            monkeypatch.setattr(app, "action_open_setup", probe)
        elif command == "sessions":
            probe = Mock()
            monkeypatch.setattr(app, "action_open_sessions", probe)
        elif command == "timeline":
            probe = Mock()
            monkeypatch.setattr(app, "push_screen", probe)
        elif command == "quit":
            probe = Mock()
            monkeypatch.setattr(app, "action_quit_app", probe)
        else:  # pragma: no cover - guards the explicit set above
            raise AssertionError(f"unhandled explicit command {command}")

        send_prompt = Mock()
        monkeypatch.setattr(app._bridge, "send_prompt", send_prompt)
        await pilot.click("#user_input")
        await pilot.press("slash", *command, "enter")
        reached = await _wait_until(pilot, lambda: probe.call_count >= 1, timeout=3.0)
        await pilot.pause()
        send_prompt.assert_not_called()

    assert reached, f"/{command} produced no observable effect"
    assert probe.call_count == 1, (command, probe.call_count)


def _check_controls(screen, name: str, excluded: tuple[str, ...] = ()) -> None:
    """Check both directions: missing expected fields and new unmapped inputs."""
    expected = {wid for group, wid in inv.SCREEN_CONTROLS if group == name} - set(excluded)
    for widget in screen.query("Button, Input, Select, Checkbox, Switch, TextArea, RadioButton"):
        assert widget.id, f"{name}: control without an inventory ID: {widget}"
        assert widget.id in expected, (name, widget.id)
    for wid in expected:
        screen.query_one(f"#{wid}")


@pytest.mark.asyncio
@pytest.mark.parametrize("connected", [False, True])
async def test_settings_fields_are_reachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, connected: bool
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    from tui.tui_src.ui.features.settings.screen import SettingsScreen
    monkeypatch.setattr(SettingsScreen, "_check_copilot_auth", lambda self: connected)

    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        # Let the asynchronous startup catalog arrive before installing the
        # three representative providers whose controls are inventoried.
        assert await _wait_until(pilot, lambda: bool(app._settings.available_providers), timeout=5)
        app._settings.apply_system_settings({}, [
            {"name": "strata", "type": "openai_compat"},
            {"name": "OpenAI", "type": "openai"},
            {"name": "GitHub Copilot", "type": "github_copilot"},
        ])
        await pilot.press("ctrl+s")
        inactive = "copilot_login_btn" if connected else "copilot_logout_btn"
        _check_controls(app.screen, "settings", (inactive,))
        assert not app.screen.query(f"#{inactive}")


@pytest.mark.asyncio
async def test_provider_config_fields_are_reachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    from tui.tui_src.ui.features.settings.screen import ProviderConfigScreen

    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(120, 40)):
        await app.push_screen(ProviderConfigScreen("strata", "Strata"))
        _check_controls(app.screen, "provider_config", ("api_key_input",))
        await app.pop_screen()
        await app.push_screen(ProviderConfigScreen("openai", "OpenAI"))
        _check_controls(app.screen, "provider_config", ("base_url_input",))


@pytest.mark.asyncio
async def test_setup_fields_are_reachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)

    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.click("#user_input")
        await pilot.press("slash", *"setup", "enter")
        _check_controls(app.screen, "setup")


@pytest.mark.asyncio
async def test_session_fields_are_reachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)

    app = AgentApp(working_dir=tmp_path, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("ctrl+r")
        _check_controls(app.screen, "sessions")
        from tui.tui_src.ui.screens.session_list import DeleteSessionScreen
        await app.push_screen(DeleteSessionScreen("Example"))
        _check_controls(app.screen, "delete_session")


def test_inventory_module_is_tests_e2e_path() -> None:
    assert Path(inv.__file__).parent == Path(__file__).parent
    assert inspect.isfunction(test_binding_key_dispatches_once)

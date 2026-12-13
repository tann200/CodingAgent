"""Same opt-in live Google exercises through CLI and real Textual UI."""

import asyncio
import os
from pathlib import Path
import subprocess

import pytest

from tests.exercises.catalog import EXERCISES
from tests.exercises.harness import (
    Turn, assess, classify_turn, headless_command, headless_turn, init_repo, missing_tools, seed,
)

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.real_llm, pytest.mark.gemini, pytest.mark.scenario]


@pytest.mark.asyncio
@pytest.mark.timeout(380)
@pytest.mark.parametrize("interface", ["headless", "tui"])
@pytest.mark.parametrize("exercise", EXERCISES, ids=lambda ex: ex.id)
async def test_live_stack_exercise(
    interface, exercise, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    record_property,
) -> None:
    if os.getenv("CODINGAGENT_RUN_STACK_EXERCISES") != "1":
        pytest.skip("Set CODINGAGENT_RUN_STACK_EXERCISES=1 to authorize live requests")
    await run_google_exercise(
        interface, exercise, tmp_path, monkeypatch, record_property,
    )


async def run_google_exercise(
    interface, exercise, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    record_property,
) -> None:
    """Shared driver, also used by the legacy single Google TUI smoke test."""
    record_property("interface", interface)
    record_property("exercise", exercise.id)
    record_property("stack", exercise.stack)
    record_property("provider", "gemini")

    def unavailable(category):
        record_property("phase", "preflight")
        record_property("category", category)
        record_property("final_revision", "unavailable")
        record_property("verification", "not_run")

    missing = missing_tools(exercise)
    if missing:
        unavailable("missing_toolchain")
        pytest.skip("Missing toolchain: " + ", ".join(missing))

    from src.core.user_prefs import UserPrefs
    from tests.e2e.test_tui_system_e2e import _isolate_tui_env

    key = (
        os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        or UserPrefs.load().get_provider_key("gemini")
    )
    if not key:
        unavailable("missing_credential")
        pytest.skip("No Google credential configured")
    model = os.getenv("CODINGAGENT_EXERCISE_MODEL", "gemini-3.5-flash-lite")
    _isolate_tui_env(monkeypatch, tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("GEMINI_API_KEY", key)
    monkeypatch.setenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", "1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")
    prefs = UserPrefs()
    prefs.selected_model_provider = "gemini"
    prefs.selected_model_name = model
    prefs.save()  # route only; never persist the API key
    workspace = tmp_path / "workspace"
    seed(exercise, workspace)
    init_repo(workspace)
    record_property("model", "gemini-3.5-flash-lite" if model == "gemini-3.5-flash-lite" else "override")
    try:
        turn = await _drive(interface, exercise, workspace, model)
    except (TimeoutError, subprocess.TimeoutExpired):
        turn = Turn(False, "timeout")
    except Exception:
        turn = Turn(False, "incomplete_turn")
    report = await asyncio.to_thread(assess, exercise, workspace, turn)
    for name, value in report.items():
        record_property(name, value)
    if report["category"] != "passed":
        pytest.fail(f"{interface}/{exercise.id}: {report['category']} ({report['verification']})", pytrace=False)


async def _drive(interface, exercise, workspace, model) -> Turn:
    if interface == "headless":
        # Forward only required process settings and this run's Google key.
        names = (
            "PATH", "SYSTEMROOT", "WINDIR", "LANG", "HOME", "XDG_CONFIG_HOME",
            "XDG_DATA_HOME", "CODINGAGENT_PREFS", "CODINGAGENT_DATA_DIR",
            "CODINGAGENT_DISABLE_BACKGROUND_PROBES", "GEMINI_API_KEY",
            "LLM_MANAGER_ENABLE_MODEL_FALLBACK", "LLM_PROVIDER_FALLBACK_ENABLED",
        )
        env = {name: os.environ[name] for name in names if name in os.environ}
        result = await asyncio.to_thread(
            subprocess.run, headless_command(exercise, workspace, model),
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=220,
        )
        return headless_turn(result.returncode, result.stdout)
    else:
        from src.core.inference.llm_manager import get_provider_manager
        from src.core.inference.adapters.gemini_adapter import GeminiAdapter
        from tests.e2e.test_tui_system_e2e import _wait_until
        from tui.tui_src.ui.app import AgentApp
        from tui.tui_src.ui.components import ChatTextArea

        await get_provider_manager().initialize(force=True, probe=False)
        app = AgentApp(working_dir=workspace, trusted=True)
        app.active_role = "full_stack_engineer"
        app._bridge.set_active_role("full_stack_engineer")
        orch = app._bridge._orchestrator
        async with app.run_test(size=(120, 40)) as pilot:
            if orch is None or not isinstance(orch.adapter, GeminiAdapter) or orch.adapter.default_model != model:
                return Turn(False, "incomplete_turn")
            await pilot.click("#user_input")
            app.query_one("#user_input", ChatTextArea).load_text(exercise.prompt)
            await pilot.press("enter")
            try:
                bar = app.query_one("#approval_bar")
                finished = await _wait_until(
                    pilot,
                    lambda: bar.pending_count > 0 or (
                        not app.agent_running and bool(getattr(app, "_latest_receipt", None))
                    ),
                    timeout=220, interval=0.2,
                )
                return classify_turn(
                    getattr(app, "_latest_receipt", None),
                    finished=finished and any(role == "assistant" and text for role, text in app._bridge.history),
                    approval=bar.pending_count > 0, timed_out=not finished,
                )
            finally:
                if app.agent_running:
                    app._bridge.force_interrupt()

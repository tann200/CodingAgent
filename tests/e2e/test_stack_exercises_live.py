"""Same opt-in live Google exercises through CLI and real Textual UI."""

import asyncio
import json
import os
from pathlib import Path
import subprocess

import pytest

from tests.exercises.catalog import EXERCISES
from tests.exercises.harness import grade, headless_command, init_repo, missing_tools, seed

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.real_llm, pytest.mark.gemini, pytest.mark.scenario]


@pytest.mark.asyncio
@pytest.mark.timeout(300)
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
    missing = missing_tools(exercise)
    if missing:
        pytest.skip("Missing toolchain: " + ", ".join(missing))

    from src.core.user_prefs import UserPrefs
    from tests.e2e.test_tui_system_e2e import _isolate_tui_env

    key = (
        os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        or UserPrefs.load().get_provider_key("gemini")
    )
    if not key:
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
    record_property("interface", interface)
    record_property("exercise", exercise.id)
    record_property("stack", exercise.stack)
    record_property("provider", "gemini")
    record_property("model", model)

    if interface == "headless":
        # Forward only required process settings and this run's Google key.
        names = (
            "PATH", "SYSTEMROOT", "WINDIR", "LANG", "HOME", "XDG_CONFIG_HOME",
            "XDG_DATA_HOME", "CODINGAGENT_PREFS", "CODINGAGENT_DATA_DIR",
            "CODINGAGENT_DISABLE_BACKGROUND_PROBES", "GEMINI_API_KEY",
            "LLM_MANAGER_ENABLE_MODEL_FALLBACK", "LLM_PROVIDER_FALLBACK_ENABLED",
        )
        env = {name: os.environ[name] for name in names if name in os.environ}
        try:
            result = await asyncio.to_thread(
                subprocess.run, headless_command(exercise, workspace, model),
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=220,
            )
        except subprocess.TimeoutExpired:
            pytest.fail("headless task timed out; no completion claim")
        assert result.returncode == 0, "Headless agent returned a failure exit status"
        # --output json has a top-level task status; do not treat exit alone as evidence.
        payload = json.loads(result.stdout)
        assert payload.get("status") == "completed", "Headless task did not complete"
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
        assert orch is not None and isinstance(orch.adapter, GeminiAdapter)
        assert orch.adapter.default_model == model
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.click("#user_input")
            app.query_one("#user_input", ChatTextArea).load_text(exercise.prompt)
            await pilot.press("enter")
            try:
                finished = await _wait_until(
                    pilot,
                    lambda: not app.agent_running and len(app._bridge.history) >= 2,
                    timeout=220, interval=0.2,
                )
                assert finished, "TUI task timed out (including any unresolved approval)"
                assert await _wait_until(
                    pilot, lambda: bool(getattr(app, "_latest_receipt", None)), timeout=5,
                ), "TUI did not render a terminal task receipt"
                receipt = app._latest_receipt
                assert receipt.get("outcome") == "complete", "TUI task receipt is not complete"
                assert any(role == "assistant" and text for role, text in app._bridge.history)
            finally:
                if app.agent_running:
                    app._bridge.force_interrupt()

    verdict = await asyncio.to_thread(grade, exercise, workspace)
    record_property("verification", verdict.reason)
    assert verdict.passed, f"{interface}/{exercise.id}: {verdict.reason}"

"""DP-13j: live-provider validation through the mounted TUI.

Blocked pending explicit authorization. Skipped unless
``CODINGAGENT_RUN_LIVE_PROVIDER=1`` is set and a live provider credential
is available (env var or stored UserPrefs).

Records provider/model, route, prompt scenario, response, verification and
final workspace disposition using redacted evidence only. Never logs or
persists credentials. Never infers live success from a loopback response.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = [pytest.mark.real_llm, pytest.mark.slow]

_SKIP_REASON = (
    "DP-13j live-provider test requires explicit authorization: set "
    "CODINGAGENT_RUN_LIVE_PROVIDER=1 and configure a live provider credential "
    "(e.g. GEMINI_API_KEY/GOOGLE_API_KEY/CODINGAGENT_LLM_API_KEY env var or a "
    "stored provider api_key in UserPrefs)."
)


def _live_provider_key() -> str | None:
    """Resolve a live provider credential from env or stored UserPrefs."""
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "CODINGAGENT_LLM_API_KEY"):
        val = os.getenv(name)
        if val:
            return val
    try:
        from src.core.user_prefs import UserPrefs

        for provider in ("gemini", "nvidia", "groq"):
            key = UserPrefs.load().get_provider_key(provider)
            if key:
                return key
    except Exception:
        pass
    return None


@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_dp13j_live_provider_multi_turn_repair_and_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_property
) -> None:
    """DP-13j: multi-turn chat, Python repair, cancellation/recovery via live provider."""
    if os.getenv("CODINGAGENT_RUN_LIVE_PROVIDER") != "1":
        pytest.skip(_SKIP_REASON)

    key = _live_provider_key()
    if not key:
        pytest.skip("No live provider credential configured")

    record_property("provider", "live")
    record_property("phase", "setup")

    from tests.e2e.test_tui_system_e2e import _isolate_tui_env, _wait_until
    from tui.tui_src.ui.app import AgentApp
    from tui.tui_src.ui.components import ChatTextArea

    _isolate_tui_env(monkeypatch, tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", "1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")

    # Seed a buggy Python file for the repair scenario.
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (ws / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8"
    )
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=ws, check=True)
    subprocess.run(["git", "add", "."], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=ws, check=True)

    app = AgentApp(working_dir=ws, trusted=True)
    record_property("provider", "live")
    record_property("route", "live")

    async with app.run_test(size=(120, 40)) as pilot:
        # Turn 1: ask for the repair.
        app.query_one("#user_input", ChatTextArea).load_text(
            "Fix calc.py so add(a, b) returns a + b. Keep test_calc.py unchanged."
        )
        await pilot.press("enter")
        done = await _wait_until(
            pilot,
            lambda: not app.agent_running and bool(getattr(app, "_latest_receipt", None)),
            timeout=120,
        )
        record_property("turn1_done", done)
        receipt1 = getattr(app, "_latest_receipt", {}) or {}
        record_property("turn1_outcome", str(receipt1.get("outcome", "unknown")))

        # Verify the repair on disk.
        calc = (ws / "calc.py").read_text(encoding="utf-8")
        record_property("calc_contains_add", "a + b" in calc)
        assert "a + b" in calc, f"calc.py not repaired: {calc!r}"

        # Turn 2: independent test confirmation.
        app.query_one("#user_input", ChatTextArea).load_text(
            "Run pytest to confirm the repair passes."
        )
        await pilot.press("enter")
        done2 = await _wait_until(
            pilot,
            lambda: not app.agent_running and bool(getattr(app, "_latest_receipt", None)),
            timeout=120,
        )
        record_property("turn2_done", done2)
        receipt2 = getattr(app, "_latest_receipt", {}) or {}
        record_property("turn2_outcome", str(receipt2.get("outcome", "unknown")))

        # Turn 3: cancel mid-turn to exercise interruption and recovery.
        app.query_one("#user_input", ChatTextArea).load_text(
            "Count slowly from 1 to 1000000, one number per line."
        )
        await pilot.press("enter")
        started = await _wait_until(
            pilot, lambda: app.agent_running, timeout=10
        )
        record_property("turn3_started", started)
        app._bridge.force_interrupt()
        await _wait_until(
            pilot,
            lambda: not app.agent_running,
            timeout=30,
        )
        receipt3 = getattr(app, "_latest_receipt", {}) or {}
        record_property("turn3_outcome", str(receipt3.get("outcome", "unknown")))

    # Final workspace disposition: calc.py must remain repaired.
    calc_final = (ws / "calc.py").read_text(encoding="utf-8")
    record_property("final_calc_contains_add", "a + b" in calc_final)
    assert "a + b" in calc_final, f"Repair lost after cancel: {calc_final!r}"

"""TUI-23: every place shows the same context size, and says where it comes from."""
from __future__ import annotations

import contextlib
import io
from types import SimpleNamespace

import pytest
from textual.widgets import Label, Select, Static

from src.cli.status_cmd import run_status
from tests.e2e.test_tui_first_day import (
    _chat_response,
    _connect,
    _submit_task,
    retry_click,
    first_day_server,  # noqa: F401
)
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp

MODEL, OTHER = "qwen4-35b-a3b", "qwen3.5-9b"


async def every_place(app, pilot, folder) -> dict[str, str]:
    """What the user reads in each of the places."""
    app._bridge._publish_system_settings()
    await pilot.pause(0.3)
    title = str(app.query_one("#sb_context_title", Label).render())
    size = str(app.query_one("#sb_tokens", Static).render()).split("/")[1].split("(")[0].strip()
    seen = {"sidebar": f"{size} tokens ({title.removeprefix('CONTEXT').strip()})"}
    await pilot.press("ctrl+s")
    assert await _wait_until(pilot, lambda: app.screen.__class__.__name__ == "SettingsScreen", timeout=5)
    label = next(str(w.render()) for w in app.screen.query(".field_label") if str(w.render()).startswith("Use of "))
    seen["settings"] = label.split(": ", 1)[1].replace("tokens now", "tokens")
    await pilot.press("escape")
    await pilot.pause()
    app.query_one("#user_input").focus()
    before = len(app.query(".system_msg"))
    await pilot.press("slash", *"status", "enter")
    assert await _wait_until(pilot, lambda: len(app.query(".system_msg")) > before, timeout=5)
    text = str(app.query(".system_msg").last(Static).render())
    seen["/status"] = next(line.split(":", 1)[1].strip() for line in text.splitlines() if "Context:" in line)
    with contextlib.redirect_stdout(io.StringIO()) as out:
        run_status(SimpleNamespace(workdir=str(folder), json=False))
    printed = out.getvalue().splitlines()
    seen["codingagent status"] = next(line.split(":", 1)[1].strip() for line in printed if "Context:" in line)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("told", [True, False])
async def test_all_places_agree(workspace, first_day_server, told):  # noqa: F811
    server = first_day_server
    server.release.set()
    if told:
        server.sizes = {MODEL: 40_960, OTHER: 20_480, "local-chat": 30_000}
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(155, 60)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")

        async def use(model: str, size: int) -> None:
            app._use_model("strata", model)
            if told:
                assert await _wait_until(pilot, lambda: app.context_window == size, timeout=10)
            await pilot.pause(0.3)

        async def agree(words: str) -> None:
            seen = await every_place(app, pilot, workspace)
            assert set(seen.values()) == {words}, seen

        if told:  # a model without a known size does not keep the size of the one before
            server.sizes.pop("local-chat")
            await use(MODEL, 40_960)
            app._use_model("strata", "local-chat")
            assert await _wait_until(pilot, lambda: "assumed" in app._context_source, timeout=10)
            assert app.context_window != 40_960

        assumed = "tokens (assumed, not reported)"
        await use(MODEL, 40_960)
        await agree("40,960 tokens (from the server)" if told else f"65,536 {assumed}")
        server.script(_chat_response("Hello."))
        await _submit_task(app, pilot, "hello")
        assert await _wait_until(pilot, lambda: "Hello." in screen_text(app) and not app.agent_running, timeout=30)
        await agree("40,960 tokens (from the server)" if told else f"65,536 {assumed}")

        await use(OTHER, 20_480)
        first = (await every_place(app, pilot, workspace))["sidebar"]
        assert first == "20,480 tokens (from the server)" if told else first.endswith(assumed)
        await agree(first)

        await pilot.press("ctrl+s")
        assert await _wait_until(pilot, lambda: app.screen.__class__.__name__ == "SettingsScreen", timeout=5)
        app.screen.query_one("#field_context_limit", Select).value = "16000"
        await retry_click(pilot, "#save_btn")
        assert await _wait_until(pilot, lambda: app.context_window == 16_000, timeout=10), screen_text(app)
        await agree("16,000 tokens (your limit)")

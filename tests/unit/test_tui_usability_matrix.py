"""Usability & accessibility matrix tests (Deliverable 1 completion + Deliverable 5 prep).

Covers:
- Truthful provider progression: configured -> checking -> reachable -> model_ready -> disconnected
- Keyboard-only operation at 80x24 and 120x40 without relying on color
- Live terminal resize across 80x24 <-> 120x40
- Streaming chunks, lifecycle updates, and terminal receipts while a modal holds focus
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Static

from src.core.orchestration.task_receipt import build_task_receipt
from src.core.user_prefs import UserPrefs
from tui.tui_src.ui.provider_status import (
    classify_probed_provider_status,
    startup_provider_status,
)


def test_provider_status_progression_configured_checking_reachable_model_ready() -> None:
    local = {"llama_server", "strata"}

    # Pre-probe configured state is distinct from checking and never connected
    assert (
        startup_provider_status(
            provider_type="llama_server",
            has_credential=False,
            local_types=local,
            has_base_url=True,
            probe_scheduled=False,
        )
        == "configured"
    )
    assert (
        startup_provider_status(
            provider_type="llama_server",
            has_credential=False,
            local_types=local,
            has_base_url=True,
            probe_scheduled=True,
        )
        == "checking"
    )

    # Probe outcomes: unreachable -> disconnected; reachable w/o selected model -> reachable;
    # reachable with selected model installed -> model_ready
    assert (
        classify_probed_provider_status(
            reachable=False, models=[], selected_model="qwen3.5:9b"
        )
        == "disconnected"
    )
    assert (
        classify_probed_provider_status(
            reachable=True, models=["llama3:8b"], selected_model="qwen3.5:9b"
        )
        == "reachable"
    )
    assert (
        classify_probed_provider_status(
            reachable=True, models=["qwen3.5:9b", "llama3:8b"], selected_model="qwen3.5:9b"
        )
        == "model_ready"
    )


def test_bridge_models_list_promotes_active_provider_to_model_ready_or_reachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.core.inference.provider_manager import ProviderManager as _PM
    from tui.tui_src.ui.app import AgentApp
    from tui.tui_src.ui.bus import ProviderStatusChangeEvent

    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))
    monkeypatch.setattr(_PM, "probe_providers", lambda self, providers=None: None)
    UserPrefs(
        {
            "selected_model_provider": "llama_server",
            "selected_model_name": "qwen3.5:9b",
        },
        path=prefs_path,
    ).save()

    app = AgentApp(working_dir=tmp_path)
    posted: list[object] = []
    app._bridge._post = posted.append  # type: ignore[method-assign]

    # Server reachable, selected model missing -> reachable
    app._bridge._on_models_list({"provider": "llama_server", "models": ["other:7b"]})
    ev1 = [e for e in posted if isinstance(e, ProviderStatusChangeEvent)][-1]
    assert ev1.provider == "llama_server"
    assert ev1.new_status == "reachable"

    # Server reachable, selected model present -> model_ready
    app._bridge._on_models_list({"provider": "llama_server", "models": ["qwen3.5:9b", "other:7b"]})
    ev2 = [e for e in posted if isinstance(e, ProviderStatusChangeEvent)][-1]
    assert ev2.provider == "llama_server"
    assert ev2.new_status == "model_ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("initial_size,target_size", [((80, 24), (120, 40)), ((120, 40), (80, 24))])
async def test_tui_resize_and_streaming_while_modal_holds_focus(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    initial_size: tuple[int, int],
    target_size: tuple[int, int],
) -> None:
    from src.core.inference.provider_manager import ProviderManager as _PM
    from tui.tui_src.ui.app import AgentApp
    from tui.tui_src.ui.bus import (
        ProviderStatusChangeEvent,
        StreamChunkEvent,
        TaskLifecycleEvent,
        TaskReceiptEvent,
    )
    from tui.tui_src.ui.components.task_receipt import TaskReceiptCard
    from tui.tui_src.ui.features.settings.screen import SettingsScreen

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setattr(_PM, "probe_providers", lambda self, providers=None: None)

    app = AgentApp(working_dir=tmp_path)
    async with app.run_test(size=initial_size) as pilot:
        await pilot.pause()
        # Provider status progression renders plain-text labels without relying on color.
        # TUI-25: the line is about the server in use; another one does not take its place.
        in_use = app._model_in_use()[0]
        for status, expected in (
            ("configured", "configured"),
            ("checking", "checking"),
            ("reachable", "reachable"),
            ("model_ready", "model ready"),
        ):
            app.post_message(ProviderStatusChangeEvent(provider=in_use, new_status=status, old_status=""))
            await pilot.pause()
            assert expected in str(app.query_one("#sb_provider", Static).render())

        # Open Settings modal via keyboard shortcut / action so modal holds focus
        modal = SettingsScreen(app._settings, working_dir=tmp_path)
        await app.push_screen(modal)
        await pilot.pause()
        assert app.screen is modal

        # Stream chunks + lifecycle update + terminal receipt while modal holds focus
        app.post_message(StreamChunkEvent(chunk="Inspecting calculator.py...\n", is_partial=True))
        app.post_message(
            TaskLifecycleEvent(
                phase="verifying",
                elapsed_ms=800.0,
                last_progress="edited calculator.py",
                action="Esc to cancel",
                run_seq=1,
            )
        )
        # Resize terminal live while streaming and while modal holds focus
        await pilot.resize_terminal(*target_size)
        await pilot.pause()
        assert app.screen is modal

        receipt = build_task_receipt(
            result={
                "ok": True,
                "status": "completed",
                "quality_report": {
                    "verification": "passed",
                    "checks": {"tests": "passed"},
                    "modified_file_count": 1,
                    "validation_debt": "clear",
                    "settlement": "commit_requested",
                },
            },
            final_state={"modified_files": ["calculator.py"]},
            task_id="resize-1",
            run_seq=1,
        )
        app.post_message(TaskReceiptEvent(receipt=receipt, run_seq=1))
        await pilot.pause()

        # Modal still owns focus; Escape dismisses ONLY the modal cleanly
        assert app.screen is modal
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is not modal

        # Main workspace shows intact status line & terminal receipt card
        status_text = str(app.query_one("#sb_task_status", Static).render())
        assert "Phase: verifying" in status_text
        cards = list(app.query(TaskReceiptCard))
        assert len(cards) == 1
        assert cards[0].receipt["outcome"] == "success"

"""Dedicated DP-13h lane. Run with pytest -s to retain the measurements."""
import asyncio
import json
import platform
import sys
import threading
from time import perf_counter

import pytest
import textual
from textual.events import Paste

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from tests.e2e.test_tui_stream_journeys import stream_server  # noqa: F401
from tests.e2e.test_tui_user_journeys import _wait_until, screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import StreamChunkEvent


def metrics(app):
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return dict(peak_rss_kib=peak // 1024 if sys.platform == "darwin" else peak,
                widgets=len(app.query("*")), workers=len(app.workers), threads=threading.active_count())


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource counters")
@pytest.mark.asyncio
@pytest.mark.timeout(360)
@pytest.mark.parametrize("stream_server", ["endurance"], indirect=True)
async def test_mounted_endurance(workspace, stream_server):  # noqa: F811
    _, endpoint, requests, _, _ = stream_server
    mounts, inputs, gaps = [], [], []
    chunks = []

    async def heartbeat():
        while True:
            start = perf_counter()
            await asyncio.sleep(.05)
            gaps.append(perf_counter() - start - .05)

    def observe(message):
        if isinstance(message, StreamChunkEvent):
            chunks.append(message.chunk)

    timer = asyncio.create_task(heartbeat())
    report = dict(platform=platform.platform(), python=platform.python_version(), textual=textual.__version__)
    try:
        for cycle in range(10):
            start = perf_counter()
            app = AgentApp(working_dir=workspace, trusted=True)
            orch = app._bridge._orchestrator
            orch.adapter = OpenAICompatibleAdapter(base_url=endpoint, default_model="local-chat")
            orch._provider_name = "openai_compat"
            async with app.run_test(size=(160, 50), message_hook=observe) as pilot:
                mounts.append(perf_counter() - start)
                area = app.query_one("#user_input")
                if cycle == 0:
                    report["before"] = metrics(app)
                    expected = []
                    for i in range(1, 101):
                        prompt = f"Explain item {i}"
                        start = perf_counter()
                        app.post_message(Paste(prompt))
                        assert await _wait_until(pilot, lambda: area.text == prompt, interval=.01, timeout=3)
                        inputs.append(perf_counter() - start)
                        await pilot.press("enter")
                        assert await _wait_until(pilot, lambda: not app.agent_running and
                                                 getattr(app, "_latest_receipt", {}).get("run_seq") == i, timeout=10)
                        reply = " ".join(f"π{i:03}.{part}" for part in range(10))
                        expected.extend([("user", prompt), ("assistant", reply)])
                        assert app._bridge.history == expected
                        await _wait_until(pilot, lambda: screen_text(app).count(f"π{i:03}.9") == 1, timeout=6)
                        if i % 5 == 0:
                            await pilot.resize_terminal(80, 24)
                            await pilot.resize_terminal(160, 50)
                    assert len(requests) == 100
                    assert "".join(chunks).split() == [f"π{i:03}.{j}" for i in range(1, 101) for j in range(10)]
                    assert len(app.query_one("#chat_log").children) <= 200
                    report["after"] = metrics(app)
                else:
                    assert not app._bridge.history and area.has_focus
                await pilot.press("ctrl+q")
            assert not app.workers and not app._bridge._agent_running
            assert not any(t.is_alive() for t in app._bridge._thread_pool._threads)
    finally:
        timer.cancel()
        await asyncio.gather(timer, return_exceptions=True)
        report.update(chunks=len(chunks), turns=len(requests), mounts=len(mounts))
        for name, samples in (("mount", mounts), ("input", inputs), ("heartbeat_lag", gaps)):
            if samples:
                report[name + "_max_ms"] = round(max(samples) * 1000, 1)
        print(json.dumps(report))

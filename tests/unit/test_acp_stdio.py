"""APP-1: only the protocol reaches the app; a print, a started program and a closed app do no harm."""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

import pytest

acp = pytest.importorskip("acp")
from acp import schema  # noqa: E402
from acp.stdio import spawn_agent_process  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
_AGENT = f'''
import sys
sys.path.insert(0, {str(ROOT)!r})
from src.acp_server.stdio import protocol_streams, take_stdio
reads, writes = take_stdio()
import asyncio, subprocess, threading
import acp
from acp import schema

class Agent:
    def on_connect(self, conn):
        self.conn = conn
    async def initialize(self, protocol_version, **_):
        return schema.InitializeResponse(protocol_version=1, agent_capabilities=schema.AgentCapabilities())
    async def new_session(self, cwd, **_):
        return schema.NewSessionResponse(session_id="s1")
    async def prompt(self, session_id, prompt, **_):
        loop, self.stop = asyncio.get_running_loop(), threading.Event()
        def work():
            print("a print that nobody expected")
            subprocess.run([sys.executable, "-c", "print('a program'); import sys; sys.stdin.read()"], timeout=30)
            if prompt[0].text == "wait":
                return "cancelled" if self.stop.wait(30) else "end_turn"
            text = schema.TextContentBlock(type="text", text="öäü 漢 " + "x" * 200_000)
            chunk = schema.AgentMessageChunk(session_update="agent_message_chunk", content=text)
            asyncio.run_coroutine_threadsafe(self.conn.session_update(session_id=session_id, update=chunk), loop).result(30)
            return "end_turn"
        return schema.PromptResponse(stop_reason=await asyncio.to_thread(work))
    async def cancel(self, session_id, **_):
        self.stop.set()

async def main():
    gone = asyncio.Event()
    reader, writer = await protocol_streams(reads, writes, gone.set)
    serving = asyncio.create_task(acp.run_agent(Agent(), writer, reader))
    await gone.wait()
    serving.cancel()

asyncio.run(main())
'''


class _App:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def on_connect(self, conn: Any) -> None:
        pass

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        self.texts.append(update.content.text)


def _say(words: str) -> list[Any]:
    return [schema.TextContentBlock(type="text", text=words)]


@pytest.mark.asyncio
async def test_only_the_protocol_reaches_the_app(tmp_path: Path) -> None:
    program = tmp_path / "agent.py"
    program.write_text(_AGENT, encoding="utf-8")
    app = _App()
    async with asyncio.timeout(100):
        async with spawn_agent_process(app, sys.executable, str(program)) as (conn, process):
            assert (await conn.initialize(protocol_version=1)).protocol_version == 1
            await conn.new_session(cwd=str(tmp_path), mcp_servers=[])
            answer = await conn.prompt(session_id="s1", prompt=_say("hello"))
            assert answer.stop_reason == "end_turn"
            assert app.texts == ["öäü 漢 " + "x" * 200_000]
            waiting = asyncio.create_task(conn.prompt(session_id="s1", prompt=_say("wait")))
            await asyncio.sleep(1)
            asked = time.monotonic()
            await conn.cancel(session_id="s1")
            assert (await waiting).stop_reason == "cancelled" and time.monotonic() - asked < 20
        assert process.returncode == 0, "the app is closed: the agent ends by itself"

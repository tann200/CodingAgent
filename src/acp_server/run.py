"""``codingagent acp``: the agent speaks the protocol over the taken-over stdio.

``main()`` called ``take_stdio()`` before importing this module, so the protocol
owns file numbers 0 and 1 and every ``print`` lands on stderr (APP-1).
"""
from __future__ import annotations

import asyncio
import sys
from typing import BinaryIO, List, Optional, cast


def _parse_args(argv: List[str]) -> "tuple[Optional[str], Optional[bool]]":
    """``--workdir`` and ``--trusted``; nothing else tonight (N1)."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="codingagent acp",
        description="Run CodingAgent as an ACP agent over stdio (apps are its window).",
        allow_abbrev=False,
    )
    parser.add_argument("--workdir", metavar="DIR", default=None)
    parser.add_argument("--trusted", action="store_true", default=None)
    parser.add_argument("--untrusted", action="store_false", dest="trusted")
    args = parser.parse_args(argv)
    return args.workdir, args.trusted


def run_acp(reads: BinaryIO, writes: BinaryIO, argv: List[str]) -> int:
    """Serve the protocol until the app is gone. Returns the exit code."""
    workdir, trusted = _parse_args(argv)

    try:
        import acp  # noqa: F401
        from acp.interfaces import Agent
        from src.acp_server.agent import CodingAgentServer
        from src.acp_server.stdio import protocol_streams
    except ImportError:
        # Without the package: one sentence on stderr and exit code 2.
        sys.stderr.write('The ACP package is missing: pip install "codingagent[app]"\n')
        sys.stderr.flush()
        return 2

    # SEC-4 holds on this path too: name-based calls never come from the project.
    from src.tools.windows_programs import never_from_the_current_folder

    never_from_the_current_folder()

    server = CodingAgentServer(workdir=workdir, trusted=trusted)

    async def main() -> None:
        gone = asyncio.Event()

        def _gone() -> None:
            gone.set()
            server.app_gone()

        reader, writer = await protocol_streams(reads, writes, _gone)
        # CodingAgentServer implements the part of the Agent protocol N1 uses
        # (initialize, new_session, prompt, cancel); the cast bridges the
        # structural typing gap for the methods a client may not call.
        serving = asyncio.create_task(acp.run_agent(cast(Agent, server), writer, reader))
        await gone.wait()
        serving.cancel()

    asyncio.run(main())
    return 0

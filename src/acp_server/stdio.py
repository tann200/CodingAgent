"""The protocol gets stdin and stdout for itself; everything else that prints goes to stderr (APP-1)."""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from asyncio.streams import FlowControlMixin
from typing import Any, BinaryIO, Callable


def take_stdio() -> tuple[BinaryIO, BinaryIO]:
    """Call this before anything else is imported.  Afterwards file number 1 is stderr, so a ``print``,
    a library or a started program cannot write into the protocol; number 0 is empty for them."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.flush()
    reads, writes = os.dup(0), os.dup(1)
    if os.name == "nt":
        import msvcrt

        for number in (reads, writes):
            msvcrt.setmode(number, os.O_BINARY)  # type: ignore[attr-defined,unused-ignore]
    os.dup2(2, 1)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    return os.fdopen(reads, "rb", buffering=0), os.fdopen(writes, "wb", buffering=0)


class _Protocol(FlowControlMixin):
    def __init__(self) -> None:
        super().__init__()
        self._closed: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def connection_lost(self, exc: Exception | None) -> None:
        super().connection_lost(exc)
        if not self._closed.done():
            self._closed.set_result(None)

    def _get_close_waiter(self, stream: Any) -> asyncio.Future[None]:
        return self._closed


class _Out(asyncio.WriteTransport):
    def __init__(self, file: BinaryIO, protocol: _Protocol, gone: Callable[[], None]) -> None:
        super().__init__()
        self._file, self._protocol, self._gone, self._shut = file, protocol, gone, False

    def write(self, data: Any) -> None:
        if self._shut:
            return
        left = memoryview(bytes(data))
        try:
            while left:
                left = left[self._file.write(left) or 0:]
        except OSError:  # the app was closed
            self.close()
            self._gone()

    def is_closing(self) -> bool:
        return self._shut

    def close(self) -> None:
        if not self._shut:
            self._shut = True
            self._protocol.connection_lost(None)

    abort = close

    def can_write_eof(self) -> bool:
        return False


async def protocol_streams(
    reads: BinaryIO, writes: BinaryIO, gone: Callable[[], None] = lambda: None, limit: int = 50 * 1024 * 1024
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """The same code on every system.  *gone* is called when the app has closed its end."""
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=limit)

    def feed() -> None:
        try:
            while data := reads.read(65536):
                loop.call_soon_threadsafe(reader.feed_data, data)
        except OSError:
            pass
        try:
            loop.call_soon_threadsafe(reader.feed_eof)
            loop.call_soon_threadsafe(gone)
        except RuntimeError:
            pass  # the loop is closed already

    threading.Thread(target=feed, daemon=True, name="acp-stdin").start()
    protocol = _Protocol()
    return reader, asyncio.StreamWriter(_Out(writes, protocol, gone), protocol, None, loop)

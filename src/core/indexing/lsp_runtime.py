"""Process-owned asyncio loop for tool RPCs that outlive a single tool call."""

import asyncio
import atexit
import threading
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")
_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None
_thread: threading.Thread | None = None


def _run(loop: asyncio.AbstractEventLoop) -> None:
    asyncio.set_event_loop(loop)
    try:
        loop.run_forever()
    finally:
        loop.close()


async def run_rpc(coro: Coroutine[Any, Any, T]) -> T:
    global _loop, _thread
    with _lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            _thread = threading.Thread(target=_run, args=(_loop,), name="lsp-rpc", daemon=True)
            _thread.start()
            atexit.register(_stop)
        loop = _loop
    if loop is asyncio.get_running_loop():
        return await coro
    return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, loop))


def _stop() -> None:
    from src.core.indexing.lsp_manager import shutdown_runtime_clients

    if _loop is not None and _thread is not None and _thread.is_alive():
        try:
            asyncio.run_coroutine_threadsafe(shutdown_runtime_clients(), _loop).result(timeout=5)
        finally:
            _loop.call_soon_threadsafe(_loop.stop)
            _thread.join(timeout=2)

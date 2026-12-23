"""
approval_gate.py — Non-polling asyncio-based interactive approval gate (S7-B).

Upgraded from ``threading.Event`` to ``asyncio.Event`` so that permission gates
do **not** block the event loop thread.  The previous implementation used
``threading.Event.wait(timeout=120)`` which kept the executor thread alive but
idle, wasting resources when many concurrent permission requests were pending.

Design
------
``AsyncGate`` is a thin wrapper around ``asyncio.Event`` that remembers the
event loop on which it was created.  It exposes two wait methods:

* ``await gate.wait_async(timeout)`` — use from async code that is already
  running inside the same event loop (e.g. orchestrator coroutines).
* ``gate.wait(timeout)`` — use from synchronous code on a ThreadPoolExecutor
  thread (e.g. inside ``bash()`` in file_tools.py, which runs via
  ``asyncio.run()`` in a worker thread).  This method submits a coroutine to
  the gate's loop via ``asyncio.run_coroutine_threadsafe`` and blocks the
  *calling thread* while keeping the event loop free to process other tasks.

Resolving a gate (``resolve_bash_gate``, ``resolve_tool_gate``) uses
``loop.call_soon_threadsafe(event.set)`` so it is safe to call from any thread
or asyncio task.  Resolutions only affect gates that were explicitly registered
first; a forged or stale event for an unknown ID cannot pre-approve a future
gate.

Backwards-compatible public API
--------------------------------
    register_bash_gate(tool_id, session_id=None, action_digest="") -> AsyncGate
    resolve_bash_gate(tool_id, approved, session_id=None, action_digest="")
    register_tool_gate(tool_id, session_id=None, action_digest="") -> AsyncGate
    resolve_tool_gate(tool_id, approved, session_id=None, action_digest="")
    is_bash_denied(tool_id, session_id=None, action_digest="") -> bool
    is_tool_denied(tool_id, session_id=None, action_digest="") -> bool

``AsyncGate`` also implements a ``wait(timeout)`` method that behaves like the
old ``threading.Event.wait(timeout)`` so existing callers need no changes
(they just call ``gate.wait(120.0)`` as before).

Internal state
--------------
    Stored in ``_bash_registry`` and ``_tool_registry`` (``_GateRegistry`` instances).
    Use the public API functions (``is_bash_denied``, ``is_tool_denied``, etc.) instead of
    accessing internal state directly.

    Gates are bound to the session that registered them (via the ``session_id``
    ContextVar).  A resolution event must carry the same ``session_id``; an
    unbound event cannot resolve a bound gate.  This prevents a forged or stale
    approval from another session in a shared deployment from releasing a gate
    it does not own.

    Gates may additionally be bound to a canonical action digest.  When a gate
    has a digest, resolution events and denial lookups must carry exactly that
    digest; an approval for a different action cannot release the gate.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# Propagated by dispatch's copied context, including to Tier-3 Bash gates.
# The event identifies the owner even across task changes and fences late
# registrations under the same registry lock used to drain pending gates.
@dataclass(frozen=True)
class _GateScope:
    owner: threading.Event
    session_id: str
    cancellation: threading.Event | None


_owner: ContextVar[_GateScope | None] = ContextVar("gate_owner", default=None)


def current_shutdown_event() -> threading.Event | None:
    scope = _owner.get()
    return scope.owner if scope is not None else None


# ---------------------------------------------------------------------------
# Approved-bash action channel (interactive Allow → tool dispatch)
# ---------------------------------------------------------------------------
# Digest-bound record of the exact bash commands the user explicitly approved
# via an interactive permission gate during the CURRENT pipeline frame.
#
# Lifecycle (leak-proof by construction):
#   1. ``_run_permission_gate`` clears this channel at the top of every call,
#      so a value recorded by an earlier gate can never survive into a later
#      dispatch in the same context.
#   2. The channel is written ONLY when this call's interactive gate resolves
#      Allow for a ``bash`` tool call (never for tool-level/broad approvals,
#      autonomous exact-command skips, or permissions.json ALLOW rules).
#   3. ``dispatch._dispatch_tool_call`` runs inside ``copy_context()`` taken
#      after the gate resolves, so the tool worker sees the value; parallel
#      tool threads have independent contexts.
#
# Consumers (e.g. the Gate 3 inline-code-exec relaxation in
# ``src.tools._bash_safety``) recompute the command digest with the shared
# ``compute_bash_action_digest`` and match against this set. Fail-closed:
# any unexpected error is treated as "not approved".
_approved_bash_digests: ContextVar[frozenset[str]] = ContextVar(
    "approved_bash_digests", default=frozenset()
)


def clear_approved_bash_digests() -> None:
    """Wipe the approved-bash channel for the current context."""
    _approved_bash_digests.set(frozenset())


def record_approved_bash_digest(digest: str) -> None:
    """Add *digest* to the current context's approved-bash set."""
    if not digest:
        return
    current = _approved_bash_digests.get()
    if digest not in current:
        _approved_bash_digests.set(current | {digest})


def is_bash_digest_approved(digest: str) -> bool:
    """Return whether *digest* was explicitly approved in this context.

    Fail-closed: an empty digest or any unexpected error yields False.
    """
    if not digest:
        return False
    try:
        return digest in _approved_bash_digests.get()
    except Exception:
        return False


@contextmanager
def gate_scope(orch: Any) -> Iterator[None]:
    from src.core.orchestration.event_bus import reset_session_id, set_session_id

    sid = str(getattr(orch, "_current_task_id", None) or getattr(orch, "session_id", None) or "")
    owner = getattr(orch, "_gate_closed", None)
    if owner is None:
        owner = vars(orch).setdefault("_gate_closed", threading.Event())
    session_token = set_session_id(sid or None)
    token = _owner.set(_GateScope(owner, sid, getattr(orch, "cancel_event", None)))
    try:
        yield
    finally:
        _owner.reset(token)
        reset_session_id(session_token)


# ---------------------------------------------------------------------------
# _GateRegistry — shared registry for bash and tool gates
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _GateBinding:
    """Identity recorded when a gate is registered."""

    session_id: str = ""
    action_digest: str = ""
    owner: threading.Event | None = None


class _GateRegistry:
    """Thread-safe registry for a single gate type (bash or tool)."""

    def __init__(self) -> None:
        self._pending: dict[str, tuple["AsyncGate", _GateBinding]] = {}
        self._denied: dict[str, _GateBinding] = {}
        self._lock = threading.Lock()

    def is_pending(self, tool_id: str) -> bool:
        with self._lock:
            return tool_id in self._pending

    def binding(self, tool_id: str) -> Optional[_GateBinding]:
        """Return the immutable identity a pending gate was registered with."""
        with self._lock:
            record = self._pending.get(tool_id)
            return record[1] if record is not None else None

    def register(
        self, tool_id: str, session_id: str = "", action_digest: str = ""
    ) -> "AsyncGate":
        gate = AsyncGate(loop=_get_running_loop())
        scope = _owner.get()
        owner = None
        if scope is not None:
            owner = scope.owner
            if not scope.session_id or scope.session_id != session_id:
                raise RuntimeError("Missing or inconsistent approval owner")
        binding = _GateBinding(str(session_id or ""), str(action_digest or ""), owner)
        with self._lock:
            if owner is not None and owner.is_set():
                raise RuntimeError("Approval owner closed")
            if scope and scope.cancellation is not None and scope.cancellation.is_set() is True:
                raise RuntimeError("Approval turn cancelled")
            if tool_id in self._pending:
                raise RuntimeError("Duplicate pending approval ID")
            self._pending[tool_id] = (gate, binding)
        return gate

    @staticmethod
    def _matches(
        binding: _GateBinding, session_id: str, action_digest: str
    ) -> bool:
        # A session-bound gate requires the exact same session_id; an empty or
        # foreign session cannot release a bound gate, and a foreign session
        # cannot claim an unbound gate.
        if binding.session_id != session_id:
            return False
        # A digest-bound gate is stricter: the exact action digest is required.
        # Omitting it must not silently approve a different action.
        if binding.action_digest and binding.action_digest != action_digest:
            return False
        return True

    def resolve(
        self,
        tool_id: str,
        approved: bool,
        session_id: str = "",
        action_digest: str = "",
    ) -> bool:
        """Resolve a registered gate; return ``True`` only when one was pending."""
        with self._lock:
            record = self._pending.get(tool_id)
            if record is None:
                return False
            gate, binding = record
            if not self._matches(binding, session_id, action_digest):
                return False
            self._pending.pop(tool_id, None)
            if not approved:
                self._denied[tool_id] = binding
            gate.set()
            return True

    def is_denied(
        self, tool_id: str, session_id: str = "", action_digest: str = ""
    ) -> bool:
        with self._lock:
            binding = self._denied.get(tool_id)
            return binding is not None and self._matches(
                binding, session_id, action_digest
            )

    def discard_denied(self, tool_id: str) -> None:
        with self._lock:
            self._denied.pop(tool_id, None)

    def clear(self) -> None:
        with self._lock:
            self._pending.clear()
            self._denied.clear()

    def deny_all_pending(self) -> int:
        """Fail-closed deny and unblock every currently pending gate."""
        with self._lock:
            items = list(self._pending.items())
            self._pending.clear()
            for tool_id, (gate, binding) in items:
                self._denied[tool_id] = binding
                gate.set()
            return len(items)

    def deny_all_for_session(self, session_id: str) -> int:
        """Match one exact session; an empty ID matches unbound requests only."""
        return self.deny_matching(lambda binding: binding.session_id == session_id)

    def deny_matching(self, matches: Callable[[_GateBinding], bool]) -> int:
        with self._lock:
            targets = [
                (tool_id, gate, binding)
                for tool_id, (gate, binding) in self._pending.items()
                if matches(binding)
            ]
            for tool_id, gate, binding in targets:
                self._pending.pop(tool_id, None)
                self._denied[tool_id] = binding
                gate.set()
            return len(targets)


_bash_registry = _GateRegistry()
_tool_registry = _GateRegistry()


def close_gate_owner(owner: threading.Event) -> None:
    owner.set()
    cancel_owner_gates(owner)


def cancel_owner_gates(owner: threading.Event) -> None:
    """Unblock only this orchestrator after its cancellation fence is set."""
    for registry in (_bash_registry, _tool_registry):
        registry.deny_matching(lambda binding: binding.owner is owner)

# Public-facing API functions below — use them instead of accessing aliases directly.

# Cache the optional event-bus helper at module level (avoids deferred imports on
# every wait_async call).  Set to None when unavailable (circular import risk).

_run_with_correlation: Optional[Callable[..., Any]] = None
try:
    from src.core.orchestration.event_bus import run_with_correlation as _run_with_correlation  # noqa: E501
except ImportError:
    pass

def reset_approval_gate() -> None:
    """Reset all approval-gate internal state. Useful for tests."""
    _bash_registry.clear()
    _tool_registry.clear()


def cancel_all_pending_gates() -> int:
    """Process-wide denial. Individual app shutdown must use close_gate_owner."""
    return _bash_registry.deny_all_pending() + _tool_registry.deny_all_pending()


def cancel_pending_gates_for_session(session_id: str) -> int:
    """Fail-closed deny and unblock all pending gates for *session_id* only.

    Gates owned by other sessions remain pending.  This is the per-session
    counterpart of :func:`cancel_all_pending_gates`.
    """
    return (
        _bash_registry.deny_all_for_session(session_id)
        + _tool_registry.deny_all_for_session(session_id)
    )


def is_bash_pending(tool_id: str) -> bool:
    """Return True if a bash gate is currently pending for *tool_id*."""
    return _bash_registry.is_pending(tool_id)


def is_tool_pending(tool_id: str) -> bool:
    """Return True if a tool permission gate is currently pending for *tool_id*."""
    return _tool_registry.is_pending(tool_id)


# ---------------------------------------------------------------------------
# AsyncGate
# ---------------------------------------------------------------------------


class AsyncGate:
    """Non-polling permission gate backed by ``asyncio.Event``.

    Created on whichever thread/coroutine calls ``register_*_gate()``.
    The loop is captured at construction time; all subsequent operations
    are loop-safe.

    Parameters
    ----------
    loop:
        The running asyncio event loop.  If ``None``, the gate falls back
        to a ``threading.Event`` for environments that do not have a running
        loop (e.g. synchronous unit tests).
    """

    def __init__(self, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        self._loop: Optional[asyncio.AbstractEventLoop] = loop
        if loop is not None:
            self._async_event: asyncio.Event = asyncio.Event()
            self._sync_event = None
        else:
            import threading

            self._async_event = None  # type: ignore[assignment]
            self._sync_event = threading.Event()

    # ------------------------------------------------------------------
    # Async API
    # ------------------------------------------------------------------

    async def wait_async(self, timeout: float = 120.0) -> bool:  # noqa: ASYNC109 -- public gate API takes an explicit wait timeout
        """Await the gate, respecting *timeout* seconds.

        Returns ``True`` if signalled in time, ``False`` on timeout.
        """
        if self._async_event is None:
            # Fallback: sync event wrapped in thread executor
            import asyncio as _asyncio

            loop = _asyncio.get_running_loop()

            ev = self._sync_event
            if ev is None:
                raise RuntimeError("ApprovalGate._sync_event is None in fallback path")

            try:
                # Prefer the central helper which copies the current context
                # and runs the callable in the executor so ContextVars
                # (eg. correlation id) propagate into the worker thread.
                #
                # Import is deferred (circular import risk) but done *once*
                # and cached so the hot path never re-imports.
                if _run_with_correlation is not None:
                    _wait_coro = _run_with_correlation(loop, None, lambda: ev.wait(timeout))
                else:
                    _wait_coro = loop.run_in_executor(None, ev.wait, timeout)
                await _asyncio.wait_for(
                    _wait_coro,
                    timeout=timeout + 1,
                )
                return ev.is_set()
            except _asyncio.TimeoutError:
                return False
        try:
            await asyncio.wait_for(self._async_event.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            logger.debug("AsyncGate: timed out after %.1fs", timeout)
            return False

    # ------------------------------------------------------------------
    # Sync API (for ThreadPoolExecutor threads)
    # ------------------------------------------------------------------

    def wait(self, timeout: float = 120.0) -> bool:
        """Block the *calling thread* until the gate is set or *timeout* elapses.

        Safe to call from any thread.  If the gate has an asyncio event loop,
        submits a coroutine via ``run_coroutine_threadsafe`` so the event loop
        itself is never blocked.  If no loop is available, falls back to a
        plain ``threading.Event.wait()``.

        Returns ``True`` if signalled in time, ``False`` on timeout.
        """
        # Case 1: no loop — plain threading.Event fallback (tests / sync code)
        if self._loop is None or self._async_event is None:
            if self._sync_event is not None:
                return self._sync_event.wait(timeout=timeout)
            # BUG-FIX #6: return explicit False
            return False

        # Case 2: loop exists — submit wait coroutine and block this thread
        import concurrent.futures as _cf

        fut = asyncio.run_coroutine_threadsafe(
            asyncio.wait_for(self._async_event.wait(), timeout=timeout),
            self._loop,
        )
        try:
            fut.result(timeout=timeout + 5)
            return True
        except (asyncio.TimeoutError, _cf.TimeoutError):
            return False
        except Exception as exc:
            logger.debug("AsyncGate.wait: error: %s", exc)
            return False

    def set(self) -> None:
        """Signal the gate (resolves any waiting coroutine or thread).

        Thread-safe: uses ``call_soon_threadsafe`` when a loop is available.
        """
        if self._loop is not None and self._async_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._async_event.set)
            except RuntimeError:
                # Loop may have been closed (e.g. during shutdown)
                pass
        elif self._sync_event is not None:
            self._sync_event.set()

    def is_set(self) -> bool:
        if self._async_event is not None:
            return self._async_event.is_set()
        if self._sync_event is not None:
            return self._sync_event.is_set()
        return False


# ---------------------------------------------------------------------------
# Helper: get current loop or None
# ---------------------------------------------------------------------------


def _get_running_loop() -> Optional[asyncio.AbstractEventLoop]:
    """Return the running event loop, or None if not in an async context."""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _current_session_id() -> str:
    """Prefer the session captured before dispatch to a tool worker."""
    scope = _owner.get()
    if scope is not None:
        return scope.session_id
    try:
        from src.core.orchestration.event_bus import get_session_id

        return str(get_session_id() or "")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Bash gate
# ---------------------------------------------------------------------------


def register_bash_gate(
    tool_id: str,
    session_id: Optional[str] = None,
    action_digest: str = "",
) -> AsyncGate:
    """Register a pending bash approval request; return the AsyncGate to wait on."""
    return _bash_registry.register(
        tool_id,
        session_id if session_id is not None else _current_session_id(),
        action_digest,
    )


def resolve_bash_gate(
    tool_id: str,
    approved: bool,
    session_id: Optional[str] = None,
    action_digest: str = "",
) -> bool:
    """Resolve a pending bash gate; return ``True`` only if it was registered."""
    return _bash_registry.resolve(
        tool_id,
        approved,
        session_id if session_id is not None else _current_session_id(),
        action_digest,
    )


def is_bash_denied(
    tool_id: str,
    session_id: Optional[str] = None,
    action_digest: str = "",
) -> bool:
    """Return True if *tool_id* was denied for this session and action."""
    return _bash_registry.is_denied(
        tool_id,
        session_id if session_id is not None else _current_session_id(),
        action_digest,
    )


def discard_bash_denied(tool_id: str) -> None:
    """Remove *tool_id* from the bash denied set (no-op if not present)."""
    _bash_registry.discard_denied(tool_id)


# ---------------------------------------------------------------------------
# Tool gate
# ---------------------------------------------------------------------------


def register_tool_gate(
    tool_id: str,
    session_id: Optional[str] = None,
    action_digest: str = "",
) -> AsyncGate:
    """Register a pending tool permission request; return the AsyncGate to wait on."""
    return _tool_registry.register(
        tool_id,
        session_id if session_id is not None else _current_session_id(),
        action_digest,
    )


def resolve_tool_gate(
    tool_id: str,
    approved: bool,
    session_id: Optional[str] = None,
    action_digest: str = "",
) -> bool:
    """Resolve a pending tool gate; return ``True`` only if it was registered."""
    return _tool_registry.resolve(
        tool_id,
        approved,
        session_id if session_id is not None else _current_session_id(),
        action_digest,
    )


def is_tool_denied(
    tool_id: str,
    session_id: Optional[str] = None,
    action_digest: str = "",
) -> bool:
    """Return True if *tool_id* was denied for this session and action."""
    return _tool_registry.is_denied(
        tool_id,
        session_id if session_id is not None else _current_session_id(),
        action_digest,
    )


def discard_tool_denied(tool_id: str) -> None:
    """Remove *tool_id* from the denied set (no-op if not present)."""
    _tool_registry.discard_denied(tool_id)

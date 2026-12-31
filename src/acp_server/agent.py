"""CodingAgent as an ACP agent: apps and editors are its window (APP-1, N1).

One window, one project, one orchestrator. The protocol owns stdin and stdout
(``stdio.py`` took them over), so there is no ``print`` in this file — every
answer goes out as a protocol update, and the one log line goes to stderr.
"""
from __future__ import annotations

import asyncio
import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Optional

# The short answer in words for blocks this window cannot read (no error).
_UNREADABLE = (
    "I cannot read that here yet: this window carries text only. "
    "Images, audio and attached files are not part of it."
)


def _validated_folder(cwd: Any) -> str:
    """The session folder: an absolute path of a folder that exists."""
    from acp import RequestError

    if not isinstance(cwd, str) or not cwd.strip() or not os.path.isabs(cwd):
        raise RequestError(-32602, "The session folder must be an absolute path of a folder.")
    path = Path(cwd)
    if not path.is_dir():
        raise RequestError(-32602, f"The session folder does not exist: {cwd}")
    return str(path)


def _safe_exception_text(exc: BaseException) -> str:
    """The exception in words with secrets removed (the headless pattern)."""
    try:
        from src.core.security.redaction import redact_secrets

        return redact_secrets(f"{type(exc).__name__}: {exc}")
    except Exception:
        return f"{type(exc).__name__} (details redacted)"


# The session modes (N2 item 4): build is the default, plan is the terminal's
# planning role, turbo answers nothing any more.
_MODES = (
    ("build", "Build", "Works on the project; asks before the risky things."),
    ("plan", "Plan", "Reads and plans; the changes wait for a yes."),
    ("turbo", "Turbo", "Runs without asking; nothing is a question."),
)

def _modes_state(current: str = "build") -> Any:
    """The modes a session offers, and the one it is in."""
    from acp import schema

    return schema.SessionModeState(
        current_mode_id=current,
        available_modes=[
            schema.SessionMode(id=mid, name=name, description=description)
            for mid, name, description in _MODES
        ],
    )


class CodingAgentServer:
    """The agent side of the protocol: ``initialize``, ``new_session``,
    ``set_session_mode``, ``prompt``, ``cancel`` and ``on_connect``, all taking
    ``**_`` because fields are added later."""

    def __init__(self, workdir: Optional[str] = None, trusted: Optional[bool] = None) -> None:
        self._workdir = workdir
        self._trusted = trusted
        self._conn: Any = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._orchestrator: Any = None
        self._session_id: Optional[str] = None
        self._session_dir: Optional[str] = None
        self._cancel = threading.Event()
        self._app_gone = False
        self._running = False
        self._lock = threading.Lock()
        self._chunk_handler: Optional[Callable[[Any], None]] = None
        self._goes_on_handler: Callable[[Any], None] = lambda _payload: None
        self._msg_redactor: Any = None
        self._thought_redactor: Any = None
        self._pending: list[Any] = []
        # N2: tool calls and approvals.
        self._tool_handlers: list[tuple[str, Callable[[Any], None]]] = []
        self._tool_calls: dict[str, dict] = {}
        self._mode = "build"  # build | plan | turbo (the session mode)
        self._trust_asked = False  # the untrusted-folder question is asked once

    # -- the connection ----------------------------------------------------
    def on_connect(self, conn: Any, **_: Any) -> None:
        self._conn = conn

    async def initialize(self, protocol_version: Any = None, **_: Any) -> Any:
        from acp import schema

        from src.cli._helpers import cli_version

        self._loop = asyncio.get_running_loop()
        # Announce what works: text prompts, and the sessions of D5 — a saved
        # session can be listed and loaded, as the terminal's are.
        return schema.InitializeResponse(
            protocol_version=1,
            agent_capabilities=schema.AgentCapabilities(
                load_session=True,
                session_capabilities=schema.SessionCapabilities(
                    list=schema.SessionListCapabilities()
                ),
            ),
            agent_info=schema.Implementation(
                name="codingagent",
                title="CodingAgent",
                version=cli_version(),
            ),
        )

    # -- sessions ------------------------------------------------------------
    async def new_session(self, cwd: Any, mcp_servers: Optional[list] = None, **_: Any) -> Any:
        from acp import schema

        from src.core.orchestration.orchestrator import Orchestrator
        from src.core.session_snapshot import make_session_id

        if mcp_servers:
            # They are programs, and nobody was asked. One line in the log on stderr.
            sys.stderr.write(
                f"[acp] {len(mcp_servers)} mcp server(s) in the request are not started: "
                "they are programs, and nobody was asked.\n"
            )
            sys.stderr.flush()

        # A session that names no folder works on the --workdir folder.
        if cwd is None:
            cwd = self._workdir
        folder = _validated_folder(cwd)
        resolved = str(Path(folder).resolve())

        # Before anything of the folder counts, also its settings.
        self._one_project(resolved)

        # D5 item 1: the ACP window reads the project settings too — the acp
        # branch of main.py returns before the CP-13 / CP-8 block ever runs.
        from src.core.orchestration.project_settings import apply_project_settings

        try:
            apply_project_settings(folder, trusted=self._trusted)
        except Exception:
            pass

        old: Any = None
        if self._running and self._session_dir == resolved:
            await self._stop_the_run()
        with self._lock:
            self._one_project(resolved)
            old = self._orchestrator
            self._orchestrator = None
            self._session_id = None
            self._session_dir = resolved

        if old is not None:
            # A second session in the same folder: close the first.
            try:
                old.close()
            except Exception:
                pass

        # The new session starts clean (N2 item 4): no approvals, no turbo,
        # build mode, no remembered tool calls.
        from src.tools import session_approvals

        session_approvals.forget()
        with self._lock:
            self._mode = "build"
            self._tool_calls.clear()

        orchestrator = Orchestrator(
            working_dir=folder,
            trusted=self._trusted,
            answers_possible=True,
            defer_provider_probe=True,
        )
        session_id = make_session_id()
        orchestrator._current_task_id = session_id
        with self._lock:
            self._orchestrator = orchestrator
            self._session_id = session_id
        return schema.NewSessionResponse(session_id=session_id, modes=_modes_state())

    def _one_project(self, resolved: str) -> None:
        """A window stays with its folder: a yes to it is no yes to another one."""
        from acp import RequestError

        if self._session_dir is not None and self._session_dir != resolved:
            raise RequestError(-32602, "One CodingAgent works on one project. Start another one for this folder.")

    async def _stop_the_run(self) -> None:
        """A new session while the old one works: stop it first, or two runs change one project."""
        from acp import RequestError

        self._interrupt()
        for _ in range(100):
            if not self._running:
                return
            await asyncio.sleep(0.1)
        raise RequestError(-32602, "The run before is still stopping. Try again in a moment.")

    async def set_session_mode(self, session_id: Any = None, mode_id: Any = None, **_: Any) -> Any:
        """Switch the session mode (N2 item 4).

        ``plan`` is the terminal's planning switch: the next run uses the
        planning role, as ``action_toggle_plan_mode`` does.  ``turbo`` answers
        nothing any more, through ``session_approvals.set_turbo``.
        """
        from acp import RequestError, schema

        if self._orchestrator is None or session_id != self._session_id:
            raise RequestError(-32602, "No such session. Start one with new_session.")
        mode = str(mode_id or "")
        if mode not in ("build", "plan", "turbo"):
            raise RequestError(
                -32602, f"No such mode: {mode_id!r}. The modes are build, plan and turbo."
            )
        self._mode = mode
        from src.tools import session_approvals

        session_approvals.set_turbo(mode == "turbo")
        return schema.SetSessionModeResponse()

    # -- the saved sessions of D5 ---------------------------------------------
    def _folder_for(self, cwd: Any) -> str:
        """The project folder of a list/load request: *cwd*, or the window's folder."""
        from acp import RequestError

        if cwd is None:
            cwd = self._session_dir or self._workdir
        if cwd is None:
            raise RequestError(-32602, "Name the session folder.")
        return _validated_folder(cwd)

    async def list_sessions(self, cwd: Any = None, cursor: Any = None, **_: Any) -> Any:
        """This project's saved sessions, newest first, 50 at a time (D5 item 3).

        A private run lists nothing; the cursor is a number as text.
        """
        from acp import schema

        from src.acp_server import sessions

        folder = self._folder_for(cwd)
        page, next_cursor = sessions.list_project_sessions(folder, cursor)
        return schema.ListSessionsResponse(sessions=page, next_cursor=next_cursor)

    async def load_session(self, cwd: Any = None, session_id: Any = None, **_: Any) -> Any:
        """Take up a saved session and send its conversation out (D5 item 4).

        The terminal's ``saved_messages`` rules: the same folder, a valid id —
        checked before any path is built from it — and not while a run works.
        The messages go into the engine, then out to the app with secrets
        removed: the words of the user and the answers, never a tool result.
        The session starts without approvals, in build mode, also loaded (5).
        """
        from acp import schema

        from src.acp_server import sessions

        folder = self._folder_for(cwd)
        safe_id = sessions.validate_id(session_id)
        projection = sessions.saved_projection(safe_id)
        sessions.check_saved_folder(projection, folder)  # the sentence that is there already
        self._one_project(str(Path(folder).resolve()))
        if self._running:
            await self._stop_the_run()
        orchestrator = self._ensure_folder_orchestrator(folder)
        messages = sessions.load_messages(orchestrator, safe_id, projection)
        sessions.hydrate(orchestrator, safe_id, messages)

        from src.tools import session_approvals

        session_approvals.forget()
        with self._lock:
            self._mode = "build"
            self._session_id = safe_id
            self._tool_calls.clear()

        sessions.emit_conversation(self, safe_id, messages)
        await self._drain_pending()  # the whole conversation goes out before the answer
        return schema.LoadSessionResponse(modes=_modes_state("build"))

    def _ensure_folder_orchestrator(self, folder: str) -> Any:
        """The orchestrator of *folder*, made when the window has none there."""
        resolved = str(Path(folder).resolve())
        with self._lock:
            if self._orchestrator is not None and self._session_dir == resolved:
                return self._orchestrator
        from src.core.orchestration.orchestrator import Orchestrator

        from src.core.orchestration.project_settings import apply_project_settings

        try:
            apply_project_settings(folder, trusted=self._trusted)
        except Exception:
            pass
        old = self._orchestrator
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        orchestrator = Orchestrator(
            working_dir=folder,
            trusted=self._trusted,
            answers_possible=True,
            defer_provider_probe=True,
        )
        with self._lock:
            self._orchestrator = orchestrator
            self._session_dir = resolved
        return orchestrator

    # -- the run -------------------------------------------------------------
    async def prompt(self, session_id: Any, prompt: Any = None, **_: Any) -> Any:
        from acp import RequestError

        if self._orchestrator is None or session_id != self._session_id:
            raise RequestError(-32602, "No such session. Start one with new_session.")
        with self._lock:
            if self._running:
                # Two prompts at once: the second gets an error, the first goes on.
                raise RequestError(
                    -32602,
                    "Another prompt is already running; wait for it or stop it.",
                )
            self._running = True
            self._cancel.clear()  # here, and not later: a stop during the first question counts
        try:
            return await self._run_prompt(str(session_id), list(prompt or []))
        finally:
            self._running = False
            # D5 item 2: after each run the session is saved as the terminal
            # does it, named from the first words of the first prompt, so the
            # terminal's /sessions and `codingagent session list` show it.
            try:
                from src.acp_server import sessions

                sessions.save_after_run(self)
            except Exception:
                pass

    async def _run_prompt(self, session_id: str, blocks: list) -> Any:
        try:
            return await self._run_prompt_inner(session_id, blocks)
        finally:
            await self._drain_pending()

    async def _run_prompt_inner(self, session_id: str, blocks: list) -> Any:
        from acp import schema
        from src.acp_server import questions, tool_events, usage
        from src.core.security.redaction import redact_secrets

        # N2 item 5: an untrusted folder is asked once, on the first prompt.
        from src.core.orchestration.deferred_init import is_trusted

        if self._trusted is None and not is_trusted(self._orchestrator) and not self._trust_asked:
            self._trust_asked = True
            await tool_events.ask_trust(self)
            if self._cancel.is_set():
                return schema.PromptResponse(stop_reason="cancelled")

        texts: list[str] = []
        others: list[str] = []
        for block in blocks:
            kind = str(getattr(block, "type", "") or "")
            if kind == "text":
                piece = str(getattr(block, "text", "") or "")
                if piece:
                    texts.append(piece)
            elif kind:
                others.append(kind)
        task = "\n".join(texts)

        if others:
            # Other kinds of blocks get a short answer in words, no error.
            self._emit(session_id, self._message(redact_secrets(_UNREADABLE)))

        if not task.strip():
            return schema.PromptResponse(stop_reason="end_turn")

        orchestrator = self._orchestrator
        msg_mgr = getattr(orchestrator, "msg_mgr", None) or getattr(
            orchestrator, "message_manager", None
        )
        if msg_mgr is not None:
            # As the terminal window does (BridgeAgentMixin._run_agent): append
            # the user message, then read the list back.
            msg_mgr.append("user", task)
            messages = list(getattr(msg_mgr, "messages", []))
        else:
            messages = [{"role": "user", "content": task}]

        self._stream_setup(session_id)
        tool_events.setup_tool_events(self, session_id)
        # N7: the question bridge and the usage bridge ride the run's
        # subscription list; teardown_tool_events unsubscribes them all.
        questions.setup_questions(self)
        usage.setup_usage(self)
        orchestrator.stream_responses = "auto"
        result: Any = None
        error_text: Optional[str] = None
        try:
            result = await asyncio.to_thread(self._run_blocking, messages)
        except Exception as exc:
            # An exception in the run becomes a message and end_turn; the
            # program goes on.
            error_text = _safe_exception_text(exc)
        finally:
            self._stream_teardown()
            tool_events.teardown_tool_events(self)
            self._flush_streams(session_id)

        if error_text is not None:
            self._emit(session_id, self._message(f"\n\nError: {error_text}"))
            return schema.PromptResponse(stop_reason="end_turn")

        # When nothing was streamed, send the final text once. Never both.
        if self._msg_redactor is None or not self._msg_redactor.had_output:
            final = (
                str(result.get("assistant_message", "") or "")
                if isinstance(result, dict)
                else ""
            )
            if final.strip():
                self._emit(session_id, self._message(redact_secrets(final)))

        # N7 item 2: the receipt as short text after the answer, in the words
        # of the terminal, and the same data in the response's _meta — no
        # secrets, no absolute paths outside the project.  The text is the
        # scrubbed data's own wording, so the two can never disagree.
        receipt_meta: Optional[dict] = None
        receipt = result.get("receipt") if isinstance(result, dict) else None
        if isinstance(receipt, dict):
            from src.acp_server import receipt as receipt_module

            receipt_meta = receipt_module.receipt_data(receipt, self._session_dir or "")
            receipt_wording = receipt_module.receipt_text(receipt_meta)
            if receipt_wording.strip():
                # A paragraph of its own; two spaces keep the lines apart in Markdown.
                self._emit(session_id, self._message("\n\n" + receipt_wording.replace("\n", "  \n")))

        cancelled = self._cancel.is_set() or (
            isinstance(result, dict)
            and bool(result.get("cancelled"))
        ) or (
            isinstance(result, dict) and result.get("status") == "cancelled"
        )
        meta = {"codingagent/receipt": receipt_meta} if receipt_meta else {}
        return schema.PromptResponse(
            stop_reason="cancelled" if cancelled else "end_turn",
            **({"_meta": meta} if meta else {}),
        )

    def _run_blocking(self, messages: list) -> Any:
        from src.core.orchestration.event_bus import set_active_event_bus

        orchestrator = self._orchestrator
        if orchestrator is None:
            return {}
        # The run publishes on this orchestrator's bus, as the terminal window
        # does; the context copy of this thread keeps it scoped to this run.
        set_active_event_bus(orchestrator.event_bus)
        # N2 item 4: plan mode is the terminal's planning role — the next run
        # uses the planning prompt, exactly as the Shift+Tab switch does.
        prompt_name = "strategic" if self._mode == "plan" else "operational"
        return orchestrator.run_agent_once(
            system_prompt_name=prompt_name,
            messages=messages,
            tools=None,
            cancel_event=self._cancel,
        )

    # -- streaming -----------------------------------------------------------
    def _stream_setup(self, session_id: str) -> None:
        from acp import schema

        from src.cli.stream_redaction import StreamRedactor
        from src.core.security.redaction import redact_secrets

        orchestrator = self._orchestrator
        if orchestrator is None:
            self._msg_redactor = None
            self._thought_redactor = None
            self._chunk_handler = None
            return
        self._msg_redactor = StreamRedactor(redact_secrets)
        self._thought_redactor = StreamRedactor(redact_secrets)

        def _on_stream_chunk(payload: Any) -> None:
            chunk = payload.get("chunk", "") if isinstance(payload, dict) else str(payload)
            is_reasoning = (
                bool(payload.get("is_reasoning", False)) if isinstance(payload, dict) else False
            )
            if not chunk:
                return
            redactor = self._thought_redactor if is_reasoning else self._msg_redactor
            if redactor is None:
                return
            emit = redactor.feed(str(chunk))
            if not emit:
                return
            update: Any
            if is_reasoning:
                update = schema.AgentThoughtChunk(
                    session_update="agent_thought_chunk",
                    content=schema.TextContentBlock(type="text", text=emit),
                )
            else:
                update = schema.AgentMessageChunk(
                    session_update="agent_message_chunk",
                    content=schema.TextContentBlock(type="text", text=emit),
                )
            self._emit(session_id, update)

        def _on_goes_on(payload: Any) -> None:
            """A check sent the answer back: the next try is a new paragraph, and says why."""
            reason = str(payload.get("reason") or "") if isinstance(payload, dict) else ""
            self._flush_streams(session_id)
            self._emit(session_id, self._message(f"\n\n↻ Goes on: {reason or 'a step is missing'}\n\n"))

        self._goes_on_handler = _on_goes_on
        orchestrator.event_bus.subscribe("agent.goes_on", _on_goes_on)
        self._chunk_handler = _on_stream_chunk
        orchestrator.event_bus.subscribe("response.stream_chunk", _on_stream_chunk)

    def _stream_teardown(self) -> None:
        orchestrator = self._orchestrator
        handler = self._chunk_handler
        self._chunk_handler = None
        if orchestrator is None or handler is None:
            return
        try:
            orchestrator.event_bus.unsubscribe("agent.goes_on", self._goes_on_handler)
            orchestrator.event_bus.unsubscribe("response.stream_chunk", handler)
        except Exception:
            pass

    def _flush_streams(self, session_id: str) -> None:
        from acp import schema

        if self._msg_redactor is not None:
            tail = self._msg_redactor.flush()
            if tail:
                self._emit(session_id, self._message(tail))
        if self._thought_redactor is not None:
            tail = self._thought_redactor.flush()
            if tail:
                self._emit(
                    session_id,
                    schema.AgentThoughtChunk(
                        session_update="agent_thought_chunk",
                        content=schema.TextContentBlock(type="text", text=tail),
                    ),
                )

    @staticmethod
    def _message(text: str) -> Any:
        from acp import schema

        return schema.AgentMessageChunk(
            session_update="agent_message_chunk",
            content=schema.TextContentBlock(type="text", text=text),
        )

    def _emit(self, session_id: str, update: Any) -> None:
        """One protocol update from the run thread (the ticket's pattern).

        Called from the run worker thread (stream chunks) and from the loop
        thread (the final message, errors, unreadable blocks). On the worker
        thread it blocks until the update lands; on the loop thread it must
        not block the loop, so it schedules the update and remembers it —
        ``_drain_pending`` awaits the remembered updates before the prompt
        returns.
        """
        conn = self._conn
        loop = self._loop
        if conn is None or loop is None or self._app_gone:
            return
        coro = conn.session_update(session_id=session_id, update=update)
        try:
            if self._on_loop_thread(loop):
                task = asyncio.ensure_future(coro, loop=loop)
                self._pending.append(task)
                task.add_done_callback(self._forget_pending)
            else:
                asyncio.run_coroutine_threadsafe(coro, loop).result(30)
        except Exception:
            pass  # the app closed mid-answer: the answer has nowhere to go

    @staticmethod
    def _on_loop_thread(loop: asyncio.AbstractEventLoop) -> bool:
        try:
            return asyncio.get_running_loop() is loop
        except RuntimeError:
            return False

    def _forget_pending(self, task: Any) -> None:
        try:
            self._pending.remove(task)
        except ValueError:
            pass

    async def _drain_pending(self) -> None:
        """Wait for the updates scheduled from the loop thread to land."""
        pending, self._pending = self._pending, []
        for task in pending:
            try:
                await task
            except Exception:
                pass

    # -- stopping ------------------------------------------------------------
    async def cancel(self, session_id: Any = None, **_: Any) -> None:
        if session_id is None or session_id == self._session_id:  # a stop for an older session is late
            self._interrupt()

    def _interrupt(self) -> None:
        """Set the event and cancel the gates, as ``force_interrupt`` does."""
        self._cancel.set()
        orchestrator = self._orchestrator
        if orchestrator is not None:
            from src.core.orchestration.approval_gate import cancel_owner_gates

            owner = getattr(orchestrator, "_gate_closed", None)
            if owner is not None:
                cancel_owner_gates(owner)

    def app_gone(self) -> None:
        """The window closed: stop like cancel, then release the orchestrator;
        the program ends within ten seconds."""
        self._app_gone = True
        self._interrupt()
        orchestrator = self._orchestrator
        if orchestrator is not None:

            def _close() -> None:
                try:
                    orchestrator.close()
                except Exception:
                    pass

            threading.Thread(target=_close, daemon=True, name="acp-close").start()

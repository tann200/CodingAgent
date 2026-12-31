"""Take the last prompt back, with its files, and bring it again (TUI-34)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ._bridge_protocol import AgentBridgeProtocol
from ._bridge_ui_services import _load_backend_module
from .logging import get_logger

logger = get_logger("bridge_undo")

_MOST_TURNS = 50
_TURN_UNDO, _TURN_UNDO_PATH = "src.core.orchestration.turn_undo", "src/core/orchestration/turn_undo.py"


def _files() -> Any:
    return _load_backend_module(_TURN_UNDO, _TURN_UNDO_PATH)


@dataclass
class Turn:
    """One prompt: what the conversation was before it, and what it did to the files."""

    text: str
    run_seq: int
    session: str
    start: int  # of the prompt in the history
    messages: list = field(default_factory=list)  # of the engine, before the prompt
    files: Any = None
    # Filled when it is taken back.
    history_after: list = field(default_factory=list)
    messages_after: list = field(default_factory=list)


@dataclass
class UndoResult:
    ok: bool
    problem: str = ""
    run_seq: int = 0
    prompt: str = ""
    done: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    outside: list[str] = field(default_factory=list)
    lost: bool = False


class BridgeUndoMixin(AgentBridgeProtocol):
    _turn_now: Any = None

    def _turns(self) -> tuple[list[Turn], list[Turn]]:
        if not hasattr(self, "_turn_lists"):
            self._turn_lists: tuple[list[Turn], list[Turn]] = ([], [])
        return self._turn_lists

    def drop_undone(self) -> None:
        """A new prompt: what was taken back before cannot come again."""
        self._turns()[1].clear()

    def _session_now(self) -> str:
        return str(getattr(self.app, "_session_id", "") or "")

    def begin_undoable_turn(self, text: str, run_seq: int, msg_mgr: Any) -> None:
        """Before the prompt goes to the engine. Never stops a run."""
        self._turn_now = None
        try:
            with self._history_lock:
                start = len(self.history) - 1
                if start < 0 or tuple(self.history[start][:2]) != ("user", text):
                    return
            _files().begin_turn(self._orchestrator)
            self._turn_now = Turn(text, run_seq, self._session_now(), start, list(getattr(msg_mgr, "messages", None) or []))
        except Exception as exc:
            logger.warning("undo: this prompt cannot be taken back with its files: %s", type(exc).__name__)

    def finish_undoable_turn(self) -> None:
        turn, self._turn_now = self._turn_now, None
        if turn is None:
            return
        try:
            backend = _files()
            turn.files = backend.finish_turn(self._orchestrator)
            turns = self._turns()[0]
            turns.append(turn)
            del turns[:-_MOST_TURNS]
            size = 0
            for older in reversed(turns):
                size += older.files.size if older.files is not None else 0
                if size > backend.MOST_CHARS and older.files is not None:
                    older.files.forget()
        except Exception as exc:
            logger.warning("undo: this prompt cannot be taken back with its files: %s", type(exc).__name__)

    def _set_messages(self, messages: list) -> list:
        """Put *messages* in place of those of the engine; returns the old ones."""
        manager = getattr(getattr(self, "_orchestrator", None), "msg_mgr", None)
        current = getattr(manager, "messages", None)
        if not isinstance(current, list):
            return []
        lock = getattr(manager, "_lock", None)
        if lock is None:
            before, current[:] = list(current), messages
            return before
        with lock:
            before, current[:] = list(current), messages
        return before

    def undo_turn(self) -> UndoResult:
        """Blocks while files are written: call it on a thread. A prompt sent meanwhile waits for the lock."""
        with self._agent_lock:
            if self._agent_running:
                return UndoResult(False, "The agent works. Esc twice stops it.")
            turns, undone = self._turns()
            turn = turns[-1] if turns else None
            with self._history_lock:
                last = next((n for n in range(len(self.history) - 1, -1, -1) if self.history[n][0] == "user"), None)
                fits = (
                    turn is not None and last is not None and turn.session == self._session_now() and turn.start <= last
                    and tuple(self.history[turn.start][:2]) == ("user", turn.text)
                )
                if last is None:
                    return UndoResult(False, "Nothing to undo.")
                before = str(self.history[last][1])
            if turn is None or not fits:
                # From before the start of this window, or another session: only the message is known.
                turns.clear()
                undone.clear()
                done = self.undo_last_user_message()
                return UndoResult(done, "" if done else "Nothing to undo.", prompt=before, lost=True)
            result = self._put_back(turn, again=False)
            with self._history_lock:
                turn.history_after = self.history[turn.start:]
                del self.history[turn.start:]
            result.prompt = "\n\n".join(str(entry[1]) for entry in turn.history_after if entry[0] == "user")
            turn.messages_after = self._set_messages(turn.messages)
            undone.append(turns.pop())
        self._save_history()
        return result

    def redo_turn(self) -> UndoResult:
        with self._agent_lock:
            if self._agent_running:
                return UndoResult(False, "The agent works. Esc twice stops it.")
            turns, undone = self._turns()
            turn = undone[-1] if undone else None
            if turn is None or turn.session != self._session_now() or len(self.history) != turn.start:
                undone.clear()
                return UndoResult(False, "Nothing to redo.")
            result = self._put_back(turn, again=True)
            with self._history_lock:
                self.history.extend(turn.history_after)
            result.prompt = "\n\n".join(str(entry[1]) for entry in turn.history_after if entry[0] == "user")
            self._set_messages(turn.messages_after)
            turns.append(undone.pop())
        self._save_history()
        return result

    @staticmethod
    def _put_back(turn: Turn, *, again: bool) -> UndoResult:
        result = UndoResult(True, run_seq=turn.run_seq)
        if turn.files is None:
            return result
        files = _files().put_back(turn.files, again=again)
        result.done, result.left, result.failed = files.done, files.left, files.failed
        result.outside, result.lost = list(turn.files.outside), turn.files.lost
        return result

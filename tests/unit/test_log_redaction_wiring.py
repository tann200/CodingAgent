"""SEC23-M6/M7 regression tests: stdlib logging bridge wiring and agent.log redaction.

M6: ``src.main.main()`` installs the stdlib -> GUILogger bridge handler at
startup, so WARNING/ERROR text from libraries and modules is redacted by
``GUILogger.log()`` instead of escaping unredacted via ``logging.lastResort``.

M7: the TUI ``agent_tui`` logger (propagate=False, own FileHandler +
InMemoryHandler) redacts secrets through ``_RedactingFilter`` on the way to
``agent.log`` / the memory buffer, and the high-risk log call sites
pre-redact before logging.  Both paths fail closed.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

# Synthetic token matching the nvidia provider pattern in
# src.core.security.redaction (nvapi-[A-Za-z0-9_\-]{20,}).  Never a real key.
SECRET = "nvapi-AAAA1111BBBB2222CCCC3333"


# ── M6: startup wiring ──────────────────────────────────────────────────────


def test_main_installs_stdlib_handler_and_redacts_warning(tmp_path: Path, capsys):
    """main() wires install_stdlib_handler(); WARNING text is redacted end-to-end."""
    from src.core.logger import _GUILoggingHandler
    from src.core.logger import logger as guilogger
    from src.main import main

    root = logging.getLogger()
    orig_handlers = list(root.handlers)
    orig_root_level = root.level

    try:
        # Remove any bridge handler installed earlier in this process so the
        # test proves main() itself wires it (not a leftover from another test).
        for h in list(root.handlers):
            if isinstance(h, _GUILoggingHandler):
                root.removeHandler(h)
        assert not any(isinstance(h, _GUILoggingHandler) for h in root.handlers)

        assert main(["init", "--dir", str(tmp_path)]) == 0

        assert any(
            isinstance(h, _GUILoggingHandler) for h in root.handlers
        ), "main() did not install the stdlib->GUILogger bridge handler"

        # install_stdlib_handler() is idempotent: a second call must not
        # duplicate the handler.
        from src.core.logger import install_stdlib_handler

        install_stdlib_handler()
        assert (
            sum(isinstance(h, _GUILoggingHandler) for h in root.handlers) == 1
        ), "install_stdlib_handler() is not idempotent"

        # A library-style stdlib WARNING carrying a token must reach the
        # GUILogger history redacted.
        root.setLevel(logging.WARNING)
        guilogger.clear()
        logging.getLogger("tests.unit.m6.stdlib_lib").warning(
            "request failed: token=%s", SECRET
        )
        history = guilogger.get_logs()
        joined = "\n".join(entry.get("message", "") for entry in history)
        assert joined, "stdlib WARNING never reached the GUILogger"
        assert SECRET not in joined, "unredacted secret in GUILogger history"
        assert "[REDACTED]" in joined
    finally:
        root.handlers[:] = orig_handlers
        root.setLevel(orig_root_level)
        guilogger.clear()


# ── M7: agent_tui file/memory handler redaction ─────────────────────────────


def test_agent_tui_log_file_and_memory_redact_secrets(tmp_path: Path, monkeypatch):
    """setup_logging() handlers redact secrets in agent.log and the memory buffer."""
    from tui.tui_src.ui import logging as tui_logging

    agent_logger = logging.getLogger("agent_tui")
    orig_handlers = list(agent_logger.handlers)
    orig_state = (
        tui_logging._logger,
        tui_logging._memory_handler,
        tui_logging.LOG_DIR,
        tui_logging.LOG_FILE,
    )

    try:
        # Force a fresh setup_logging() run against a tmp log directory.
        tui_logging._logger = None
        tui_logging._memory_handler = None
        monkeypatch.setattr(tui_logging, "_get_log_dir", lambda: tmp_path)

        logger = tui_logging.setup_logging()
        new_handlers = [h for h in agent_logger.handlers if h not in orig_handlers]
        assert new_handlers, "setup_logging() added no handlers"

        # %s-style call site (args-based leak path) and a plain f-string style.
        logger.warning("socket failure: key=%s", SECRET)
        logger.error(f"crash with token {SECRET}")

        mem_lines = tui_logging.get_memory_handler().get_lines()
        assert mem_lines, "memory handler captured nothing"
        assert all(SECRET not in line for line in mem_lines), "secret leaked to memory buffer"
        assert any("[REDACTED]" in line for line in mem_lines)

        log_file = tmp_path / "agent.log"
        assert log_file.exists(), "agent.log was not created"
        content = log_file.read_text(encoding="utf-8")
        assert SECRET not in content, "unredacted secret in agent.log"
        assert "[REDACTED]" in content
    finally:
        for h in list(agent_logger.handlers):
            if h not in orig_handlers:
                agent_logger.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass
        agent_logger.handlers[:] = orig_handlers
        (
            tui_logging._logger,
            tui_logging._memory_handler,
            tui_logging.LOG_DIR,
            tui_logging.LOG_FILE,
        ) = orig_state


def test_redacting_filter_redacts_msg_and_args_forms():
    """_RedactingFilter redacts record.msg and tuple/dict string args in place."""
    from tui.tui_src.ui.logging import _RedactingFilter

    filt = _RedactingFilter()

    tuple_record = logging.LogRecord(
        name="tests.unit.m7",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="token %s and count %s",
        args=(SECRET, 42),
        exc_info=None,
    )
    assert filt.filter(tuple_record) is True
    assert SECRET not in tuple_record.getMessage()
    assert tuple_record.args[0] == "[REDACTED]"
    assert tuple_record.args[1] == 42  # non-strings pass through untouched

    # Dict-style args arrive at LogRecord wrapped in a 1-tuple and are
    # unwrapped to the mapping itself (see logging.LogRecord.__init__).
    dict_record = logging.LogRecord(
        name="tests.unit.m7",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="config %(tok)s",
        args=({"tok": SECRET},),
        exc_info=None,
    )
    assert filt.filter(dict_record) is True
    assert SECRET not in dict_record.getMessage()
    assert dict_record.args["tok"] == "[REDACTED]"


def test_redacting_filter_fails_closed_when_redaction_unavailable(monkeypatch):
    """If redaction cannot run, the record is replaced — never passed through."""
    import src.core.security.redaction as redaction_mod
    from tui.tui_src.ui.logging import REDACTION_UNAVAILABLE, _RedactingFilter

    def _boom(text, *args, **kwargs):
        raise RuntimeError("redaction offline")

    monkeypatch.setattr(redaction_mod, "redact_secrets", _boom)

    filt = _RedactingFilter()
    record = logging.LogRecord(
        name="tests.unit.m7",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg=f"leaked {SECRET}",
        args=("extra",),
        exc_info=None,
    )
    assert filt.filter(record) is True
    assert record.msg == REDACTION_UNAVAILABLE
    assert record.args == ()
    assert SECRET not in record.getMessage()


# ── M7: pre-redacted call site (defense in depth) ───────────────────────────


def test_ask_user_log_site_redacts_question_before_logging():
    """handle_ask_user() pre-redacts the question text before logging it."""
    from tui.tui_src.ui._app_tool_handlers_mixin import AppToolHandlersMixin
    from tui.tui_src.ui.bus import AskUserEvent

    class _StubBridge:
        def __init__(self) -> None:
            self.submitted: list[tuple] = []

        def submit_user_answer(self, answer, request_id="", cancelled=False):
            self.submitted.append((answer, request_id, cancelled))

    class _StubApp:
        def __init__(self) -> None:
            self._bridge = _StubBridge()

        def query_one(self, selector, expected_type=None):
            # Force the failure branch so the whole handler path runs.
            raise RuntimeError("no question bar in stub")

    captured: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record.getMessage())

    # The mixin logs via the module-level child logger "agent_tui.tool_handlers".
    child = logging.getLogger("agent_tui.tool_handlers")
    capture = _Capture(level=logging.DEBUG)
    child.addHandler(capture)
    stub = _StubApp()
    try:
        event = AskUserEvent(
            question=f"deploy now with key {SECRET}?", request_id="r1"
        )
        asyncio.run(AppToolHandlersMixin.handle_ask_user(stub, event))
    finally:
        child.removeHandler(capture)

    assert captured, "handle_ask_user() logged nothing"
    joined = "\n".join(captured)
    assert SECRET not in joined, "unredacted question secret reached the log"
    assert "[REDACTED]" in joined
    # The failure branch must still cancel the question via the bridge.
    assert stub._bridge.submitted == [("", "r1", True)]

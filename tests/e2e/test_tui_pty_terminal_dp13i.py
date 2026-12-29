"""DP-13i: Actual-terminal (POSIX PTY) end-to-end tests for the installed TUI.

Launches the installed ``codingagent`` entrypoint inside a real POSIX PTY
(isolated HOME/TMPDIR/workspace, ``TERM=xterm-256color``) and exercises:
- Settings modal (Ctrl+S -> Escape) and focus return to chat input
- Command palette (Ctrl+P -> Escape) and focus return
- Bracketed multiline paste and interactive ``/help`` slash command
- Live terminal resize across the 110-column sidebar breakpoint
  (``TIOCSWINSZ`` + ``SIGWINCH``) and manual sidebar toggle (Ctrl+B)
- Light and dark theme launches
- In-app double-Escape interruption while staying responsive
- Normal exit (Ctrl+Q) and external ``SIGINT`` interruption
- Full terminal mode restoration (``termios`` ECHO/ICANON/ISIG/IXON,
  alternate-screen exit, cursor visibility, bracketed-paste disable) and
  subsequent interactive shell input recovery on the same PTY.

Physical terminal observations are recorded separately in ``docs/TASKLIST.md``;
Windows/WSL terminal coverage remains tracked under DP-11.
"""

from __future__ import annotations

import json
import os
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import pytest

if sys.platform != "win32":
    import fcntl
    import pty
    import termios

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        sys.platform == "win32",
        reason="POSIX PTY required; Windows/WSL terminal testing is tracked under DP-11",
    ),
]

_ANSI_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[@-Z\\-_]"
)

_ALT_SCREEN_ON = b"\x1b[?1049h"
_ALT_SCREEN_OFF = b"\x1b[?1049l"
_CURSOR_SHOW = b"\x1b[?25h"
_BRACKETED_PASTE_OFF = b"\x1b[?2004l"


def _resolve_installed_tui_cmd(workdir: Path) -> list[str]:
    """Return the installed ``codingagent`` console script command."""
    sibling = Path(sys.executable).with_name("codingagent")
    if sibling.is_file() and os.access(sibling, os.X_OK):
        return [str(sibling), "--workdir", str(workdir)]
    found = shutil.which("codingagent")
    if found:
        return [found, "--workdir", str(workdir)]
    return [sys.executable, "-m", "src.main", "--workdir", str(workdir)]


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _clean_text(raw: bytes) -> str:
    return _ANSI_RE.sub("", raw.decode("utf-8", errors="replace"))


def _read_until(
    fd: int,
    *,
    timeout: float,
    predicate=None,
    settle_after_match: float = 0.12,
) -> bytes:
    """Read from PTY master until ``predicate(bytes)`` is truthy or timeout expires."""
    buf = bytearray()
    deadline = time.monotonic() + timeout
    matched_at: Optional[float] = None
    while True:
        now = time.monotonic()
        if matched_at is not None:
            rem = (matched_at + settle_after_match) - now
            if rem <= 0:
                break
        else:
            rem = deadline - now
            if rem <= 0:
                break
        wait = max(0.01, min(0.08, rem))
        r, _, _ = select.select([fd], [], [], wait)
        if fd not in r:
            continue
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        buf.extend(chunk)
        if matched_at is None and predicate is not None and predicate(bytes(buf)):
            matched_at = time.monotonic()
    return bytes(buf)


def _drain(fd: int, duration: float = 0.25) -> bytes:
    return _read_until(fd, timeout=duration, predicate=None)


def _isolated_env(tmp_path: Path, *, theme: Optional[str] = None) -> tuple[dict[str, str], Path]:
    home = tmp_path / "home"
    work = tmp_path / "work"
    home.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    (work / "hello.py").write_text("def greet() -> str:\n    return 'hi'\n", encoding="utf-8")

    if theme is not None:
        cfg_dir = home / ".coding_agent"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "tui_settings.json").write_text(
            json.dumps({"theme": theme}),
            encoding="utf-8",
        )

    env = os.environ.copy()
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmp_path)
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["XDG_DATA_HOME"] = str(home / ".local" / "share")
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    env.pop("NO_COLOR", None)
    return env, work


def _assert_terminal_and_shell_recovered(
    master: int,
    slave: int,
    pre_attrs: list,
    exit_bytes: bytes,
    marker: str,
) -> None:
    """Assert escape teardown, restored termios flags, and working shell input."""
    assert _ALT_SCREEN_OFF in exit_bytes, "TUI did not exit alternate screen (\\x1b[?1049l)"
    assert _CURSOR_SHOW in exit_bytes, "TUI did not restore cursor visibility (\\x1b[?25h)"
    assert _BRACKETED_PASTE_OFF in exit_bytes, "TUI did not disable bracketed paste (\\x1b[?2004l)"

    post_attrs = termios.tcgetattr(slave)
    for flag_name, flag_bit in (
        ("ECHO", termios.ECHO),
        ("ICANON", termios.ICANON),
        ("ISIG", termios.ISIG),
    ):
        assert bool(post_attrs[3] & flag_bit) == bool(pre_attrs[3] & flag_bit), (
            f"termios lflag {flag_name} not restored: "
            f"pre={hex(pre_attrs[3])} post={hex(post_attrs[3])}"
        )
    assert bool(post_attrs[0] & termios.IXON) == bool(pre_attrs[0] & termios.IXON), (
        f"termios iflag IXON not restored: pre={hex(pre_attrs[0])} post={hex(post_attrs[0])}"
    )

    sh = subprocess.Popen(
        ["/bin/sh", "-c", 'IFS= read -r line; printf "SHELL_GOT:%s\\n" "$line"'],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    try:
        os.write(master, f"{marker}\n".encode("utf-8"))
        out = _read_until(
            master,
            timeout=4.0,
            predicate=lambda b: f"SHELL_GOT:{marker}".encode("utf-8") in b,
        )
        rc = sh.wait(timeout=4.0)
        assert rc == 0, f"Recovery shell exited with {rc}"
        assert f"SHELL_GOT:{marker}".encode("utf-8") in out
        # Terminal ECHO should echo the typed input AND printf outputs it once more.
        assert out.count(marker.encode("utf-8")) >= 2, (
            f"Expected echoed input plus shell output for {marker!r}; got {out!r}"
        )
    finally:
        if sh.poll() is None:
            sh.kill()
            sh.wait(timeout=3.0)


class _PtySession:
    """Context manager owning a real PTY pair and launched TUI subprocess."""

    def __init__(self, tmp_path: Path, *, rows: int = 36, cols: int = 120, theme: Optional[str] = None) -> None:
        self.env, self.work = _isolated_env(tmp_path, theme=theme)
        self.rows = rows
        self.cols = cols
        self.master: int = -1
        self.slave: int = -1
        self.pre_attrs: list = []
        self.proc: Optional[subprocess.Popen[bytes]] = None

    def __enter__(self) -> "_PtySession":
        self.master, self.slave = pty.openpty()
        _set_winsize(self.slave, self.rows, self.cols)
        self.pre_attrs = termios.tcgetattr(self.slave)
        cmd = _resolve_installed_tui_cmd(self.work)
        self.proc = subprocess.Popen(
            cmd,
            stdin=self.slave,
            stdout=self.slave,
            stderr=self.slave,
            env=self.env,
            start_new_session=True,
            close_fds=True,
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if self.proc is not None and self.proc.poll() is None:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except OSError:
                    self.proc.kill()
                self.proc.wait(timeout=5.0)
        finally:
            for fd in (self.slave, self.master):
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass

    def wait_for_mount(self, timeout: float = 12.0) -> bytes:
        boot = _read_until(
            self.master,
            timeout=timeout,
            predicate=lambda b: _ALT_SCREEN_ON in b and b"/sessions" in b,
            settle_after_match=0.25,
        )
        assert _ALT_SCREEN_ON in boot, "TUI did not enter alternate screen"
        assert b"/sessions" in boot, f"TUI did not render the start view; got: {_clean_text(boot)[:400]!r}"
        return boot

    def resize(self, rows: int, cols: int) -> None:
        _set_winsize(self.slave, rows, cols)
        assert self.proc is not None
        os.killpg(self.proc.pid, signal.SIGWINCH)


def test_pty_settings_palette_paste_resize_and_normal_quit(tmp_path: Path) -> None:
    """Exercise core TUI interactions in a real PTY and verify clean exit + shell recovery."""
    with _PtySession(tmp_path, rows=36, cols=120) as sess:
        sess.wait_for_mount()

        # Verify raw terminal mode is active while running (IXON disabled so Ctrl+S/Ctrl+Q reach TUI).
        live_attrs = termios.tcgetattr(sess.slave)
        assert not bool(live_attrs[3] & termios.ICANON), "Expected raw/non-canonical mode while TUI runs"
        assert not bool(live_attrs[0] & termios.IXON), "Expected IXON disabled so Ctrl+S and Ctrl+Q are delivered"

        # 1. Open Settings via Ctrl+S, then dismiss with Escape.
        os.write(sess.master, b"\x13")
        settings_out = _read_until(
            sess.master,
            timeout=5.0,
            predicate=lambda b: any(tok in _clean_text(b) for tok in ("Settings", "Display", "Theme")),
        )
        assert any(tok in _clean_text(settings_out) for tok in ("Settings", "Display", "Theme")), (
            f"Ctrl+S did not render Settings screen; output={_clean_text(settings_out)[:400]!r}"
        )
        os.write(sess.master, b"\x1b")
        _drain(sess.master, 0.35)

        # 2. Open Command Palette via Ctrl+P, verify search prompt renders, then dismiss with Escape.
        os.write(sess.master, b"\x10")
        palette_out = _read_until(
            sess.master,
            timeout=5.0,
            predicate=lambda b: any(
                tok in _clean_text(b) for tok in ("Search", "commands", "Settings", "Quit", "Open")
            ),
        )
        clean_palette = _clean_text(palette_out)
        assert any(
            tok in clean_palette for tok in ("Search", "commands", "Settings", "Quit", "Open")
        ), f"Ctrl+P did not render Command Palette; output={clean_palette[:400]!r}"
        os.write(sess.master, b"\x1b")
        _drain(sess.master, 0.35)

        # 3. Focus recovery: run /help via keyboard + Enter to verify chat input receives commands.
        os.write(sess.master, b"/help\r")
        help_out = _read_until(
            sess.master,
            timeout=5.0,
            predicate=lambda b: "/sessions" in _clean_text(b) or "/settings" in _clean_text(b),
        )
        clean_help = _clean_text(help_out)
        assert "/sessions" in clean_help or "/settings" in clean_help, (
            f"/help did not render slash command list after modal dismissal: {clean_help[:400]!r}"
        )

        # 4. Bracketed multiline paste into chat input.
        os.write(sess.master, b"\x1b[200~pty_alpha_line\npty_beta_line\x1b[201~")
        paste_out = _read_until(
            sess.master,
            timeout=4.0,
            predicate=lambda b: "pty_alpha_line" in _clean_text(b) and "pty_beta_line" in _clean_text(b),
        )
        clean_paste = _clean_text(paste_out)
        assert "pty_alpha_line" in clean_paste, f"First pasted line not visible: {clean_paste[:300]!r}"
        assert "pty_beta_line" in clean_paste, f"Second pasted line not visible: {clean_paste[:300]!r}"

        # 5. Resize across the 110-column sidebar breakpoint and toggle sidebar with Ctrl+B.
        sess.resize(28, 90)
        narrow_out = _read_until(sess.master, timeout=3.0, predicate=lambda b: len(b) > 0)
        assert len(narrow_out) > 0, "Narrow resize (90x28) produced no redraw"

        sess.resize(36, 120)
        wide_out = _read_until(
            sess.master,
            timeout=3.0,
            predicate=lambda b: len(b) > 0,
        )
        assert len(wide_out) > 0, "Wide resize (120x36) produced no redraw"

        # The sidebar is hidden before the first message (TUI-14); Ctrl+B shows it all the same.
        os.write(sess.master, b"\x02")
        shown = _read_until(sess.master, timeout=3.0, predicate=lambda b: "CONTEXT" in _clean_text(b))
        assert "CONTEXT" in _clean_text(shown), "Ctrl+B did not show the sidebar"
        os.write(sess.master, b"\x02")  # Ctrl+B toggle sidebar off
        toggle_off = _read_until(sess.master, timeout=3.0, predicate=lambda b: len(b) > 0)
        assert len(toggle_off) > 0
        os.write(sess.master, b"\x02")  # Ctrl+B toggle sidebar back on
        toggle_on = _read_until(
            sess.master,
            timeout=3.0,
            predicate=lambda b: "CONTEXT" in _clean_text(b),
        )
        assert "CONTEXT" in _clean_text(toggle_on), "Second Ctrl+B did not restore sidebar"

        # 5. Double-Escape interrupt gesture keeps TUI alive and responsive.
        os.write(sess.master, b"\x1b")
        time.sleep(0.08)
        os.write(sess.master, b"\x1b")
        _drain(sess.master, 0.3)
        assert sess.proc is not None and sess.proc.poll() is None, "Double-Escape unexpectedly exited TUI"

        # 6. Normal quit via Ctrl+Q and verify terminal + shell recovery.
        os.write(sess.master, b"\x11")
        exit_bytes = _read_until(
            sess.master,
            timeout=8.0,
            predicate=lambda b: _ALT_SCREEN_OFF in b and _CURSOR_SHOW in b,
            settle_after_match=0.2,
        )
        rc = sess.proc.wait(timeout=8.0)
        exit_bytes += _drain(sess.master, 0.15)
        assert rc == 0, f"Expected clean exit code 0 on Ctrl+Q, got {rc}"

        _assert_terminal_and_shell_recovered(
            sess.master,
            sess.slave,
            sess.pre_attrs,
            exit_bytes,
            marker="DP13I_NORMAL_QUIT_RECOVERED",
        )


def test_pty_sigint_interruption_recovers_terminal_and_shell(tmp_path: Path) -> None:
    """Verify SIGINT cleanly exits the TUI, restores terminal modes, and recovers shell input."""
    with _PtySession(tmp_path, rows=32, cols=120, theme="textual-light") as sess:
        sess.wait_for_mount()

        # Confirm light-theme settings open cleanly before interruption.
        os.write(sess.master, b"\x13")
        settings_out = _read_until(
            sess.master,
            timeout=5.0,
            predicate=lambda b: any(tok in _clean_text(b) for tok in ("Settings", "Display", "Theme")),
        )
        assert any(tok in _clean_text(settings_out) for tok in ("Settings", "Display", "Theme"))
        os.write(sess.master, b"\x1b")
        _drain(sess.master, 0.3)

        # Deliver SIGINT to the running TUI process.
        assert sess.proc is not None
        os.kill(sess.proc.pid, signal.SIGINT)
        exit_bytes = _read_until(
            sess.master,
            timeout=8.0,
            predicate=lambda b: _ALT_SCREEN_OFF in b and _CURSOR_SHOW in b,
            settle_after_match=0.2,
        )
        rc = sess.proc.wait(timeout=8.0)
        exit_bytes += _drain(sess.master, 0.15)
        assert rc is not None

        _assert_terminal_and_shell_recovered(
            sess.master,
            sess.slave,
            sess.pre_attrs,
            exit_bytes,
            marker="DP13I_SIGINT_RECOVERED",
        )

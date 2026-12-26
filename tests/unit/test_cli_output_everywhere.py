"""CLI usability: output survives old code pages, pipes stay plain, errors name the cause."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import patch

import pytest

from src.cli import terminal_output

ROOT = Path(__file__).resolve().parents[2]


def _run(args: List[str], cwd: Path, **env: str) -> "subprocess.CompletedProcess[bytes]":
    full = {
        **os.environ, "PYTHONPATH": str(ROOT), "HOME": str(cwd), "USERPROFILE": str(cwd),
        "CODINGAGENT_DISABLE_BACKGROUND_PROBES": "1", **env,
    }
    return subprocess.run(
        [sys.executable, "-m", "src.main", *args], cwd=cwd, env=full, capture_output=True,
        stdin=subprocess.DEVNULL, timeout=60, check=False)


@pytest.mark.parametrize("args", [["skill", "validate"], ["system-prompt"], ["diff"]])
def test_old_code_page_does_not_crash(tmp_path: Path, args: List[str]) -> None:
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@b.c"]
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    for command in (["init", "-q"], ["add", "a.py"], ["commit", "-qm", "i"]):
        subprocess.run([*git, *command], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "a.py").write_text("x = 'ąõ → ✓'\n", encoding="utf-8")
    done = _run(args, tmp_path, PYTHONUTF8="0", PYTHONIOENCODING="cp1257")
    assert b"UnicodeEncodeError" not in done.stderr and b"charmap" not in done.stderr
    assert done.returncode == 0, done.stderr[-500:]
    if args == ["diff"]:
        assert "ąõ" in done.stdout.decode("cp1257")


def test_piped_output_has_no_color_codes(tmp_path: Path) -> None:
    done = _run(["skill", "list"], tmp_path)
    assert done.returncode == 0 and done.stdout.strip()
    assert b"\x1b" not in done.stdout


def test_version(tmp_path: Path) -> None:
    done = _run(["--version"], tmp_path)
    assert done.returncode == 0
    assert done.stdout.startswith(b"codingagent ")


class _Stream:
    def __init__(self, tty: bool) -> None:
        self.tty = tty
        self.changes: dict[str, Any] = {}

    def isatty(self) -> bool:
        return self.tty

    def reconfigure(self, **changes: Any) -> None:
        self.changes.update(changes)


@pytest.mark.parametrize(("platform", "tty", "chosen", "encoding"), [
    ("win32", False, "", "utf-8"), ("win32", True, "", None),
    ("win32", False, "cp1257", None), ("linux", False, "", None),
])
def test_encoding_is_changed_only_for_windows_pipes(
    monkeypatch: pytest.MonkeyPatch, platform: str, tty: bool, chosen: str, encoding: Any
) -> None:
    stream = _Stream(tty)
    monkeypatch.setattr(terminal_output.sys, "platform", platform)
    monkeypatch.setattr(terminal_output.sys, "stdout", stream)
    monkeypatch.setattr(terminal_output.sys, "stderr", _Stream(tty))
    monkeypatch.setenv("PYTHONIOENCODING", chosen)
    terminal_output.prepare_output()
    assert stream.changes.get("encoding") == encoding
    assert stream.changes["errors"] == "replace"


def test_color_follows_the_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(terminal_output.sys, "stdout", _Stream(True))
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
    assert terminal_output.colors()["red"] == "\033[31m"
    monkeypatch.setenv("NO_COLOR", "1")
    assert terminal_output.colors()["red"] == ""


def test_server_check() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        assert terminal_output.unreachable_server(f"http://127.0.0.1:{port}/v1") is None
    message = terminal_output.unreachable_server(f"http://user:pw@127.0.0.1:{port}/v1", "basalt")
    assert message is not None and "basalt" in message and f"127.0.0.1:{port}" in message
    assert "pw" not in message
    assert terminal_output.unreachable_server(None) is None


@pytest.mark.parametrize("running", [False, True])
def test_run_without_a_server_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], running: bool
) -> None:
    from src.cli.headless_runner import run_headless

    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        if not running:
            server.close()

        class Orchestrator:
            def __init__(self, **_: Any) -> None:
                self.event_bus = SimpleNamespace(
                    publish_typed=lambda *a, **k: None, subscribe=lambda *a, **k: None)
                self.adapter = SimpleNamespace(
                    provider={"name": "basalt", "base_url": f"http://127.0.0.1:{port}/v1"})

            def run_agent_once(self, **_: Any) -> dict[str, Any]:
                return {"ok": False, "status": "failed", "assistant_message": "",
                        "error": "Model returned empty response"}

            def close(self) -> None:
                pass

        with patch("src.core.orchestration.orchestrator.Orchestrator", Orchestrator):
            code = run_headless(task="hi", output_format="json", workdir=str(tmp_path))
    captured = capsys.readouterr()
    error = json.loads(captured.out.strip().splitlines()[-1])["error"]
    assert code == 1
    assert ("Cannot reach the model server (basalt)" in error) is not running
    assert ("Cannot reach" in captured.err) is not running

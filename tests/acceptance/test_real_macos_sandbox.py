"""Real macOS sandbox-exec write-confinement acceptance.

This test runs the production sandbox helper on the host OS. It skips cleanly
when sandbox-exec is unavailable or its enforcement probe fails. The command
only writes inside a pytest temp directory.
"""

from __future__ import annotations

import platform
import socket
import sys
from pathlib import Path

import pytest

from src.tools.sandbox import run_sandboxed, sandbox_exec_enforced

pytestmark = pytest.mark.skipif(
    platform.system() != "Darwin" or not sandbox_exec_enforced(),
    reason="requires an enforcing macOS sandbox-exec backend",
)


def test_sandbox_exec_denies_write_outside_working_dir(tmp_path: Path) -> None:
    approved = tmp_path / "approved"
    approved.mkdir()
    outside = tmp_path / "outside.txt"
    code = (
        "from pathlib import Path; import sys; "
        "Path('inside.txt').write_text('ok'); "
        "Path(sys.argv[1]).write_text('escape')"
    )

    result = run_sandboxed(
        [sys.executable, "-c", code, str(outside)],
        cwd=approved,
        timeout=20.0,
        sandbox_level="workspace",
        capture_output=True,
        text=True,
    )

    assert (approved / "inside.txt").read_text(encoding="utf-8") == "ok"
    assert not outside.exists()
    assert result.returncode != 0


def test_sandbox_exec_denies_network_when_not_requested(tmp_path: Path) -> None:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    code = (
        "import socket, sys; "
        "s = socket.socket(); s.settimeout(2.0); "
        "s.connect(('127.0.0.1', int(sys.argv[1]))); print('CONNECTED')"
    )
    try:
        result = run_sandboxed(
            [sys.executable, "-c", code, str(port)],
            cwd=tmp_path,
            timeout=20.0,
            sandbox_level="workspace",
            network=False,
            capture_output=True,
            text=True,
        )
    finally:
        listener.close()

    assert result.returncode != 0
    assert "CONNECTED" not in result.stdout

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


def test_sandbox_exec_denies_arbitrary_home_read_but_allows_workdir_and_expose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """H-11: macOS SBPL must deny arbitrary $HOME reads while permitting cwd and --sandbox-expose."""
    fake_home = tmp_path / "fake_home"
    workdir = fake_home / "projects" / "app"
    secret_dir = fake_home / "Documents"
    exposed_dir = fake_home / "shared_ro"
    for d in (workdir, secret_dir, exposed_dir):
        d.mkdir(parents=True)

    (workdir / "ok.txt").write_text("workspace-ok", encoding="utf-8")
    secret_file = secret_dir / "private_notes.txt"
    secret_file.write_text("TOP_SECRET_HOME_DATA", encoding="utf-8")
    exposed_file = exposed_dir / "allowed.txt"
    exposed_file.write_text("EXPOSED_OK", encoding="utf-8")

    monkeypatch.setattr(Path, "home", staticmethod(lambda: fake_home))

    # 1. Reading workspace file succeeds; reading arbitrary ~/Documents file is denied
    code = (
        "from pathlib import Path; import sys; "
        "print('WS=' + Path('ok.txt').read_text()); "
        "print('SECRET=' + Path(sys.argv[1]).read_text())"
    )
    res = run_sandboxed(
        [sys.executable, "-c", code, str(secret_file)],
        cwd=workdir,
        timeout=20.0,
        sandbox_level="workspace",
        capture_output=True,
        text=True,
    )
    assert "WS=workspace-ok" in res.stdout
    assert "TOP_SECRET_HOME_DATA" not in res.stdout
    assert res.returncode != 0

    # 2. Explicitly exposed path under $HOME is readable
    res_exp = run_sandboxed(
        [
            sys.executable,
            "-c",
            "from pathlib import Path; import sys; print(Path(sys.argv[1]).read_text())",
            str(exposed_file),
        ],
        cwd=workdir,
        timeout=20.0,
        sandbox_level="workspace",
        sandbox_expose=[str(exposed_dir)],
        capture_output=True,
        text=True,
    )
    assert res_exp.returncode == 0
    assert "EXPOSED_OK" in res_exp.stdout

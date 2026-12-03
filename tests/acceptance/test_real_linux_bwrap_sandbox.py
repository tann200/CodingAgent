"""Real Linux bubblewrap (bwrap) confinement acceptance tests.

Runs the production ``run_sandboxed()`` helper on Linux hosts where ``bwrap`` is
installed and unprivileged user namespaces are permitted by the kernel. Skips
cleanly on non-Linux hosts or in restricted container environments where the
kernel denies unprivileged user namespaces.
"""

from __future__ import annotations

import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from src.tools.sandbox import run_sandboxed


def _bwrap_can_enforce() -> bool:
    if platform.system() != "Linux":
        return False
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return False
    try:
        probe = subprocess.run(
            [bwrap, "--ro-bind", "/", "/", "--unshare-pid", "--unshare-net", "true"],
            capture_output=True,
            timeout=5,
            check=False,
        )
        return probe.returncode == 0
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _bwrap_can_enforce(),
    reason="requires an enforcing Linux bwrap backend with unprivileged user namespaces",
)


def test_bwrap_denies_write_outside_working_dir(tmp_path: Path) -> None:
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
    assert getattr(result, "sandbox_enforced", False) is True


def test_bwrap_denies_network_when_not_requested(tmp_path: Path) -> None:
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
    assert getattr(result, "sandbox_enforced", False) is True


def test_bwrap_denies_arbitrary_home_read_but_allows_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    workdir = fake_home / "workspace"
    secret_dir = fake_home / "Documents"
    for d in (workdir, secret_dir):
        d.mkdir(parents=True)

    (workdir / "ok.txt").write_text("workspace-ok", encoding="utf-8")
    secret_file = secret_dir / "private.txt"
    secret_file.write_text("TOP_SECRET_LINUX_HOME", encoding="utf-8")

    monkeypatch.setattr(Path, "home", staticmethod(lambda: fake_home))

    code = (
        "from pathlib import Path; import sys; "
        "print('WS=' + Path('ok.txt').read_text()); "
        "print('SECRET=' + Path(sys.argv[1]).read_text())"
    )
    result = run_sandboxed(
        [sys.executable, "-c", code, str(secret_file)],
        cwd=workdir,
        timeout=20.0,
        sandbox_level="workspace",
        capture_output=True,
        text=True,
    )
    assert "WS=workspace-ok" in result.stdout
    assert "TOP_SECRET_LINUX_HOME" not in result.stdout
    assert result.returncode != 0
    assert getattr(result, "sandbox_enforced", False) is True

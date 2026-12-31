"""The unenforced-sandbox warning must be true of the machine it warns on.

The review of night 4, on the owner's direction to compare how OpenCode
handles sandboxing and dangerous commands: OpenCode states its model
plainly ("shell runs with the host user's filesystem, process, and network
authority") and never claims more or less than is true.  CodingAgent's
warning was platform-blind: on Windows it named only the Linux/macOS
backends, advised "install bwrap", and claimed shell commands "will run
with FULL USER PRIVILEGES" — although the Win32 Job Object backend
confines the process tree (kill-on-close, UI/clipboard isolation, private
temp, scrubbed environment).  What stays unconfined on Windows is the
filesystem and the network, and the Windows way to confine those is WSL2
bwrap delegation, not bwrap on Windows itself.

Each test pins one platform/backend state.  The Linux text is pinned
verbatim: the similar-right case must stay exactly as it was.
"""
from __future__ import annotations

import platform

import pytest

from src.tools import _sandbox_warning, _sandbox_windows


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Windows")


def test_the_linux_text_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Linux without bwrap: nothing confines — the old words stay, verbatim."""
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    text = _sandbox_warning.unenforced_sandbox_warning()
    assert text is not None
    assert "neither bwrap (Linux) nor sandbox-exec (macOS) is available" in text
    assert "FULL USER PRIVILEGES" in text
    assert "install bwrap to enable sandboxing" in text


def test_windows_warning_names_what_job_objects_do_and_do_not(
    windows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows with the Job Object backend: the process tree is confined;
    the filesystem and the network are not — the warning must say exactly
    that, and name WSL2 as the way to get filesystem/network confinement."""
    monkeypatch.setattr(_sandbox_windows, "windows_wsl_sandbox_requested", lambda: False)
    monkeypatch.setattr(_sandbox_windows, "windows_sandbox_available", lambda: True)
    text = _sandbox_warning.unenforced_sandbox_warning()
    assert text is not None
    assert "Job Object" in text, "the backend that is in use is named"
    assert "filesystem" in text.lower(), "what Job Objects do not confine is said"
    assert "network" in text.lower()
    assert "wsl" in text.lower(), "the way to full confinement is named"
    assert "install bwrap" not in text, "bwrap alone is not the Windows answer"


def test_windows_warning_when_no_backend_is_available(
    windows: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows with nothing available: the old truth (full privileges) with
    Windows-appropriate advice."""
    monkeypatch.setattr(_sandbox_windows, "windows_wsl_sandbox_requested", lambda: False)
    monkeypatch.setattr(_sandbox_windows, "windows_sandbox_available", lambda: False)
    text = _sandbox_warning.unenforced_sandbox_warning()
    assert text is not None
    assert "FULL USER PRIVILEGES" in text
    assert "wsl" in text.lower(), "WSL2 is the Windows way to a sandbox"


def test_wsl_bwrap_in_effect_is_quiet(windows: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """WSL2 bwrap delegation requested and runnable: the sandbox the
    operator asked for is in effect — a warning would be false."""
    monkeypatch.setattr(_sandbox_windows, "windows_wsl_sandbox_requested", lambda: True)
    monkeypatch.setattr(_sandbox_windows, "windows_wsl_bwrap_available", lambda: True)
    assert _sandbox_warning.unenforced_sandbox_warning() is None

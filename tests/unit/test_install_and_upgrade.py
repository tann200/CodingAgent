"""TUI-19: one line to install, one to update, and a note when there is something new."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.cli import upgrade_cmd
from src.core import config_loader, releases

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Installed with uv, version 0.1.0; github.com says what the test wants."""
    asked: list[str] = []
    state = SimpleNamespace(newest="0.2.0", asked=asked)

    def newest(timeout: float = 5.0) -> str:
        asked.append("asked")
        if isinstance(state.newest, Exception):
            raise state.newest
        return state.newest

    for name in ("CODINGAGENT_OFFLINE_TEST_ISOLATION", "CODINGAGENT_NO_UPDATE_CHECK", "CODINGAGENT_PRIVATE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(releases, "newest_version", newest)
    monkeypatch.setattr(releases, "installed_version", lambda: "0.1.0")
    monkeypatch.setattr(releases, "how_installed", lambda: "uv")
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, working_dir=None: default)
    return state


@pytest.mark.parametrize(("location", "status", "version"), [
    ("https://github.com/tann200/CodingAgent/releases/tag/v0.2.0", 302, "0.2.0"),
    ("https://github.com/tann200/CodingAgent/releases", 302, ""),
    ("https://github.com/tann200/CodingAgent/releases/tag/v1.0;rm", 302, ""),
])
def test_where_the_newest_release_leads(monkeypatch, location, status, version):
    import httpx

    monkeypatch.setattr(httpx, "head", lambda url, **_: SimpleNamespace(status_code=status, headers={"location": location}))
    assert releases.newest_version() == version


def test_versions_are_numbers():
    assert releases.is_newer("0.10.0", "0.9.9") and not releases.is_newer("0.1.0", "0.1.0") and not releases.is_newer("", "0.1.0")


def test_the_note_asks_once_a_day(world):
    assert "0.2.0 is out" in releases.update_words() and "codingagent upgrade" in releases.update_words()
    assert len(world.asked) == 1
    kept = Path(os.environ["CODINGAGENT_DATA_DIR"]) / "update_check.json"
    kept.write_text(json.dumps({"asked": time.time() - 90_000, "newest": "0.2.0"}))
    world.newest = "0.1.0"
    assert releases.update_words() == "" and len(world.asked) == 2


def test_without_internet_it_is_quiet_until_tomorrow(world):
    world.newest = OSError("no route")
    assert releases.update_words() == "" and releases.update_words() == "" and len(world.asked) == 1


def test_nobody_is_asked_when_it_is_off_private_or_a_copy(world, monkeypatch):
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, working_dir=None: False)
    assert releases.update_words() == ""
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, working_dir=None: default)
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    assert releases.update_words() == ""
    monkeypatch.delenv("CODINGAGENT_PRIVATE")
    monkeypatch.setattr(releases, "how_installed", lambda: "source")
    assert releases.update_words() == "" and not world.asked


def test_a_project_cannot_switch_the_question_on():
    assert "update_check" in config_loader.UNTRUSTED_WORKSPACE_KEYS


def _no_run(*_args, **_kwargs):
    raise AssertionError("nothing may be installed")


def test_upgrade_says_what_to_do_where_it_cannot(world, monkeypatch, capsys):
    monkeypatch.setattr(upgrade_cmd.subprocess, "run", _no_run)
    monkeypatch.setattr(releases, "how_installed", lambda: "source")
    assert upgrade_cmd.run_upgrade() == 0 and "git pull" in capsys.readouterr().out
    monkeypatch.setattr(releases, "how_installed", lambda: "uv")
    world.newest = "0.1.0"
    assert upgrade_cmd.run_upgrade() == 0 and "Nothing to do" in capsys.readouterr().out
    world.newest = OSError("no route")
    assert upgrade_cmd.run_upgrade() == 1 and "Nothing was changed" in capsys.readouterr().err


@pytest.mark.parametrize("honest", [True, False])
def test_upgrade_installs_only_the_published_package(world, monkeypatch, capsys, honest):
    package = b"a wheel"
    total = hashlib.sha256(package if honest else b"another").hexdigest()
    name = "codingagent-0.2.0-py3-none-any.whl"
    monkeypatch.setattr(upgrade_cmd, "_fetch", lambda url: f"{total}  {name}\n".encode() if url.endswith("SHA256SUMS") else package)
    monkeypatch.setattr("src.tools.windows_programs.trusted_program", lambda program: f"/bin/{program}")
    monkeypatch.setattr(upgrade_cmd, "os", SimpleNamespace(name="posix"))
    ran: list[list[str]] = []

    def run(command, **_):
        assert Path(command[-1]).read_bytes() == package
        ran.append(command[:-1])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(upgrade_cmd.subprocess, "run", run)
    code, said = upgrade_cmd.run_upgrade(), capsys.readouterr()
    if honest:
        assert code == 0 and ran == [["/bin/uv", "tool", "install", "--force"]] and "Updated" in said.out
    else:
        assert code == 1 and not ran and "not the one that was published" in said.err


def test_upgrade_on_windows_gives_the_line(world, monkeypatch, capsys):
    monkeypatch.setattr(upgrade_cmd.subprocess, "run", _no_run)
    monkeypatch.setattr(upgrade_cmd, "os", SimpleNamespace(name="nt"))
    assert upgrade_cmd.run_upgrade() == 0
    said = capsys.readouterr().out
    assert "install.ps1" in said and "Close every CodingAgent" in said


@pytest.mark.skipif(os.name == "nt", reason="the script for macOS and Linux")
@pytest.mark.parametrize(("case", "code", "words"), [
    ("release", 0, "Installing CodingAgent 0.2.0"), ("changed", 1, "not the one that was published"), ("none", 0, "no release yet"),
])
def test_install_sh_checks_what_it_installs(tmp_path, case, code, words):
    """With an invented ``curl`` and ``uv``: nothing leaves this computer."""
    tools = tmp_path / "home" / ".local" / "bin"
    tools.mkdir(parents=True)
    name = "codingagent-0.2.0-py3-none-any.whl"
    total = hashlib.sha256(b"a wheel").hexdigest() if case != "changed" else "0" * 64
    leads = "https://github.com/tann200/CodingAgent/releases" + ("" if case == "none" else "/tag/v0.2.0")
    (tools / "curl").write_text(f"""#!/bin/sh
for last; do :; done
out=; while [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done
case "$last" in
  */releases/latest) printf '%s' '{leads}' ;;
  *SHA256SUMS) printf '%s  %s\\n' '{total}' '{name}' > "$out" ;;
  *.whl) printf 'a wheel' > "$out" ;;
  *) exit 9 ;;
esac
""")
    (tools / "uv").write_text(f"""#!/bin/sh
echo "$@" >> '{tmp_path}/uv.log'
[ "$1 $2" = "tool dir" ] && echo '{tools}'
exit 0
""")
    (tools / "codingagent").write_text("#!/bin/sh\necho 0.2.0\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home")}
    done = subprocess.run(["sh", str(ROOT / "install.sh")], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == code and words in done.stdout + done.stderr, done
    log = (tmp_path / "uv.log").read_text() if (tmp_path / "uv.log").exists() else ""
    assert ("tool install --force" in log) is (code == 0)
    if case == "none":
        assert "/archive/refs/heads/main.zip" in log

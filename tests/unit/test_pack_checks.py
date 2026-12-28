"""PK-4: pack execution uses the required-check sandbox and argv boundary."""
import json
import sys
from types import SimpleNamespace

import pytest

from src.core.packs import run_checks as runner
from src.core.packs.pack_file import _check


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "work"
    root.mkdir()
    user = tmp_path / "data"
    folder = user / "packs/demo"
    folder.mkdir(parents=True)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(user))
    monkeypatch.setenv("DEMO_BIN", sys.executable)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    (root / "demo.ini").touch()
    calls, events = [], []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=1, sandbox_enforced=True, stdout="a" * 2000 + "end", stderr="")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", run)
    monkeypatch.setattr(runner, "log_event", lambda o, event, **kw: events.append((event, kw)))

    def check(*commands, cancelled=lambda: False, trusted=True):
        checks = [dict(name=str(i), command=cmd, needs="demo", timeout_s=37) for i, cmd in enumerate(commands)]
        (folder / "pack.json").write_text(json.dumps(dict(name="demo", description="demo",
                                              detect=["demo.ini"], checks=checks)))
        return runner.run_pack_checks(SimpleNamespace(trusted=trusted), root, ["a;& b.cs"], True, cancelled)

    return root, folder, calls, events, check


def test_argv_timeout_failure_log_and_cancel(setup):
    root, folder, calls, events, check = setup
    result = check(["{python}", "{pack}/run.py", "{needs}", "{project}", "{changed}"],
                   ["demo"], cancelled=lambda: bool(calls))
    entry, = result.values()
    assert entry["status"] == "fail" and entry["output"].endswith("end")
    (argv, options), = calls
    assert argv == [sys.executable, f"{folder}/run.py", sys.executable, str(root), "a;& b.cs"]
    assert options["timeout"] == 37 and options["sandbox_level"] == "full" and not options.get("shell")
    (event, log), = events
    assert event == "check" and log["name"] == "custom_cmd_demo_0"
    assert log["status"] == "fail" and log["seconds"] >= 0 and len(log["output"]) == 500


def test_related_and_missing(setup, monkeypatch):
    root, folder, calls, events, check = setup
    cmd = ["demo", "{related_tests}"]
    assert check(cmd)["custom_cmd_demo_0"]["unchecked"]
    (root / "a;& bTests.cs").touch()
    check(cmd)
    assert calls[0][0][-1] == "a;& bTests.cs"
    monkeypatch.setenv("DEMO_BIN", str(root / "demo.exe"))
    (root / "demo.exe").touch()
    entry = check(cmd)["custom_cmd_demo_0"]
    assert entry["status"] == "skipped" and entry["reason"] == "demo is not installed"
    (folder.parents[1] / "config.json").write_text(json.dumps({"packs": {"programs": {"demo": sys.executable}}}))
    check(["demo"])
    assert len(calls) == 2 and len(events) == 4
    assert check(["demo"], trusted=False)["custom_cmd_demo_0"]["status"] == "error"
    assert len(calls) == 2


@pytest.mark.parametrize("arg", ["--files={changed}", "{related_tests}/x"])
def test_list_placeholder_must_stand_alone(arg):
    with pytest.raises(ValueError, match="command"):
        _check({"name": "x", "command": ["demo", arg]}, 0)

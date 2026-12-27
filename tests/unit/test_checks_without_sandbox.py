"""PK-1: Go and TypeScript checks run without a sandbox when the user allows it."""

import json
import shutil
from types import SimpleNamespace

import pytest

from src.core import config_loader
from src.tools._verification_formatters import run_required_check


@pytest.fixture
def setting(tmp_path, monkeypatch, real_sandbox_setting):
    user = tmp_path / "home" / "config.json"
    user.parent.mkdir()
    monkeypatch.setattr(config_loader, "_USER_CONFIG", user)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: False)
    monkeypatch.setattr("src.tools.verification_tools.shutil.which", lambda tool: f"/tools/{tool}")
    return lambda value: user.write_text(json.dumps({"sandbox": value}))


def fake(monkeypatch, returncode=0, enforced=False, **more):
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=returncode, sandbox_enforced=enforced, stdout="", stderr="", **more)

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", run)
    return calls


@pytest.mark.parametrize("code,status", [(0, "ok"), (1, "fail")])
def test_allowed_gives_the_real_result(setting, monkeypatch, tmp_path, code, status):
    setting("optional")
    calls = fake(monkeypatch, code)
    result = run_required_check(tmp_path, ["go", "vet", "./..."])
    assert (result["status"], result["sandbox_enforced"], result["returncode"]) == (status, False, code)
    assert result["command"] == "go vet ./..."
    argv, kwargs = calls[0]
    assert argv[0] == "/tools/go"  # Windows starts tsc.cmd only by its whole path
    assert kwargs["env"]["GOPROXY"] == "off" and "sandbox_level" not in kwargs


@pytest.mark.parametrize("value", ["required", "wsl", "off", True, None, ["optional"]])
def test_not_allowed_stays_an_error_and_names_the_setting(setting, monkeypatch, tmp_path, value):
    setting(value)
    calls = fake(monkeypatch)
    result = run_required_check(tmp_path, ["go", "vet", "./..."])
    assert (result["status"], result["error"]) == ("error", "verifier_unavailable") and not calls
    assert "optional" in result["hint"]


def test_a_project_cannot_allow_it(setting, monkeypatch, tmp_path):
    monkeypatch.setenv("CODINGAGENT_TRUSTED", "1")
    (tmp_path / ".codingAgent").mkdir()
    (tmp_path / ".codingAgent" / "config.json").write_text('{"sandbox": "optional"}')
    monkeypatch.chdir(tmp_path)
    assert run_required_check(tmp_path, ["go", "vet", "./..."])["status"] == "error"
    assert "sandbox" in config_loader.UNTRUSTED_WORKSPACE_KEYS


def test_secrets_do_not_reach_the_check(setting, monkeypatch, tmp_path):
    setting("optional")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    calls = fake(monkeypatch)
    run_required_check(tmp_path, ["go", "vet", "./..."])
    assert "GEMINI_API_KEY" not in calls[0][1]["env"]


def test_a_sandbox_that_works_is_still_used(setting, monkeypatch, tmp_path):
    setting("optional")
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    calls = fake(monkeypatch, enforced=True)
    assert run_required_check(tmp_path, ["go", "vet", "./..."])["sandbox_enforced"] is True
    assert calls[0][1]["sandbox_level"] == "full"


def test_the_failure_says_what_is_wrong(setting, monkeypatch, tmp_path):
    setting("optional")

    def run(argv, **kwargs):
        return SimpleNamespace(returncode=1, sandbox_enforced=False, stdout="--- FAIL: TestAdd\n", stderr="")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", run)
    assert "TestAdd" in run_required_check(tmp_path, ["go", "test", "./..."])["output"]


@pytest.mark.skipif(not shutil.which("go"), reason="needs Go")
def test_real_go(setting, monkeypatch, tmp_path):
    setting("optional")
    monkeypatch.undo()
    monkeypatch.setattr("src.tools.sandbox_setting._user_value", lambda: "optional")
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: False)
    project = tmp_path / "go"
    project.mkdir()
    (project / "go.mod").write_text("module example.com/x\n\ngo 1.20\n")
    (project / "x.go").write_text("package x\n\nfunc Add(a, b int) int { return a + b }\n")
    test = 'package x\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) {\n\tif Add(1, 2) != %d {\n\t\tt.Fatal("wrong sum")\n\t}\n}\n'
    (project / "x_test.go").write_text(test % 3)
    assert run_required_check(project, ["go", "vet", "./..."])["status"] == "ok"
    assert run_required_check(project, ["go", "test", "./..."])["status"] == "ok"
    (project / "x_test.go").write_text(test % 4)
    result = run_required_check(project, ["go", "test", "./..."])
    assert result["status"] == "fail" and "wrong sum" in result["output"]

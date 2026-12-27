"""FA26-57: a fix that turned a failing test green is kept, also on Windows."""

import json

import pytest

from src.core import config_loader
from src.core.orchestration.graph.validation_authority import ValidationDebtTracker, code_changes, record_tool_validation_outcome
from src.tools._sandbox_windows import windows_wsl_sandbox_requested
from src.tools.sandbox_setting import sandbox_choice

NOTE = "/work/.pytest_cache/v/cache/lastfailed"


@pytest.fixture
def setting(tmp_path, monkeypatch, real_sandbox_setting):
    user = tmp_path / "config.json"
    monkeypatch.setattr(config_loader, "_USER_CONFIG", user)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: False)
    return lambda value: user.write_text(json.dumps({"sandbox": value}))


def _red_then(code, command="go test ./...", **more):
    debt = ValidationDebtTracker()
    debt.record_command(command, passed=False, exit_code=1)
    debt.record_mutation()
    result = {"status": "ok", "command": command, "returncode": code, "sandbox_enforced": False, **more}
    record_tool_validation_outcome(debt, "bash", {"command": command}, {"ok": True, "result": result}, started_at=1)
    return debt


@pytest.mark.parametrize("command", ["go test ./...", "python -m pytest test_calc.py -q", "npm test"])
def test_optional_keeps_the_fix(setting, command):
    setting("optional")
    assert not _red_then(0, command).unpaid_debt()


@pytest.mark.parametrize("value", ["required", "wsl", "off", True, None])
def test_everything_else_is_as_before(setting, value):
    setting(value)
    assert _red_then(0).unpaid_debt()


@pytest.mark.parametrize("code,more", [(1, {}), (0, {"status": "error"}), (0, {"error": "x"}), (0, {"requires_approval": True}), (0, {"skipped": True})])
def test_a_check_that_did_not_pass_never_counts(setting, code, more):
    setting("optional")
    assert _red_then(code, **more).unpaid_debt()


def test_a_change_after_the_pass_needs_a_new_run(setting):
    setting("optional")
    debt = _red_then(0)
    debt.record_mutation()
    assert debt.unpaid_debt()


def test_the_final_check_pays_too(setting):
    results = {"go_test": {"status": "ok", "command": "go test ./...", "returncode": 0, "sandbox_enforced": False}}
    for value, left in (("required", 1), ("optional", 0)):
        setting(value)
        debt = _red_then(1)
        debt.mark_debt_paid_by_verifier(results, started_at=1)
        assert len(debt.unpaid_debt()) == left


def test_a_broken_config_means_required(setting, tmp_path):
    (tmp_path / "config.json").write_text("{broken")
    assert sandbox_choice() == "required"


def test_wsl_comes_from_the_config_and_the_variable_still_wins(setting, monkeypatch):
    monkeypatch.delenv("CODINGAGENT_WINDOWS_WSL_SANDBOX", raising=False)
    setting("wsl")
    assert windows_wsl_sandbox_requested()
    monkeypatch.setenv("CODINGAGENT_WINDOWS_WSL_SANDBOX", "0")
    assert not windows_wsl_sandbox_requested()


def test_the_note_of_pytest_is_no_change_of_the_code():
    assert code_changes("python -m pytest test_calc.py -q", [NOTE]) == []
    assert code_changes("pytest", [NOTE, "/work/a.py"]) == [NOTE, "/work/a.py"]
    for command in ("rm .pytest_cache/v/cache/lastfailed", "pytest; rm x", "python clean.py", "ruff check .", "", "pytest || true"):
        assert code_changes(command, [NOTE]) == [NOTE], command

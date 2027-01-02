"""HL-3: the ticket loop checks the work; the word of the model does not count."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest

from src.cli.ticket_checks import CheckResult, run_checks
from src.cli.ticket_loop import run_ticket_loop
from src.tools import command_approval, tools_config
from src.tools.todo_tools import _load_todo_json, manage_todo

CHECK = "python -m pytest -q test_part.py"


@pytest.fixture(autouse=True)
def ticketing_plugin_enabled(monkeypatch):
    """AU-3 seam: ``manage_todo``'s create accepts ticket dicts only when
    the ticketing plugin is named in ``plugin_tools``.  These driver tests
    create ticket dicts in-process, so enable it file-wide; plain-string
    behavior is identical in both modes.  The real ``get`` is wrapped so
    other config keys keep their real values.
    """
    from src.core import config_loader

    real_get = config_loader.get

    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return ["src.plugins.ticketing"]
        return real_get(key, default, *args, **kwargs)

    monkeypatch.setattr(config_loader, "get", fake_get)


def _args(workdir: Path, **overrides: Any) -> SimpleNamespace:
    base = dict(workdir=str(workdir), goal_file=None, approve=None, approve_bash=None, retries=2, max_blocks=1,
                max_tickets=0, timeout=5, provider=None, model=None, dry_run=False)
    return SimpleNamespace(**{**base, **overrides})


def _ticket(workdir: Path, **fields: Any) -> None:
    manage_todo("create", str(workdir), steps=[{"description": "part", **fields}])


class _Checks:
    """Answers one round of checks after the other; the last answer stays."""

    def __init__(self, *rounds: bool) -> None:
        self.rounds = list(rounds)
        self.commands: List[List[str]] = []

    def __call__(self, commands: Any, workdir: str) -> List[CheckResult]:
        self.commands.append(list(commands))
        passed = self.rounds.pop(0) if len(self.rounds) > 1 else self.rounds[0]
        return [CheckResult(c, passed, "" if passed else "E   assert 1 == 2") for c in commands]


def _status(workdir: Path) -> str:
    return str(_load_todo_json(str(workdir))[0].get("status"))


def test_ticked_off_but_the_command_fails_is_not_done(tmp_path: Path) -> None:
    _ticket(tmp_path, verify=[CHECK])
    prompts: List[str] = []

    def spawn(cmd: List[str], cwd: str, timeout: float) -> int:
        prompts.append(cmd[cmd.index("--task") + 1])
        manage_todo("check", cwd, step_id=0)
        return 0

    assert run_ticket_loop(_args(tmp_path), spawn_fn=spawn, check_fn=_Checks(False)) == 1
    assert _status(tmp_path) == "blocked"
    assert CHECK in prompts[1] and "assert 1 == 2" in prompts[1], "the next attempt sees what failed"


def test_an_error_exit_with_passing_commands_is_done(tmp_path: Path) -> None:
    _ticket(tmp_path, verify=[CHECK])
    assert run_ticket_loop(_args(tmp_path), spawn_fn=lambda *a: 1, check_fn=_Checks(False, True)) == 0
    assert _status(tmp_path) == "verified"


def test_a_check_that_passed_before_the_work_proves_nothing(tmp_path: Path) -> None:
    _ticket(tmp_path, verify=[CHECK])
    assert run_ticket_loop(_args(tmp_path), spawn_fn=lambda *a: 0, check_fn=_Checks(True)) == 1
    assert _status(tmp_path) == "blocked"


@pytest.mark.parametrize(("exit_code", "expected"), [(1, 1), (0, 0)])
def test_without_commands_the_run_must_end_well_too(tmp_path: Path, exit_code: int, expected: int) -> None:
    _ticket(tmp_path)

    def spawn(cmd: List[str], cwd: str, timeout: float) -> int:
        manage_todo("check", cwd, step_id=0)
        return exit_code

    assert run_ticket_loop(_args(tmp_path), spawn_fn=spawn, check_fn=_Checks(True)) == expected


def test_the_run_cannot_change_its_own_checks(tmp_path: Path) -> None:
    _ticket(tmp_path, verify=[CHECK])
    checks = _Checks(False)

    def spawn(cmd: List[str], cwd: str, timeout: float) -> int:
        manage_todo("create", cwd, steps=[{"description": "part", "verify": ["python -c 'print(1)'"]}])
        manage_todo("check", cwd, step_id=0)
        return 0

    assert run_ticket_loop(_args(tmp_path), spawn_fn=spawn, check_fn=checks) == 1
    assert all(commands == [CHECK] for commands in checks.commands)


def test_real_commands_run_and_only_the_listed_ones(tmp_path: Path) -> None:
    (tmp_path / "test_part.py").write_text("def test_it():\n    assert 1 == 2\n", encoding="utf-8")
    before = (tools_config.is_autonomous(), command_approval.get_autonomous_approve_commands())
    failed = run_checks([CHECK], str(tmp_path))
    assert [r.passed for r in failed] == [False] and "assert 1 == 2" in failed[0].output
    # A different SIZE as well as content: pytest's assertion-rewrite cache
    # keys on int(mtime) + size, so a same-size rewrite inside one wall-clock
    # second reuses the old bytecode (the gate flake of 2026-12-29; the check
    # below still demands a real pass on the rewritten file).
    (tmp_path / "test_part.py").write_text(
        "def test_it():\n    assert 1 == 1\n    assert 2 == 2\n", encoding="utf-8"
    )
    assert [r.passed for r in run_checks([CHECK], str(tmp_path))] == [True]
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")
    assert [r.passed for r in run_checks(["rm -rf ."], str(tmp_path))] == [False]
    assert (tmp_path / "keep.txt").exists()
    assert (tools_config.is_autonomous(), command_approval.get_autonomous_approve_commands()) == before


def test_the_ledger_records_exit_code_and_checks(tmp_path: Path) -> None:
    _ticket(tmp_path, verify=[CHECK])
    run_ticket_loop(_args(tmp_path), spawn_fn=lambda *a: 1, check_fn=_Checks(False, True))
    ledger = json.loads((tmp_path / ".codingAgent/ticket_loop_ledger.json").read_text(encoding="utf-8"))
    assert ledger["runs"]["T-001"][-1] == {"exit_code": 1, "passed": True}

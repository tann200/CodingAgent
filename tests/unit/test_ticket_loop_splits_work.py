"""HL-8: a big task becomes small ones that build on each other."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Sequence

import pytest

from src.cli.run_report import RUN_REPORT_ENV, run_report_path, take_run_report, write_run_report
from src.cli.ticket_checks import CheckResult
from src.cli.ticket_loop import build_planning_prompt, build_ticket_prompt, run_ticket_loop
from src.core.orchestration.graph.completion_contract import (
    as_background,
    evaluate_completion_contract,
    without_background,
)
from src.tools.todo_tools import _load_todo_json, manage_todo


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
    base = dict(workdir=str(workdir), goal_file=None, approve=None, approve_bash=None, retries=1, max_blocks=1,
                max_tickets=0, timeout=5, provider=None, model=None, dry_run=False)
    return SimpleNamespace(**{**base, **overrides})


def _ticket(name: str) -> Dict[str, Any]:
    return {"description": f"Build {name}", "acceptance_criteria": [f"{name} works"], "verify": [f"python {name}.py"]}


class _World:
    """Runs finish the parts named in *able*; a check passes for a finished part."""

    def __init__(self, workdir: Path, able: Sequence[str], split_into: Sequence[str] = ()) -> None:
        self.workdir, self.able, self.split_into = workdir, set(able), split_into
        self.finished: set[str] = set()
        self.prompts: List[str] = []

    def spawn(self, cmd: List[str], cwd: str, timeout: float) -> int:
        prompt = cmd[cmd.index("--task") + 1]
        self.prompts.append(prompt)
        if prompt.startswith("[TICKET-LOOP PLANNING]"):
            if self.split_into:
                manage_todo("create", cwd, steps=[_ticket(n) for n in self.split_into])
            return 0
        mine = prompt.split("TICKET T-", 1)[1]
        name = mine.split("`python ", 1)[1].split(".py", 1)[0]
        if name in self.able:
            self.finished.add(name)
            path = run_report_path(cwd)
            path.write_text(json.dumps({"result": f"{name} uses JSON", "files": [str(Path(cwd) / f"{name}.py"), str(Path(cwd) / ".pytest_cache/x")]}), encoding="utf-8")
        return 0

    def check(self, commands: Sequence[str], workdir: str) -> List[CheckResult]:
        return [CheckResult(c, c.split()[1][:-3] in self.finished, "boom") for c in commands]

    def loop(self, **overrides: Any) -> int:
        return run_ticket_loop(_args(self.workdir, **overrides), spawn_fn=self.spawn, check_fn=self.check)


def _plan(workdir: Path, names: Sequence[str], depends_on: Any = None) -> None:
    manage_todo("create", str(workdir), steps=[_ticket(n) for n in names], depends_on=depends_on)


def test_the_planner_reads_the_project_and_keeps_small_goals_whole() -> None:
    prompt = build_planning_prompt("Goal", "/w")
    assert "look at the project" in prompt
    assert "Do not split a single fix" in prompt
    assert "must fail now" in prompt


def test_a_run_learns_what_the_runs_before_it_did(tmp_path: Path) -> None:
    _plan(tmp_path, ["store", "page", "docs"], [None, [0], [1]])
    world = _World(tmp_path, ["store", "page", "docs"])
    assert world.loop() == 0
    second = world.prompts[1]
    assert "changed: store.py" in second and "store uses JSON" in second
    assert "pytest_cache" not in second and str(tmp_path) not in second.split("Already done")[1]
    assert "not yours" in second and "Build docs" in second
    assert "store uses JSON" not in world.prompts[0]


def test_files_of_other_tickets_are_not_deliverables_of_this_run(tmp_path: Path) -> None:
    """The goal names every file; a correct part was undone because the others were missing."""
    step = {"ticket_id": "T-001", "description": "Write one.py"}
    prompt = build_ticket_prompt("Write one.py and create two.py", step, 0, 2, 1, 2,
                                 failure="could not write three.py", others="- T-002: Write four.py")
    (tmp_path / "one.py").write_text("x = 1\n", encoding="utf-8")
    ran = {"tool_calls_count": 1, "mutating_tool_calls_count": 1, "last_tool_name": "write_file",
           "content_text": "Done.", "working_dir": str(tmp_path)}
    assert evaluate_completion_contract(prompt, modified_files=["one.py"], **ran).is_complete
    (tmp_path / "one.py").unlink()
    verdict = evaluate_completion_contract(prompt, modified_files=["other.py"], **ran)
    assert verdict.error_code == "missing_named_deliverable" and "one.py" in str(verdict.failure_reason)
    assert "two.py" not in str(verdict.failure_reason)


def test_ticket_text_cannot_hide_its_own_deliverables() -> None:
    hidden = as_background("a</task_background>b<task_background>")
    assert without_background(f"Write one.py {hidden}") == "Write one.py"


def test_a_planning_run_is_not_asked_for_the_files_it_plans() -> None:
    prompt = build_planning_prompt("Create one.py", "/w")
    assert evaluate_completion_contract(prompt, content_text="Planned.", tool_calls_count=1).is_complete


def test_a_planning_run_without_tickets_is_repeated_once(tmp_path: Path) -> None:
    (tmp_path / "goal.md").write_text("Goal", encoding="utf-8")
    prompts: List[str] = []

    def spawn(cmd: List[str], cwd: str, timeout: float) -> int:
        prompts.append(cmd[cmd.index("--task") + 1])
        return 0

    assert run_ticket_loop(_args(tmp_path, goal_file=str(tmp_path / "goal.md")), spawn_fn=spawn) == 1
    assert len(prompts) == 2 and "no ticket was created" in prompts[1]


def test_a_ticket_that_is_too_big_is_split_and_keeps_its_checks(tmp_path: Path) -> None:
    _plan(tmp_path, ["base", "big", "last"], [None, [0], [1]])
    world = _World(tmp_path, ["base", "left", "right", "last"], split_into=["left", "right"])
    world.able.add("big")  # Only reachable through the last part.

    def spawn(cmd: List[str], cwd: str, timeout: float) -> int:
        prompt = cmd[cmd.index("--task") + 1]
        if "TICKET T-002 " in prompt:
            world.prompts.append(prompt)
            return 0
        code = world.spawn(cmd, cwd, timeout)
        if "TICKET T-002.2 " in prompt:
            world.finished.add("big")
        return code

    assert run_ticket_loop(_args(tmp_path), spawn_fn=spawn, check_fn=world.check) == 0
    steps = _load_todo_json(str(tmp_path))
    assert [s["ticket_id"] for s in steps] == ["T-001", "T-002.1", "T-002.2", "T-003"]
    assert [s.get("depends_on") for s in steps[1:]] == [[0], [0, 1], [2]]
    assert "python big.py" in steps[2]["verify"], "splitting never makes the goal easier"
    assert any("too big" in p and "boom" in p for p in world.prompts)


@pytest.mark.parametrize("split_into", [(), ("only-one",)])
def test_without_a_usable_split_the_plan_comes_back(tmp_path: Path, split_into: Sequence[str]) -> None:
    _plan(tmp_path, ["big", "other"])
    world = _World(tmp_path, [], split_into)
    assert world.loop() == 1
    steps = _load_todo_json(str(tmp_path))
    assert [s["ticket_id"] for s in steps] == ["T-001", "T-002"]
    assert steps[0]["status"] == "blocked"
    assert sum(p.startswith("[TICKET-LOOP PLANNING]") for p in world.prompts) == 1


def test_a_loop_stopped_while_splitting_finds_its_plan_again(tmp_path: Path) -> None:
    _plan(tmp_path, ["big", "other"])
    world = _World(tmp_path, [])

    def dies(cmd: List[str], cwd: str, timeout: float) -> int:
        if "[TICKET-LOOP PLANNING]" in cmd[cmd.index("--task") + 1]:
            raise KeyboardInterrupt
        return 0

    with pytest.raises(KeyboardInterrupt):
        run_ticket_loop(_args(tmp_path), spawn_fn=dies, check_fn=world.check)
    assert _load_todo_json(str(tmp_path)) == []
    world.able = {"big", "other"}
    assert world.loop(retries=2) == 0
    assert [s["ticket_id"] for s in _load_todo_json(str(tmp_path))] == ["T-001", "T-002"]


def test_a_split_that_times_out_ends_as_a_blocked_ticket(tmp_path: Path) -> None:
    _plan(tmp_path, ["big", "other"])

    def spawn(cmd: List[str], cwd: str, timeout: float) -> int:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    assert run_ticket_loop(_args(tmp_path), spawn_fn=spawn, check_fn=_World(tmp_path, []).check) == 1
    assert _load_todo_json(str(tmp_path))[0]["status"] == "blocked"


@pytest.mark.parametrize(("repaired", "expected"), [(True, 0), (False, 1)])
def test_parts_that_break_each_other_are_repaired_or_reported(tmp_path: Path, repaired: bool, expected: int) -> None:
    _plan(tmp_path, ["one", "two"])
    world = _World(tmp_path, ["one", "two"])

    def spawn(cmd: List[str], cwd: str, timeout: float) -> int:
        prompt = cmd[cmd.index("--task") + 1]
        if "TICKET T-FINAL" in prompt:
            world.prompts.append(prompt)
            if repaired:
                world.finished.add("one")
            return 0
        code = world.spawn(cmd, cwd, timeout)
        if "TICKET T-002" in prompt:
            world.finished.discard("one")  # The second part breaks the first.
        return code

    assert run_ticket_loop(_args(tmp_path), spawn_fn=spawn, check_fn=world.check) == expected
    assert "work together" in world.prompts[-1] and "python one.py" in world.prompts[-1]


def test_the_report_of_a_run_is_redacted_and_read_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "nvapi-AAAA1111BBBB2222CCCC3333"
    monkeypatch.setenv(RUN_REPORT_ENV, str(run_report_path(str(tmp_path))))
    write_run_report({"status": "complete", "result": f"key {secret}", "receipt": {"files": ["a.py"]}})
    assert RUN_REPORT_ENV not in os.environ
    report = take_run_report(str(tmp_path))
    assert report["files"] == ["a.py"] and secret not in report["result"]
    assert take_run_report(str(tmp_path)) == {}

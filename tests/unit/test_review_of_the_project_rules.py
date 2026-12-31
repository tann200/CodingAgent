"""What the review of S9 found (2026-12-31): a rule from AGENTS.md must not stop all work, and only what is new counts."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core.security.change_review import rule_enforcement as enforcement
from src.core.security.change_review import rules


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    root = tmp_path / "shop"
    root.mkdir()
    return root


def _run(root: Path) -> Any:
    return SimpleNamespace(working_dir=str(root), _current_task_id="t")


def _changed(monkeypatch: pytest.MonkeyPatch, *files: tuple[str, str | None]) -> None:
    monkeypatch.setattr("src.core.orchestration.graph.untried_conditions.files_of_the_run", lambda _run: list(files))


def _calls(*calls: tuple[str, dict[str, Any], int]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for number, (name, arguments, code) in enumerate(calls):
        function = {"name": name, "arguments": json.dumps(arguments)}
        history.append({"role": "assistant", "tool_calls": [{"id": str(number), "function": function}]})
        history.append({"role": "tool", "tool_call_id": str(number), "content": json.dumps({"ok": code == 0, "returncode": code})})
    return history


def test_ordinary_sentences_of_agents_md_do_not_stop_the_work(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (project / "AGENTS.md").write_text(
        "- Never change tests to make them pass\n- Never edit generated files\n- Run the tests before you finish\n"
        "- Never change `legacy/`\n- Never use `console.log(` in code\n", encoding="utf-8",
    )
    assert enforcement.import_rules(project)["enforceable"] == 2
    _changed(monkeypatch)
    assert enforcement.open_rule_requests(_run(project), []) == []
    assert rules.rule_refusal(_run(project), "write_file", {"path": "src/a.py"}) is None
    assert rules.rule_refusal(_run(project), "write_file", {"path": "legacy/a.py"}) is not None
    (project / "a.js").write_text("console.log(1)\n", encoding="utf-8")
    _changed(monkeypatch, ("a.js", None))
    assert "console.log(1)" in enforcement.open_rule_requests(_run(project), [])[0]


def test_a_command_of_a_file_needs_its_own_yes(project: Path) -> None:
    (project / "AGENTS.md").write_text("- Run `npm run check` before you are done\n", encoding="utf-8")
    enforcement.import_rules(project)
    assert rules.rules_of(project)[0]["kind"] == rules.ADVICE
    rules.remove_rule(project, rules.rules_of(project)[0]["text"])
    enforcement.import_rules(project, commands=("npm run check",))
    assert rules.rules_of(project)[0]["kind"] == rules.COMMAND_PASSES


def test_only_new_code_is_measured(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = "@app.get('/old')\ndef old():\n" + "    x = 1\n" * 80
    new = "@app.get('/new')\ndef new():\n" + "    x = 1\n" * 80
    (project / "m.py").write_text(old + "\ny = 2\n", encoding="utf-8")
    _changed(monkeypatch, ("m.py", old))
    rules.add_rule(project, "size", kind=rules.SIZE)
    rules.add_rule(project, "address", kind=rules.NEW_ADDRESS_NEEDS_TEST)
    assert enforcement.open_rule_requests(_run(project), []) == []
    (project / "m.py").write_text(old + "\n" + new, encoding="utf-8")
    said = " ".join(enforcement.open_rule_requests(_run(project), []))
    assert "function new" in said and "/new" in said and "function old" not in said and "/old" not in said


@pytest.mark.parametrize(
    "calls, is_open",
    [
        ([("bash", {"command": "npm test"}, 0)], False),
        ([("bash", {"command": "cd web && npm  test"}, 0)], False),
        ([("bash", {"command": "npm test"}, 1)], True),
        ([("bash", {"command": "echo npm test"}, 0)], True),
        ([("bash", {"command": "npm test || true"}, 0)], True),
        ([("bash", {"command": "npm test"}, 0), ("write_file", {"path": "a.js"}, 0)], True),
        ([("bash", {"command": "npm test"}, 0), ("bash", {"command": "npm test"}, 1)], True),
    ],
)
def test_the_command_has_to_pass_after_the_last_edit(
    project: Path, monkeypatch: pytest.MonkeyPatch, calls: list[Any], is_open: bool
) -> None:
    _changed(monkeypatch)
    rules.add_rule(project, "test", kind=rules.COMMAND_PASSES, check={"command": "npm test"})
    assert bool(enforcement.open_rule_requests(_run(project), _calls(*calls))) is is_open


@pytest.mark.parametrize(
    "command, found",
    [("npm install", ""), ("pip install -r requirements.txt", ""), ("pip install -e .", ""), ("npm install && npm test", ""),
     ("npm i left-pad", "left-pad"), ("pip install -U flask", "flask"), ("npm install --save-dev vitest", "vitest")],
)
def test_installing_what_is_there_is_no_new_package(project: Path, monkeypatch: pytest.MonkeyPatch, command: str, found: str) -> None:
    _changed(monkeypatch)
    rules.add_rule(project, "packages", kind=rules.NO_NEW_PACKAGE)
    said = enforcement.open_rule_requests(_run(project), _calls(("bash", {"command": command}, 0)))
    assert (found in said[0]) if found else said == []

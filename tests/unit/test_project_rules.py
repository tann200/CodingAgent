"""S9: the rules of a project, enforced or advice.

A rule is a sentence and, where possible, a check.  A file that must not
change is refused in ``Orchestrator.execute_tool`` before the edit, with the
rule as the reason, and shell commands are covered by the check of changed
files after them.  The other kinds are steps in ``quality_steps``: an open
one ends as **Not finished**.  A sentence becomes a check with one call to
the model and the user sees it before it counts.  ``AGENTS.md`` and the like
count only after a yes, with a hash of the file.  A run with a broken rule
never says "done".
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

from src.core.orchestration.graph import quality_steps
from src.core.orchestration.graph.quality_steps import accept_or_ask, missing_steps
from src.core.orchestration.orchestrator import Orchestrator
from src.core.security.change_review import rule_enforcement, rules
from src.core.security.change_review.rules import (
    ADVICE,
    COMMAND_PASSES,
    NEW_ADDRESS_NEEDS_TEST,
    NEVER_CHANGE,
    NO_NEW_PACKAGE,
    NO_NEW_TEXT,
    SIZE,
)


@pytest.fixture
def prefs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(path))
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    return path


@pytest.fixture(autouse=True)
def _default_settings(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    settings: Dict[str, Any] = {}
    from src.core import config_loader

    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: settings.get(key, default))
    return settings


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "shop"
    (project / "legacy").mkdir(parents=True)
    (project / "legacy" / "a.py").write_text("old = 1\n", encoding="utf-8")
    (project / "src").mkdir(parents=True)
    (project / "src" / "a.py").write_text("x\n", encoding="utf-8")
    return project


def _run(root: Path, files: Dict[str, tuple[Optional[str], str]], task: str = "t1") -> Any:
    """A run that changed *files* from the first to the second text."""
    snapshots = []
    for name, (before, after) in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(after, encoding="utf-8")
        snapshots.append(SimpleNamespace(path=name, content=before or "", exists=before is not None))
    manager = SimpleNamespace(_load_snapshot_data=lambda step: (snapshots, {}))
    return SimpleNamespace(
        rollback_manager=manager, _step_snapshot_id="step_1", working_dir=str(root), _current_task_id=task
    )


def _history(*calls: tuple[str, Dict[str, Any], Dict[str, Any]]) -> list:
    out: list = [{"role": "user", "content": "Fix it"}]
    for n, (name, arguments, reply) in enumerate(calls):
        function = {"name": name, "arguments": json.dumps(arguments)}
        out.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}", "function": function}]})
        out.append({"role": "tool", "tool_call_id": f"c{n}", "name": name, "content": json.dumps(reply)})
    return out


def _edit(path: str = "src/a.py", ok: bool = True) -> tuple:
    return "edit_file_atomic", {"path": path}, {"ok": ok, "result": {"status": "ok"}}


def _shell(command: str, code: int = 0) -> tuple:
    return "bash", {"command": command}, {"ok": True, "result": {"status": "ok", "returncode": code}}


NEVER_LEGACY = "Never change files below `legacy/`."


# ---------------------------------------------------------------------------
# 1. Each kind has a test through execute_tool or missing_steps.
# ---------------------------------------------------------------------------


def test_a_file_that_must_not_change_is_refused_before_the_edit(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, NEVER_LEGACY, kind=NEVER_CHANGE, check={"paths": ["legacy/"]})
    orch = Orchestrator(working_dir=str(project))
    refused = orch.execute_tool({"name": "write_file", "arguments": {"path": "legacy/a.py", "content": "new = 2\n"}})
    assert refused["ok"] is False
    assert "must not change" in refused["error"] and "legacy/" in refused["error"]
    assert (project / "legacy" / "a.py").read_text(encoding="utf-8") == "old = 1\n", "refused before the edit"
    # a rename into the protected folder changes it too
    rename = orch.execute_tool({"name": "rename_file", "arguments": {"path": "src/a.py", "new_path": "legacy/a.py"}})
    assert rename["ok"] is False and "must not change" in rename["error"]
    # a file the rule does not name is not refused by the rule
    other = orch.execute_tool({"name": "write_file", "arguments": {"path": "src/b.py", "content": "y = 1\n"}})
    assert "must not change" not in str(other.get("error", ""))


def test_a_refused_edit_is_also_refused_through_the_shell(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, NEVER_LEGACY, kind=NEVER_CHANGE, check={"paths": ["legacy/"]})
    run = _run(project, {"legacy/a.py": ("old = 1\n", "old = 1\nchanged = 2\n")})
    history = _history(_shell("echo changed >> legacy/a.py"))
    text = missing_steps(run, history, 20, 120, steps=("rules",))
    assert text and "Not finished" in text and "legacy/" in text


def test_a_command_that_must_pass_is_asked_before_done(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, "Run `python -m pytest -q` before done", kind=COMMAND_PASSES, check={"command": "python -m pytest -q"})
    run = _run(project, {"src/a.py": ("x\n", "x = 1\n")})
    open_text = rule_enforcement.rule_steps(run, _history(_edit()))
    assert open_text and "python -m pytest -q" in open_text, "the command is shown in full"
    done = rule_enforcement.rule_steps(run, _history(_edit(), _shell("python -m pytest -q")))
    assert done is None, "a command that passed is not asked again"
    failed = rule_enforcement.rule_steps(run, _history(_edit(), _shell("python -m pytest -q", code=1)))
    assert failed and "python -m pytest -q" in failed, "a command that failed is still open"


def test_text_not_allowed_in_new_lines_is_checked(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, "No `TODO` in new lines", kind=NO_NEW_TEXT, check={"pattern": "TODO"})
    run = _run(project, {"src/a.py": ("x\n", "x = 1\n# TODO: finish this\n")})
    text = rule_enforcement.rule_steps(run, _history(_edit()))
    assert text and "TODO" in text and "src/a.py" in text
    clean = _run(project, {"src/a.py": ("x\n", "x = 1\ny = 2\n")}, task="t2")
    assert rule_enforcement.rule_steps(clean, _history(_edit("src/a.py"))) is None


def test_a_new_address_needs_a_test(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, "A new address needs a test", kind=NEW_ADDRESS_NEEDS_TEST)
    run = _run(project, {"src/app.py": ("x\n", 'x = 1\n\n@app.route("/orders")\ndef orders():\n    return []\n')})
    text = rule_enforcement.rule_steps(run, _history(_edit("src/app.py")))
    assert text and "/orders" in text
    (project / "tests").mkdir()
    (project / "tests" / "test_orders.py").write_text('def test_orders():\n    assert get("/orders") == []\n', encoding="utf-8")
    covered = _run(project, {"src/app.py": ("x\n", 'x = 1\n\n@app.route("/orders")\ndef orders():\n    return []\n')}, task="t2")
    assert rule_enforcement.rule_steps(covered, _history(_edit("src/app.py"))) is None, "a test that names the address covers it"


def test_most_lines_of_a_new_file_is_checked(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, "New files at most 50 lines", kind=SIZE, check={"max_file_lines": 50})
    big = "".join(f"line_{i} = {i}\n" for i in range(80))
    run = _run(project, {"src/big.py": (None, big)})
    text = rule_enforcement.rule_steps(run, _history(_edit("src/big.py")))
    assert text and "50" in text and "src/big.py" in text
    small = _run(project, {"src/small.py": (None, "a = 1\nb = 2\n")}, task="t2")
    assert rule_enforcement.rule_steps(small, _history(_edit("src/small.py"))) is None


def test_no_new_package_without_asking_is_checked(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    (project / "pyproject.toml").write_text('[project]\nname = "shop"\ndependencies = []\n', encoding="utf-8")
    rules.add_rule(project, "No new package without asking", kind=NO_NEW_PACKAGE)
    run = _run(project, {"pyproject.toml": ('[project]\nname = "shop"\ndependencies = []\n', '[project]\nname = "shop"\ndependencies = ["requests>=2.0"]\n')})
    text = rule_enforcement.rule_steps(run, _history())
    assert text and "package" in text.lower()
    installed = _run(project, {"src/a.py": ("x\n", "x = 1\n")}, task="t2")
    via_shell = rule_enforcement.rule_steps(installed, _history(_shell("pip install flask")))
    assert via_shell and "flask" in via_shell
    same = _run(project, {"src/a.py": ("x\n", "x = 1\n")}, task="t3")
    assert rule_enforcement.rule_steps(same, _history(_edit())) is None, "no new package, nothing asked"


def test_advice_is_listed_and_never_enforced(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, NEVER_LEGACY, kind=NEVER_CHANGE, check={"paths": ["legacy/"]})
    rules.add_rule(project, "Write clear commit messages")
    listing = rules.rules_listing(project)
    assert "Write clear commit messages" in listing and "advice" in listing.lower()
    assert "enforced" in listing.lower() and "Never change files below" in listing
    run = _run(project, {"src/a.py": ("x\n", "x = 1\n")})
    assert rule_enforcement.rule_steps(run, _history(_edit())) is None, "advice alone asks nothing"


# ---------------------------------------------------------------------------
# 2. A run with an open rule never says done.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_run_with_an_open_rule_never_says_done(prefs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, NEVER_LEGACY, kind=NEVER_CHANGE, check={"paths": ["legacy/"]})
    run = _run(project, {"legacy/a.py": ("old = 1\n", "old = 1\nchanged = 2\n")})

    async def no_opinion(*_args: Any, **_kwargs: Any) -> Optional[str]:
        return None

    async def no_review(*_args: Any, **_kwargs: Any) -> Optional[str]:
        return None

    monkeypatch.setattr(quality_steps, "after_review", no_opinion)
    monkeypatch.setattr(quality_steps, "_review", no_review)
    verdict = await accept_or_ask({"ok": True, "task_type": "mutating"}, run, task="Fix it", history=[], turns_taken=20, turn_limit=120)
    assert verdict["ok"] is False and verdict["error_code"] == "quality_steps_missing"
    assert "Not finished" in verdict["error"] and "legacy/" in verdict["error"]


# ---------------------------------------------------------------------------
# 3. A broken rule never says done either — the check cannot run.
# ---------------------------------------------------------------------------


def test_a_broken_check_is_open_and_the_edit_is_refused(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, "No `TODO` in new lines", kind=NO_NEW_TEXT, check={"pattern": "[unclosed"})
    run = _run(project, {"src/a.py": ("x\n", "x = 1\n")})
    text = rule_enforcement.rule_steps(run, _history(_edit()))
    assert text and "broken" in text.lower()
    # a never_change rule with a broken check fails closed: the edit is refused
    rules.add_rule(project, "Never change files below legacy/", kind=NEVER_CHANGE, check={"paths": "legacy/"})
    orch = Orchestrator(working_dir=str(project))
    refused = orch.execute_tool({"name": "write_file", "arguments": {"path": "legacy/a.py", "content": "z\n"}})
    assert refused["ok"] is False and "broken" in refused["error"].lower()


# ---------------------------------------------------------------------------
# 4. Upper and lower case, ``..``, renames — the trap list.
# ---------------------------------------------------------------------------


def test_case_and_dotdot_are_no_escape() -> None:
    assert rules._path_matches("LEGACY/A.py", ["legacy/"]) is True
    assert rules._path_matches("legacy/a.py", ["*.lock"]) is False
    assert rules._path_matches("src/app.lock", ["*.lock"]) is True
    assert rules._path_matches("legacy/deep/x.py", ["legacy/**"]) is True


def test_a_protected_file_is_refused_through_case_and_dotdot(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, NEVER_LEGACY, kind=NEVER_CHANGE, check={"paths": ["legacy/"]})
    orch = Orchestrator(working_dir=str(project))
    upper = orch.execute_tool({"name": "edit_file", "arguments": {"path": "LEGACY/A.py", "old_string": "old = 1", "new_string": "old = 2"}})
    assert upper["ok"] is False and "must not change" in upper["error"]
    dotdot = orch.execute_tool({"name": "edit_file", "arguments": {"path": "src/../legacy/a.py", "old_string": "old = 1", "new_string": "old = 2"}})
    assert dotdot["ok"] is False and "must not change" in dotdot["error"]


# ---------------------------------------------------------------------------
# 5. A sentence becomes a check with one model call; the user sees it first.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_sentence_becomes_a_check_with_one_model_call(prefs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []

    async def fake_ask(_orch: Any, prompt: str) -> str:
        calls.append(prompt)
        return '{"kind": "never_change", "check": {"paths": ["legacy/"]}}'

    monkeypatch.setattr(rule_enforcement, "_ask_once", fake_ask)
    proposal = await rule_enforcement.propose_rule(SimpleNamespace(), "never touch anything under legacy/")
    assert len(calls) == 1, "one call to the model"
    assert proposal["kind"] == NEVER_CHANGE and proposal["enforced"] is True
    assert proposal["check"] == {"paths": ["legacy/"]}
    assert "Enforced before each edit" in proposal["shown"], "the user sees it before it counts"

    async def advice_answer(_orch: Any, _prompt: str) -> str:
        return '{"kind": "advice"}'

    monkeypatch.setattr(rule_enforcement, "_ask_once", advice_answer)
    plain = await rule_enforcement.propose_rule(SimpleNamespace(), "be kind to reviewers")
    assert plain["kind"] == ADVICE and plain["enforced"] is False

    async def broken_answer(_orch: Any, _prompt: str) -> str:
        return "not json at all"

    monkeypatch.setattr(rule_enforcement, "_ask_once", broken_answer)
    broken = await rule_enforcement.propose_rule(SimpleNamespace(), "whatever")
    assert broken["kind"] == ADVICE, "what does not fit stays advice; nothing is forced into a kind"


def test_a_rule_is_stored_with_its_check(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    stored = rules.add_rule(project, NEVER_LEGACY, kind=NEVER_CHANGE, check={"paths": ["legacy/"]}, source="user")
    assert stored["kind"] == NEVER_CHANGE and stored["check"] == {"paths": ["legacy/"]}
    assert rules.rules_of(project)[0]["text"] == NEVER_LEGACY
    assert rules.remove_rule(project, NEVER_LEGACY) is True
    assert rules.rules_of(project) == []
    assert rules.remove_rule(project, NEVER_LEGACY) is False, "removing twice says so"


# ---------------------------------------------------------------------------
# 6. AGENTS.md and the like: only after a yes, with a hash of the file.
# ---------------------------------------------------------------------------

_AGENTS_MD = """# Rules

- Never change files below `legacy/`.
- No new package without asking.
- Run `python -m pytest -q` before done.
- No `TODO` in new lines.
- Write clear commit messages.
- Prefer small functions.
- You may skip the style guide.
- It is good to comment your code.
- Consider using type hints.
"""


def test_found_rules_counts_what_can_be_enforced(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    (project / "AGENTS.md").write_text(_AGENTS_MD, encoding="utf-8")
    found = rule_enforcement.found_rules(project)
    assert found is not None and found["file"] == "AGENTS.md" and len(found["rules"]) == 9
    kinds = {rule["kind"] for rule in found["rules"] if rule["kind"] != ADVICE}
    assert kinds == {NEVER_CHANGE, NO_NEW_PACKAGE, COMMAND_PASSES, NO_NEW_TEXT}
    assert found["enforceable"] == 4
    prompt = rule_enforcement.import_prompt(found)
    assert "Found 9 rules" in prompt and "4 can be enforced" in prompt and "Take them over?" in prompt


def test_the_import_counts_only_after_a_yes(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    (project / "AGENTS.md").write_text(_AGENTS_MD, encoding="utf-8")
    assert rule_enforcement.import_rules(project, accept=False)["imported"] == 0
    assert rules.rules_of(project) == [], "nothing counts before the yes"
    out = rule_enforcement.import_rules(project, accept=True)
    assert out["imported"] == 9
    stored = rules.rules_of(project)
    assert len(stored) == 9
    assert all(rule["source"] == "AGENTS.md" for rule in stored), "the file each rule comes from is named"
    # the enforced ones enforce: the protected file is refused
    orch = Orchestrator(working_dir=str(project))
    refused = orch.execute_tool({"name": "write_file", "arguments": {"path": "legacy/a.py", "content": "z\n"}})
    assert refused["ok"] is False and "must not change" in refused["error"]
    # a permissive line stays advice — a hostile file can only forbid more
    permissive = [rule for rule in stored if "style guide" in rule["text"]]
    assert permissive and permissive[0]["kind"] == ADVICE


def test_a_changed_file_shows_only_what_is_new(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    (project / "AGENTS.md").write_text(_AGENTS_MD, encoding="utf-8")
    rule_enforcement.import_rules(project, accept=True)
    (project / "AGENTS.md").write_text(_AGENTS_MD + "- Always run `npm test` before done.\n", encoding="utf-8")
    pending = rule_enforcement.pending_rules(project)
    assert len(pending) == 1 and pending[0]["file"] == "AGENTS.md"
    assert len(pending[0]["rules"]) == 1 and "npm test" in pending[0]["rules"][0]["text"]
    assert pending[0]["rules"][0]["kind"] == COMMAND_PASSES
    out = rule_enforcement.import_rules(project, accept=True)
    assert out["imported"] == 1, "only the new rule is taken over"
    assert len(rules.rules_of(project)) == 10


# ---------------------------------------------------------------------------
# 7. The exception is the user's, it is for one task, and the receipt names it.
# ---------------------------------------------------------------------------


def test_an_exception_is_the_users_and_named_in_the_receipt(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, NEVER_LEGACY, kind=NEVER_CHANGE, check={"paths": ["legacy/"]})
    orch = Orchestrator(working_dir=str(project))
    orch._current_task_id = "task-7"
    refused = orch.execute_tool({"name": "write_file", "arguments": {"path": "legacy/a.py", "content": "z\n"}})
    assert refused["ok"] is False
    rules.allow_exception(project, NEVER_LEGACY, "task-7")
    allowed = orch.execute_tool({"name": "write_file", "arguments": {"path": "legacy/a.py", "content": "z\n"}})
    assert "must not change" not in str(allowed.get("error", "")), "the user allowed it for this task"
    orch._current_task_id = "task-8"
    again = orch.execute_tool({"name": "write_file", "arguments": {"path": "legacy/a.py", "content": "z\n"}})
    assert again["ok"] is False, "the exception is for one task only"
    note = rules.rules_receipt_note(project, "task-7")
    assert "Never change files below" in note and "task-7" in note.lower() or "this task" in note
    assert rules.rules_receipt_note(project, "task-9") == ""
    # the open-rule check honours the exception too
    run = _run(project, {"legacy/a.py": ("old = 1\n", "old = 1\nz = 2\n")}, task="task-7")
    assert rule_enforcement.rule_steps(run, _history(_shell("echo z >> legacy/a.py"))) is None


# ---------------------------------------------------------------------------
# 8. fit_kind: what does not fit a kind stays advice.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sentence", "kind"),
    [
        ("Never change files below `legacy/`.", NEVER_CHANGE),
        ("Do not modify the generated files.", NEVER_CHANGE),
        ("No new package without asking.", NO_NEW_PACKAGE),
        ("Run `make lint` before done.", COMMAND_PASSES),
        ("No `TODO` in new lines.", NO_NEW_TEXT),
        ("Every new address needs a test.", NEW_ADDRESS_NEEDS_TEST),
        ("New files at most 200 lines.", SIZE),
        ("Write clear commit messages.", ADVICE),
        ("You may skip the style guide.", ADVICE),
        ("Consider using type hints.", ADVICE),
        ("", ADVICE),
    ],
)
def test_fit_kind(sentence: str, kind: str) -> None:
    assert rule_enforcement.fit_kind(sentence) == kind


def test_a_named_command_is_shown_in_full_and_never_runs_by_itself(prefs: Path, tmp_path: Path) -> None:
    project = _project(tmp_path)
    rules.add_rule(project, "Run `python -m pytest -q` before done", kind=COMMAND_PASSES, check={"command": "python -m pytest -q"})
    run = _run(project, {})
    text = rule_enforcement.rule_steps(run, [])
    assert text and "python -m pytest -q" in text, "the command is named in full"
    assert "must pass before the run ends" in text

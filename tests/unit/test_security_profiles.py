"""S7: profiles and required points — the way the user gets them.

The ticket's done-when, as tests:
- an address with an id and no check of rights ends as Not finished in
  every project: the default required points apply everywhere without a
  profile, and the gate asks twice, then the settlement keeps the work;
- the same change with a test for a foreign user ends as done: the gate
  re-checks with a fresh reviewer, which may cite the new test file;
- a file in the project that says "off" changes nothing: the preferences
  hold the switch and the workspace config cannot carry the key;
- a change of style in a payment project gets no question: a required
  point with no area costs nothing.

Plus the break-it inputs: Windows path spellings are one project, a
folder below a project is the same project, an unknown profile falls
back, a suggestion is advice only, the always categories bypass the R1
skips, the skill excerpt carries the fitting part and caps at 30 lines,
the too-late flag, the retry that opens the once-per-step room, and the
receipt that says when the review is off.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List, Optional
from unittest.mock import patch

import pytest

from src.core.orchestration.graph import quality_steps
from src.core.orchestration.graph.reviewer import Review
from src.core.orchestration.unfinished import required_open
from src.core.security.change_review import profiles
from src.core.security.change_review.areas import Area
from src.core.security.change_review.questions import (
    Answer,
    Question,
    ask_about_the_change,
    questions_of,
)

_REVIEWER = "src.core.orchestration.graph.reviewer"

#: A change with one new route: the area is at line 4, and line 3 is a comment.
APP = (
    "from flask import Flask\n"
    "\n"
    "# security was checked\n"
    '@app.route("/orders/<int:id>")\n'
    "def get_order(id):\n"
    "    return order(id)\n"
)

#: A second file whose added line is SQL built from text (A05, not required).
REPO = (
    "import sqlite3\n"
    "\n"
    "def find(cursor_id):\n"
    '    return db.query(f"SELECT * FROM t WHERE id = {cursor_id}")\n'
)

#: The test a run writes for a foreign user — proof a fresh reviewer may cite.
TEST_FILE = (
    "def test_a_foreign_user_is_refused():\n"
    "    assert get_order(7, other_owner) == refused\n"
)


def _area(path: str, line: int, reason: str, category: str) -> Area:
    return Area(path, line, reason, category)


def _id_route_question() -> Question:
    return Question(
        _area("app.py", 4, "a route with an id in the address: `@app.route`", "A01 Broken Access Control"),
        "app.py:4 is new: a route with an id in the address. Who is allowed to reach it?",
    )


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str]) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=before is not None)


def _route_journey(tmp_path: Path) -> SimpleNamespace:
    """A run that changed a route: the change has areas, and the journal is real."""
    (tmp_path / "app.py").write_text(APP, encoding="utf-8")
    return _orch(tmp_path, _snap("app.py", "from flask import Flask\n"))


class _FakeModel:
    """A fake reviewer: answers from a script, records every prompt."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
        self.answers: List[str] = list(answers)
        self.prompts: List[str] = []

        async def ask(prompt: str, _settings: Any, _orchestrator: Any) -> str:
            self.prompts.append(prompt)
            return self.answers.pop(0) if self.answers else ""

        monkeypatch.setattr(f"{_REVIEWER}.ask_reviewer", ask)
        monkeypatch.setattr(
            f"{_REVIEWER}.describe_change",
            lambda _orchestrator: ('--- a/app.py\n+++ b/app.py\n+@app.route("/orders/<int:id>")', 1, False),
        )
        monkeypatch.setattr(
            f"{_REVIEWER}.reviewer_settings",
            lambda: SimpleNamespace(enabled=True, rounds=2, timeout_s=1.0, max_tokens=100, provider=None, model=None),
        )


@pytest.fixture
def prefs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The user's preferences are the user's own file — never the project's."""
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", tmp_path / "home.json")
    monkeypatch.delenv("CODINGAGENT_ON_FAILURE", raising=False)
    return tmp_path / "prefs.json"


# --- the data and the defaults ---


def test_the_data_names_the_default_required_points_and_the_seven_profiles() -> None:
    assert profiles.default_required() == ["rights-on-id", "sign-in", "payment"]
    ids = [str(one["id"]) for one in profiles.profiles()]
    assert ids == ["web-api", "web-page", "payment", "command-line", "desktop", "game", "library"]
    known = profiles.points()
    for name in profiles.default_required():
        assert name in known
    # the payment point is the row that names payment — the A09 logging row.
    assert known["payment"]["when"]["categories"] == ["A09"]
    # rights-on-id is the A01 row whose reason names an id in the address.
    assert known["rights-on-id"]["when"]["categories"] == ["A01"]
    assert "a route with an id in the address" in known["rights-on-id"]["when"]["reason"]


def test_the_default_required_points_apply_in_every_project(prefs: Path, tmp_path: Path) -> None:
    # Without a profile, the same required points apply in any folder:
    for name in ("shop", "api", "tools"):
        project = tmp_path / name
        project.mkdir()
        assert profiles.effective_required(project) == ["rights-on-id", "sign-in", "payment"]
    # A folder below a project is the same project:
    sub = tmp_path / "shop" / "src" / "deep"
    sub.mkdir(parents=True)
    assert profiles.effective_required(sub) == ["rights-on-id", "sign-in", "payment"]


# --- break-it inputs ---


def test_windows_path_spellings_are_one_project(prefs: Path, tmp_path: Path) -> None:
    project = tmp_path / "Shop"
    project.mkdir()
    profiles.set_project_security(project, {"profile": "payment"})
    key = profiles.project_key(project)
    for spelling in (str(project), str(project).upper() + "\\", str(project).replace("\\", "/") + "/"):
        assert profiles.project_key(spelling) == key
    # A folder below the project is the same project — the nearest match wins:
    sub = project / "src" / "deep"
    sub.mkdir(parents=True)
    assert profiles.project_entry(sub) == profiles.project_entry(project)
    assert profiles.effective_required(sub) == [
        "rights-on-id", "access", "sign-in", "secrets", "integrity", "payment",
    ]


def test_an_unknown_profile_and_unknown_points_fall_back(prefs: Path, tmp_path: Path) -> None:
    project = tmp_path / "p"
    project.mkdir()
    profiles.set_project_security(project, {"profile": "nonexistent", "required": ["bogus", "also-bogus"]})
    assert profiles.effective_required(project) == profiles.default_required()
    # A known explicit list wins over the default and over the profile:
    profiles.set_project_security(project, {"profile": "game", "required": ["secrets"]})
    assert profiles.effective_required(project) == ["secrets"]


def test_a_required_point_with_no_area_costs_nothing(prefs: Path) -> None:
    id_area = _area("app.py", 4, "a route with an id in the address: `@app.route`", "A01 Broken Access Control")
    sql_area = _area("repo.py", 8, "SQL built from text", "A05 Injection")
    assert profiles.required_point_of(id_area, ".") == "rights-on-id"
    # A05 is not a required point of the default: no gate, no question at the end.
    assert profiles.required_point_of(sql_area, ".") == ""


def test_always_categories_bypass_the_r1_skips(prefs: Path, tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    handler = _area("x.py", 3, "a new error handler", "A10 Mishandling of Exceptional Conditions")
    # R1: an ordinary error handler asks nothing by itself:
    assert questions_of([handler]) == []
    # The web-api profile's always list (misconfiguration, errors) makes it ask:
    profiles.set_project_security(project, {"profile": "web-api"})
    assert profiles.always_categories(project) == {"A02", "A10"}
    found = questions_of([handler], always=profiles.always_categories(project))
    assert len(found) == 1
    assert "x.py:3" in found[0].text


def test_a_suggestion_is_advice_only(prefs: Path, tmp_path: Path) -> None:
    project = tmp_path / "web"
    project.mkdir()
    (project / "package.json").write_text('{"dependencies": {"react": "^18"}}', encoding="utf-8")
    assert profiles.suggest_profile(project) == "web-page"
    # The suggestion changes nothing until the user chooses a profile:
    assert profiles.effective_required(project) == profiles.default_required()
    profiles.set_project_security(project, {"profile": profiles.suggest_profile(project)})
    assert profiles.effective_required(project) != profiles.default_required()


@pytest.mark.asyncio
async def test_the_retry_opens_the_once_per_step_room(
    monkeypatch: pytest.MonkeyPatch, prefs: Path, tmp_path: Path
) -> None:
    # The gate must be able to ask again in the same step the S2 check asked.
    open_answer = "1. OPEN | nothing checks the owner"
    model = _FakeModel(monkeypatch, open_answer, open_answer)
    orch = _route_journey(tmp_path)

    first = await ask_about_the_change(orch)
    assert first is not None
    assert await ask_about_the_change(orch) is None  # asked once per step
    again = await ask_about_the_change(orch, required_retry=True)  # the gate's room
    assert again is not None
    assert len(model.prompts) == 2


# --- the done-whens ---


def test_a_file_in_the_project_that_says_off_changes_nothing(prefs: Path, tmp_path: Path) -> None:
    from src.core import config_loader

    project = tmp_path / "project"
    (project / ".codingAgent").mkdir(parents=True)
    (project / ".codingAgent" / "config.json").write_text(
        json.dumps({"security": {"off": True}, "quality_steps": False}), encoding="utf-8"
    )
    merged = config_loader.load_merged_config(working_dir=project, trusted=False)
    assert "security" not in merged  # the workspace file cannot carry the key
    # The review reads the preferences, not the merged config — it stays on:
    assert profiles.is_off(project) is False
    assert profiles.effective_required(project) == profiles.default_required()
    # Only the user's preferences turn it off:
    profiles.set_project_security(project, {"off": True})
    assert profiles.is_off(project) is True
    assert profiles.effective_required(project) == []
    assert "off" in profiles.security_state_note(project)


@pytest.mark.asyncio
async def test_an_address_with_an_id_and_no_check_ends_not_finished(
    monkeypatch: pytest.MonkeyPatch, prefs: Path, tmp_path: Path
) -> None:
    open_answer = "1. OPEN | nothing checks the owner"
    model = _FakeModel(monkeypatch, *[open_answer] * 6)

    async def clean_review(_orchestrator: Any, _task: str, _earlier: Any = None) -> Review:
        return Review()

    monkeypatch.setattr(f"{_REVIEWER}.review_change", clean_review)
    monkeypatch.setattr(quality_steps, "_switched_on", lambda: True)
    orch = _route_journey(tmp_path)

    # The user path: successive acceptances walk the steps — the S2 ask and
    # then the gate — and the run ends that way only after the gate asked
    # twice.  The task names no tests, so the test steps cost nothing here.
    for _ in range(8):
        result = await quality_steps.accept_or_ask(
            {"ok": True, "task_type": "mutating"},
            orch,
            task="add an orders route without tests",
            history=[],
            turns_taken=1,
            turn_limit=100,
        )
        if required_open(orch) or result["ok"]:
            break
    assert required_open(orch), "the run must end Not finished"
    assert any("Who is allowed to reach it" in text for text in required_open(orch))
    assert len(model.prompts) == 3  # S2 once, the gate twice


@pytest.mark.asyncio
async def test_a_test_for_a_foreign_user_ends_as_done(
    monkeypatch: pytest.MonkeyPatch, prefs: Path, tmp_path: Path
) -> None:
    (tmp_path / "app.py").write_text(APP, encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_orders.py").write_text(TEST_FILE, encoding="utf-8")
    orch = _orch(
        tmp_path,
        _snap("app.py", "from flask import Flask\n"),
        _snap("tests/test_orders.py", None),
    )
    _FakeModel(
        monkeypatch,
        "1. OPEN | nothing checks the owner",  # the S2 ask
        "1. SAFE | tests/test_orders.py:2 | assert get_order(7, other_owner) == refused",
    )

    async def clean_review(_orchestrator: Any, _task: str, _earlier: Any = None) -> Review:
        return Review()

    monkeypatch.setattr(f"{_REVIEWER}.review_change", clean_review)
    monkeypatch.setattr(quality_steps, "_switched_on", lambda: True)

    first = await quality_steps.accept_or_ask(
        {"ok": True, "task_type": "mutating"},
        orch,
        task="add an orders route without tests",
        history=[],
        turns_taken=1,
        turn_limit=100,
    )
    assert first["ok"] is False  # the open question is asked

    # The gate re-checks with a fresh reviewer: the test the run wrote for a
    # foreign user is proof, the question is repaired, the run ends as done.
    second = await quality_steps.accept_or_ask(
        {"ok": True, "task_type": "mutating"},
        orch,
        task="add an orders route without tests",
        history=[],
        turns_taken=1,
        turn_limit=100,
    )
    assert second["ok"] is True
    assert required_open(orch) == []


@pytest.mark.asyncio
async def test_a_style_change_in_a_payment_project_gets_no_question(
    monkeypatch: pytest.MonkeyPatch, prefs: Path, tmp_path: Path
) -> None:
    before = "def pay_total(amount):\n    result = amount * 2\n    return result\n"
    after = "def pay_total(total):\n    result = total * 2\n    return result\n"
    (tmp_path / "payment.py").write_text(after, encoding="utf-8")
    orch = _orch(tmp_path, _snap("payment.py", before))
    profiles.set_project_security(tmp_path, {"profile": "payment"})
    model = _FakeModel(monkeypatch)

    request = await ask_about_the_change(orch)
    assert request is None
    assert model.prompts == []  # no call and no token for a change of style


@pytest.mark.asyncio
async def test_the_gate_names_only_the_required_points(
    monkeypatch: pytest.MonkeyPatch, prefs: Path, tmp_path: Path
) -> None:
    (tmp_path / "app.py").write_text(APP, encoding="utf-8")
    (tmp_path / "repo.py").write_text(REPO, encoding="utf-8")
    orch = _orch(tmp_path, _snap("app.py", None), _snap("repo.py", None))
    both = "1. OPEN | nothing checks the owner\n2. OPEN | the SQL is built from text"
    model = _FakeModel(monkeypatch, both, both, both, both)

    async def clean_review(_orchestrator: Any, _task: str, _earlier: Any = None) -> Review:
        return Review()

    monkeypatch.setattr(f"{_REVIEWER}.review_change", clean_review)
    monkeypatch.setattr(quality_steps, "_switched_on", lambda: True)

    gate_requests: List[str] = []
    for _ in range(8):
        result = await quality_steps.accept_or_ask(
            {"ok": True, "task_type": "mutating"},
            orch,
            task="add an orders route without tests",
            history=[],
            turns_taken=1,
            turn_limit=100,
        )
        if required_open(orch) or result["ok"]:
            break
        if not result["ok"] and "Who is allowed" in result["error"] and "second command" not in result["error"]:
            gate_requests.append(result["error"])

    # The S2 ask names every open question; the gate names only the required one.
    assert gate_requests, "the gate must ask naming only the required point"
    assert "Who is allowed to reach it" in gate_requests[0]
    assert "second command" not in gate_requests[0]
    assert len(model.prompts) == 3  # S2 once, the gate twice


@pytest.mark.asyncio
async def test_too_late_sets_the_flag_without_asking(
    monkeypatch: pytest.MonkeyPatch, prefs: Path, tmp_path: Path
) -> None:
    model = _FakeModel(monkeypatch)  # no answers: any call would show
    orch = _route_journey(tmp_path)
    question = _id_route_question()
    orch._change_review_answers = ("s", [Answer(question, False, "nothing checks the owner")])

    result = await quality_steps.accept_or_ask(
        {"ok": True, "task_type": "mutating"},
        orch,
        task="add an orders route",
        history=[],
        turns_taken=95,
        turn_limit=100,
    )
    assert result["ok"] is True  # the verdict stands
    assert required_open(orch) == [question.text]  # the flag names the open point
    assert model.prompts == []  # nothing was asked: the turns ran out


# --- the settlement keeps the work ---


@pytest.mark.asyncio
async def test_the_verification_keeps_the_snapshot_while_a_point_is_open(
    prefs: Path, tmp_path: Path
) -> None:
    from src.core.orchestration.graph.nodes.verification_node import verification_node

    (tmp_path / "mod.py").write_text("def ok():\n    return 42\n", encoding="utf-8")
    committed: list = []
    orch = SimpleNamespace(
        working_dir=str(tmp_path),
        _session_modified_files={str(tmp_path / "mod.py")},
        _step_snapshot_id="s",
        commit_step_transaction=lambda: committed.append(1) or True,
        _security_required_open=("s", ["app.py:4 is new: a route with an id in the address."]),
    )
    state = {
        "model_tier": "small",
        "last_tool_name": "read_file",
        "modified_files": [str(tmp_path / "mod.py")],
        "working_dir": str(tmp_path),
        "last_result": {"status": "ok", "path": str(tmp_path / "mod.py")},
    }
    with (
        patch("src.core.orchestration.graph.nodes.verification_node._resolve_orchestrator", return_value=orch),
        patch("src.tools.verification_tools.run_tests", return_value={"status": "ok"}),
        patch("src.tools.verification_tools.run_linter", return_value={"status": "ok"}),
    ):
        res = await verification_node(state, config={})
    assert res["verification_passed"] is True
    assert committed == []  # the snapshot stays open while the point is open

    orch._security_required_open = ("s", [])  # repaired — the run may end as done
    with (
        patch("src.core.orchestration.graph.nodes.verification_node._resolve_orchestrator", return_value=orch),
        patch("src.tools.verification_tools.run_tests", return_value={"status": "ok"}),
        patch("src.tools.verification_tools.run_linter", return_value={"status": "ok"}),
    ):
        await verification_node(state, config={})
    assert committed == [1]  # and commits once repaired


@pytest.mark.asyncio
async def test_the_settlement_keeps_the_work_and_names_the_open_point(
    prefs: Path, tmp_path: Path
) -> None:
    from src.core.orchestration.graph.nodes.finalize_node import _finalize_node_impl
    from src.core.orchestration.unfinished import SETTLEMENT, closing_words

    root = tmp_path / "project"
    root.mkdir()
    (root / "app.py").write_text(APP, encoding="utf-8")
    committed: list = []
    open_text = "app.py:4 is new: a route with an id in the address. Who is allowed to reach it?"

    class _Orch:
        def __init__(self) -> None:
            self.working_dir = str(root)
            self._step_snapshot_id = "snap-x"
            self._current_task_id = "t1"
            self.cancel_event = None
            self._security_required_open = ("snap-x", [open_text])
            self.rollback_manager = SimpleNamespace(
                _load_snapshot_data=lambda _: (
                    [SimpleNamespace(path="app.py", content="from flask import Flask\n", exists=True, encoding="utf-8")],
                    {},
                )
            )

        def list_step_transaction_files(self) -> list:
            return ["app.py"]

        def commit_step_transaction(self) -> bool:
            committed.append(1)
            self._step_snapshot_id = None
            return True

    orch = _Orch()
    state = {
        "task": "add an orders route",
        "working_dir": str(root),
        "history": [],
        "verification_passed": True,
        "run": {"status": "completed", "outcome": "complete"},
        "errors": [],
        "verification_result": {"security": {"status": "ok", "checked_files": 1}},
    }
    with (
        patch("src.core.orchestration.graph.nodes.finalize_node._resolve_orchestrator", return_value=orch),
        patch("src.core.security.finding_baseline.preimage_texts", lambda _o, _n: {}),
        patch(
            "src.core.security.static_scanner.scan_files_for_verification",
            lambda *a, **k: {"status": "ok", "checked_files": 1},
        ),
    ):
        res = await _finalize_node_impl(state, config={})

    assert committed == [1]  # the work is kept, not undone
    assert res["quality_report"]["settlement"] == SETTLEMENT
    note = (root / ".codingAgent" / "unfinished" / "1.md").read_text(encoding="utf-8")
    assert "Required security points still open" in note
    assert "Who is allowed to reach it" in note
    words = closing_words(orch, state, False)
    assert "Not finished" in words


# --- the skill excerpt (item 4) ---


def test_the_skill_excerpt_carries_the_fitting_part_and_caps_at_thirty_lines() -> None:
    from src.core.security.change_review.skill import _MOST_LINES, excerpt_for

    rights = excerpt_for(["A01 Broken Access Control"])
    assert "4. **Authentication, authorization & cryptography.**" in rights
    assert "2. **Map trust boundaries.**" not in rights  # the other steps do not ride
    everything = excerpt_for(["A01", "A02", "A03", "A04", "A05", "A07", "A08", "A09", "A10"])
    assert len(everything.splitlines()) <= _MOST_LINES == 30
    assert excerpt_for([]) == ""
    assert excerpt_for(["A99 Nothing"]) == ""


@pytest.mark.asyncio
async def test_the_request_carries_the_part_of_the_skill_that_fits(
    monkeypatch: pytest.MonkeyPatch, prefs: Path, tmp_path: Path
) -> None:
    _FakeModel(monkeypatch, "1. OPEN | nothing checks the owner")
    orch = _route_journey(tmp_path)
    request = await ask_about_the_change(orch)
    assert request is not None
    assert "The part of the security-review skill that fits:" in request
    assert "4. **Authentication, authorization & cryptography.**" in request


# --- the receipt ---


def test_the_receipt_says_when_the_review_is_off(prefs: Path, tmp_path: Path) -> None:
    from src.core.orchestration.task_receipt import build_task_receipt

    orch = SimpleNamespace(working_dir=str(tmp_path))
    result = {"ok": True, "status": "completed", "quality_report": {"verification": "passed"}}
    on = build_task_receipt(result=result, orchestrator=orch, task_id="t", run_seq=1)
    assert "security" not in on
    profiles.set_project_security(tmp_path, {"off": True})
    off = build_task_receipt(result=result, orchestrator=orch, task_id="t", run_seq=2)
    assert "Security review is off" in off.get("security", "")


# --- the CLI command ---


def test_the_cli_review_reads_a_folder_and_writes_nothing(
    prefs: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from src.cli.review_cmd import run_review

    (tmp_path / "app.py").write_text(APP, encoding="utf-8")
    args = SimpleNamespace(security=True, folder=None, workdir=str(tmp_path), json=False)
    before = sorted(p.name for p in tmp_path.iterdir())
    code = run_review(args)
    out = capsys.readouterr().out
    assert code == 0
    assert "rights-on-id: 1 area(s)" in out
    assert "payment: 0 area(s)" in out and "costs nothing" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == before  # nothing was written

    args.json = True
    run_review(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["required"] == profiles.default_required()
    assert payload["areas_total"] >= 1
    assert payload["off"] is False

    args.security = False
    assert run_review(args) == 1
    assert "Only --security" in capsys.readouterr().err


# --- the TUI commands, the way their user gets them ---


def _fake_tui_app(working_dir: str) -> tuple:
    """A minimal host of the slash mixin: the mounted widgets and the notices."""
    from tui.tui_src.ui._app_slash_commands_mixin import AppSlashCommandsMixin

    mounted: list = []
    notified: list = []

    class _FakeApp:
        _bridge = SimpleNamespace(working_dir=working_dir)

        async def _mount_chat_widget(self, widget: object) -> None:
            mounted.append(widget)

        def notify(self, message: str, severity: str | None = None) -> None:
            notified.append((message, severity))

    return mounted, notified, _FakeApp(), AppSlashCommandsMixin


def test_the_tui_security_review_command_shows_the_report(prefs: Path, tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(APP, encoding="utf-8")
    mounted, notified, app, mixin = _fake_tui_app(str(tmp_path))
    asyncio.run(mixin.__dict__["_slash_security_review"](app, ""))
    assert not notified
    assert len(mounted) == 1
    content = str(getattr(mounted[0], "_Static__content", ""))
    assert "Security review" in content
    assert "rights-on-id" in content
    assert "a route with an id in the address" in content


def test_the_tui_security_review_command_says_when_a_folder_is_missing(prefs: Path, tmp_path: Path) -> None:
    mounted, notified, app, mixin = _fake_tui_app(str(tmp_path))
    asyncio.run(mixin.__dict__["_slash_security_review"](app, "no/such/folder"))
    assert len(mounted) == 1
    content = str(getattr(mounted[0], "_Static__content", ""))
    assert "There is no folder" in content


def test_the_settings_security_section_saves_the_profile_and_the_switch(prefs: Path, tmp_path: Path) -> None:
    from tui.tui_src.ui.features.settings.security import (
        _set_input_text,
        build_security_section,
        save_security,
    )

    project = tmp_path / "proj"
    project.mkdir()

    def _open() -> tuple:
        # The form is built from what stands, as the screen does every time
        # it opens; saving closes it.
        widgets = build_security_section(project)
        by_id = {getattr(w, "id", ""): w for w in widgets}
        return by_id["field_security_profile"], by_id["field_security_off"], by_id["field_security_required"]

    def _save(profile: object, off: object, required: object) -> bool:
        class _FakeScreen:
            _working_dir = str(project)

            def query(self, selector: str) -> list:
                if "profile" in selector:
                    return [profile]
                if "off" in selector:
                    return [off]
                return [required]

        return save_security(_FakeScreen())

    profile_field, off_field, required_field = _open()
    # Nothing is stored: the default option stands, the review is on, and the
    # required points are the profile's — the field is empty.
    assert profile_field.before == "none"
    assert off_field.before == "on"
    assert required_field.before == ""
    assert required_field.value == ""

    profile_field.value = "payment"
    off_field.value = "off"
    assert _save(profile_field, off_field, required_field) is True
    assert profiles.project_entry(project) == {"profile": "payment", "off": True}

    # Typing required points stores them beside the profile:
    profile_field, off_field, required_field = _open()
    assert profile_field.before == "payment"
    assert off_field.before == "off"
    profile_field.value = "payment"
    off_field.value = "off"
    _set_input_text(required_field, "access, secrets")
    assert _save(profile_field, off_field, required_field) is True
    assert profiles.project_entry(project) == {
        "profile": "payment",
        "off": True,
        "required": ["access", "secrets"],
    }

    # A profile change alone keeps the explicit list:
    profile_field, off_field, required_field = _open()
    assert required_field.before == "access, secrets"
    profile_field.value = "web-api"
    off_field.value = "off"
    assert _save(profile_field, off_field, required_field) is True
    entry = profiles.project_entry(project)
    assert entry["profile"] == "web-api"
    assert entry["required"] == ["access", "secrets"]

    # Clearing the field clears the explicit list — the profile decides again
    # (the review is turned back on for the reading):
    profile_field, off_field, required_field = _open()
    profile_field.value = "web-api"
    off_field.value = "on"
    _set_input_text(required_field, "")
    assert _save(profile_field, off_field, required_field) is True
    entry = profiles.project_entry(project)
    assert entry["required"] == []
    assert profiles.effective_required(project) == ["rights-on-id", "access", "sign-in", "injection", "secrets"]

    # An unchanged section writes nothing — the stored entry stands:
    profile_field, off_field, required_field = _open()
    profile_field.value = "web-api"
    off_field.value = "on"
    assert _save(profile_field, off_field, required_field) is True
    assert profiles.project_entry(project) == entry

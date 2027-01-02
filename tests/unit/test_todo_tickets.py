"""Tests for the ticket-schema layer of manage_todo (long-horizon Phase A).

Covers: step normalization, stable ticket IDs, byte-compatible markdown
rendering for plain steps, ticket sub-bullets, goal persistence, Jira payload
mapping, the offline TicketBackend seam, and goal/criteria re-injection in
render_active_plan_anchor.
"""

import json

import pytest

from src.core.orchestration.loop_guards import render_active_plan_anchor
from src.tools._todo_tickets import (
    OfflineTicketBackend,
    TicketBackend,
    _parse_lenient_ticket_json,
    _repair_corrupted_ticket,
    assign_ticket_ids,
    normalize_ticket_step,
    render_todo_markdown,
    to_jira_payload,
)
from src.tools.todo_tools import _load_todo_json, _save_todo, manage_todo
from src.tools.tools_config import agent_context_path


@pytest.fixture(autouse=True)
def ticketing_plugin_enabled(monkeypatch):
    """AU-3 seam: ``manage_todo``'s create accepts ticket dicts only when
    the ticketing plugin is named in ``plugin_tools``.  The manage_todo
    create tests here feed ticket dicts, so enable it file-wide; the
    schema-function tests below exercise the shim directly and are
    config-independent.  The real ``get`` is wrapped so other config keys
    keep their real values.
    """
    from src.core import config_loader

    real_get = config_loader.get

    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return ["src.plugins.ticketing"]
        return real_get(key, default, *args, **kwargs)

    monkeypatch.setattr(config_loader, "get", fake_get)


# ---------------------------------------------------------------------------
# normalize_ticket_step
# ---------------------------------------------------------------------------


def test_normalize_plain_string():
    step, err = normalize_ticket_step("Do the thing", 0)
    assert err is None
    assert step == {"description": "Do the thing", "done": False}


def test_normalize_empty_string_rejected():
    step, err = normalize_ticket_step("   ", 2)
    assert step is None
    assert "steps[2]" in err


def test_normalize_full_ticket_dict():
    raw = {
        "description": "Add refresh token flow",
        "acceptance_criteria": ["refresh at T-60s", "old token rejected"],
        "verify": ["python -m pytest tests/unit -q"],
        "deliverables": ["src/auth/refresh.py"],
        "assumptions": ["clock is monotonic"],
        "research_mode": "WEB",
    }
    step, err = normalize_ticket_step(raw, 0)
    assert err is None
    assert step["description"] == "Add refresh token flow"
    assert step["acceptance_criteria"] == ["refresh at T-60s", "old token rejected"]
    assert step["verify"] == ["python -m pytest tests/unit -q"]
    assert step["research_mode"] == "web"
    assert step["done"] is False


def test_normalize_ticket_missing_description():
    step, err = normalize_ticket_step({"acceptance_criteria": ["x"]}, 1)
    assert step is None
    assert "description" in err


def test_normalize_ticket_bad_research_mode():
    step, err = normalize_ticket_step({"description": "d", "research_mode": "internet"}, 0)
    assert step is None
    assert "research_mode" in err


def test_normalize_ticket_bad_list_field():
    step, err = normalize_ticket_step({"description": "d", "verify": "not-a-list"}, 0)
    assert step is None
    assert "verify" in err


def test_normalize_ticket_preserves_existing_id():
    step, err = normalize_ticket_step({"description": "d", "ticket_id": "T-042"}, 0)
    assert err is None
    assert step["ticket_id"] == "T-042"


def test_normalize_double_encoded_ticket_dict_is_parsed():
    # Small local models sometimes serialize a whole ticket as a JSON string.
    # It must be parsed into the ticket dict, not stored as a plain description
    # (which would silently drop AC/verify and starve the loop's allowlist).
    ticket = {
        "description": "Build fib CLI",
        "acceptance_criteria": ["fib(10) == 55"],
        "verify": ["python -m pytest tests -q"],
        "ticket_id": "T-007",
    }
    step, err = normalize_ticket_step(json.dumps(ticket), 3)
    assert err is None
    assert step["description"] == "Build fib CLI"
    assert step["acceptance_criteria"] == ["fib(10) == 55"]
    assert step["verify"] == ["python -m pytest tests -q"]
    assert step["ticket_id"] == "T-007"


def test_normalize_double_encoded_ticket_with_surrounding_whitespace():
    raw = '  \n' + json.dumps({"description": "d", "verify": ["echo ok"]}) + '\n '
    step, err = normalize_ticket_step(raw, 0)
    assert err is None
    assert step["description"] == "d"
    assert step["verify"] == ["echo ok"]


def test_normalize_string_starting_with_brace_but_invalid_json_stays_plain():
    # A description that merely begins with "{" must not be mangled.
    step, err = normalize_ticket_step("{not json at all", 0)
    assert err is None
    assert step == {"description": "{not json at all", "done": False}


# ---------------------------------------------------------------------------
# Lenient parse + corruption repair (degenerate local-model tool calls)
# ---------------------------------------------------------------------------


def test_normalize_lenient_repairs_raw_control_char_corruption():
    # Observed E2E corruption: a degenerate local model splits the payload
    # across lines, injecting raw CR/LF even mid-key (``acceptance\r_criteria``).
    # Strict parsing rejects it; the lenient path must repair it into a full
    # ticket instead of flattening it to a bare description.
    corrupted = (
        '{"description": "Build the\r\n fib CLI", '
        '"acceptance\r_criteria": ["fib(10) == 55"], '
        '"verify": ["python -m\r\n pytest tests -q"]}'
    )
    step, err = normalize_ticket_step(corrupted, 0)
    assert err is None
    assert step["description"] == "Build the fib CLI"
    assert step["acceptance_criteria"] == ["fib(10) == 55"]
    assert step["verify"] == ["python -m pytest tests -q"]


def test_normalize_wellformed_json_with_escaped_newlines_untouched():
    # An escaped \n (two-char sequence) is legal JSON: the strict parse
    # succeeds and repair must NOT fire, so the newline survives verbatim.
    ticket = {"description": "line1\nline2", "verify": ["echo ok"]}
    step, err = normalize_ticket_step(json.dumps(ticket), 0)
    assert err is None
    assert step["description"] == "line1\nline2"


def test_repair_corrupted_ticket_strips_keys_and_collapses_spaces():
    parsed = {
        "acceptance\r_criteria": ["add   fib\r\n.py", "plain  value"],
        "nested": {"verify\r": "v"},
        "count": 3,
    }
    repaired = _repair_corrupted_ticket(parsed)
    assert repaired == {
        "acceptance_criteria": ["add fib.py", "plain value"],
        "nested": {"verify": "v"},
        "count": 3,
    }


def test_parse_lenient_ticket_json_recovers_control_char_damage():
    assert _parse_lenient_ticket_json('{"description": "a\r\nb"}') == {"description": "ab"}


def test_parse_lenient_ticket_json_returns_none_when_unrecoverable():
    # Still invalid leniently, or valid JSON but not an object.
    assert _parse_lenient_ticket_json("{not json at all") is None
    assert _parse_lenient_ticket_json("[1, 2]") is None


def test_manage_todo_create_persists_repaired_corrupted_ticket(tmp_path):
    # End-to-end shape of the E2E failure: the model's steps array carries a
    # double-encoded ticket whose JSON is only broken by raw control chars.
    corrupted = (
        '{"description": "Build the\r\n fib CLI", '
        '"acceptance\r_criteria": ["fib(10) == 55"], '
        '"verify": ["python -m pytest tests -q"]}'
    )
    res = manage_todo("create", str(tmp_path), goal="Ship fib CLI", steps=[corrupted])
    assert res["status"] == "ok"
    saved = res["steps"]
    assert saved[0]["ticket_id"] == "T-001"
    assert saved[0]["description"] == "Build the fib CLI"
    assert saved[0]["acceptance_criteria"] == ["fib(10) == 55"]
    assert saved[0]["verify"] == ["python -m pytest tests -q"]


def test_normalize_json_array_string_stays_plain():
    # Only strings starting with "{" are parsed; a JSON array stays a plain
    # description (old behavior preserved).
    step, err = normalize_ticket_step('["a", "b"]', 0)
    assert err is None
    assert step == {"description": '["a", "b"]', "done": False}


# ---------------------------------------------------------------------------
# assign_ticket_ids
# ---------------------------------------------------------------------------


def test_assign_ticket_ids_sequential_and_stable():
    steps = [{"description": "a"}, {"description": "b", "ticket_id": "T-099"}, {"description": "c"}]
    assign_ticket_ids(steps)
    assert steps[0]["ticket_id"] == "T-001"
    assert steps[1]["ticket_id"] == "T-099"  # preserved
    assert steps[2]["ticket_id"] == "T-003"


# ---------------------------------------------------------------------------
# markdown rendering
# ---------------------------------------------------------------------------


def test_render_plain_steps_byte_compatible():
    steps = [
        {"description": "First", "done": False, "depends_on": []},
        {"description": "Second", "status": "in_progress", "depends_on": [0]},
    ]
    lines = render_todo_markdown(steps)
    assert lines[0] == "# Agent TODO\n"
    assert lines[1] == "- [ ] **Step 1:** First"
    assert lines[2] == "- [~] **Step 2:** Second *(depends on: Step 1)*"


def test_render_goal_header():
    lines = render_todo_markdown([{"description": "a"}], goal="Ship the feature")
    assert lines[0] == "# Agent TODO\n"
    assert lines[1] == "Goal: Ship the feature\n"
    assert lines[2] == "- [ ] **Step 1:** a"


def test_render_ticket_subfields():
    steps = [
        {
            "description": "Build widget",
            "acceptance_criteria": ["renders", "passes tests"],
            "verify": ["python -m pytest -q"],
            "deliverables": ["src/widget.py"],
            "assumptions": ["python 3.11"],
            "research_mode": "offline",
            "done": False,
        }
    ]
    lines = render_todo_markdown(steps)
    assert "- [ ] **Step 1:** Build widget" in lines
    assert "  - Acceptance criteria:" in lines
    assert "    - [ ] renders" in lines
    assert "    - [ ] passes tests" in lines
    assert any(line.startswith("  - Verify: `python -m pytest -q`") for line in lines)
    assert "  - Deliverables: src/widget.py" in lines
    assert "  - Research mode: offline" in lines


# ---------------------------------------------------------------------------
# _save_todo goal persistence + manage_todo integration
# ---------------------------------------------------------------------------


def test_save_todo_persists_goal_in_markdown(tmp_path):
    steps = [{"description": "a", "done": False, "depends_on": []}]
    _save_todo(str(tmp_path), steps, goal="Reach the goal")
    md = (agent_context_path(tmp_path) / "TODO.md").read_text(encoding="utf-8")
    assert "Goal: Reach the goal" in md
    # JSON stays a plain list of steps (consumers unchanged)
    data = _load_todo_json(str(tmp_path))
    assert isinstance(data, list)


def test_manage_todo_create_with_ticket_dicts_and_goal(tmp_path):
    res = manage_todo(
        "create",
        str(tmp_path),
        goal="Long horizon goal",
        steps=[
            {"description": "Step A", "acceptance_criteria": ["A done"]},
            {"description": "Step B", "verify": ["python -m pytest -q"]},
        ],
        depends_on=[None, [0]],
    )
    assert res["status"] == "ok"
    assert res["goal"] == "Long horizon goal"
    saved = res["steps"]
    assert saved[0]["ticket_id"] == "T-001"
    assert saved[1]["ticket_id"] == "T-002"
    assert saved[0]["acceptance_criteria"] == ["A done"]
    assert saved[1]["verify"] == ["python -m pytest -q"]
    md = (agent_context_path(tmp_path) / "TODO.md").read_text(encoding="utf-8")
    assert "Goal: Long horizon goal" in md
    assert "- Acceptance criteria:" in md
    # JSON round-trip keeps the machine-readable ticket fields
    data = _load_todo_json(str(tmp_path))
    assert data[0]["acceptance_criteria"] == ["A done"]


def test_manage_todo_create_rejects_bad_ticket(tmp_path):
    res = manage_todo("create", str(tmp_path), steps=[{"description": "ok"}, {"nope": 1}])
    assert res["status"] == "error"
    assert "description" in res["error"]


# ---------------------------------------------------------------------------
# Jira payload + backend seam
# ---------------------------------------------------------------------------


def test_to_jira_payload_mapping():
    step = {
        "ticket_id": "T-007",
        "description": "Fix the bug",
        "acceptance_criteria": ["bug gone"],
        "verify": ["pytest"],
        "research_mode": "repo",
    }
    payload = to_jira_payload(step, 6, project_key="PLAT")
    fields = payload["fields"]
    assert fields["project"]["key"] == "PLAT"
    assert fields["summary"] == "[T-007] Fix the bug"
    assert fields["issuetype"]["name"] == "Task"
    assert "bug gone" in fields["description"]
    assert "pytest" in fields["description"]
    assert "ticket:T-007" in fields["labels"]
    assert "research:repo" in fields["labels"]


def test_offline_backend_satisfies_protocol():
    backend = OfflineTicketBackend()
    assert isinstance(backend, TicketBackend)
    payload = to_jira_payload({"description": "x"}, 0)
    key = backend.export_ticket(payload)
    assert key.startswith("offline:")
    assert backend.exported == [payload]
    assert backend.fetch_tickets() == []


# ---------------------------------------------------------------------------
# anchor re-injection
# ---------------------------------------------------------------------------


def test_anchor_unchanged_without_goal_or_criteria():
    anchor = render_active_plan_anchor(
        {
            "current_step": 0,
            "current_plan": [
                {"description": "One", "completed": False},
                {"description": "Two", "completed": False},
            ],
        }
    )
    assert not anchor.startswith("GOAL:")
    assert "ACCEPTANCE CRITERIA" not in anchor
    assert "ACTIVE PLAN (step 1 of 2):" in anchor


def test_anchor_includes_goal_and_acceptance_criteria():
    anchor = render_active_plan_anchor(
        {
            "goal": "Ship long-horizon tickets",
            "current_step": 1,
            "current_plan": [
                {"description": "Plan", "completed": True},
                {
                    "description": "Implement",
                    "acceptance_criteria": ["tests pass", "docs updated"],
                },
            ],
        }
    )
    lines = anchor.splitlines()
    assert lines[0] == "GOAL: Ship long-horizon tickets"
    assert "ACTIVE PLAN (step 2 of 2):" in anchor
    assert "ACCEPTANCE CRITERIA (current step):" in anchor
    assert "  - tests pass" in anchor
    assert "  - docs updated" in anchor

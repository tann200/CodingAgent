"""tests/unit/test_au10_requirements_grill.py — AU-10: tier-differentiated grill + churn-away contract.

Named tests pinned by the AU-10 TASKLIST line (OWNER DECISION 2026-12-25):

1. decisions schema + redaction — ``.codingAgent/decisions.json`` carries the
   grill decision record (question / answer / rationale / assumed defaults /
   open risks) and secrets never enter: the record is a session-store
   artifact and is REDACTION-PINNED at the sink.
2. unattended grill never asks — the contract pre-answers every qualifying
   question with a documented assumption and never stalls mid-run (the
   AU-7 no-mid-run-questions contract is its enforcement backbone).
3. small-tier deterministic trigger — fires on multi-part prompts and
   no-ops on single-focus (TG-27 lesson: catalog-only under-fires on small
   tiers); it rides the trailing ``<turn_state>`` route (TG-9), so the
   TG-23 system-prompt ceilings stay green.
4. the ``requirements_grill`` skill ships with valid front matter and the
   tier-differentiated contract (SMALL exhaustive front-load; MEDIUM leaner
   verbal clarification — leanness preserved).

Grounding: analysis/2026-12-22-long-horizon-autonomy-plan.md (Phase B),
analysis/2026-12-25-harness-task-decomposition-comparison.md.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from src.core.context.turn_state_reminder import (
    count_task_parts,
    select_grill_trigger,
)

SKILLS_DIR = Path(__file__).resolve().parents[2] / "src" / "config" / "agent-brain" / "skills"
GRILL_SKILL = SKILLS_DIR / "requirements_grill.md"

# Same fixture as tests/unit/test_dp10_headless_redaction_sinks.py.
SECRET = "sk-1234567890abcdefghijklmnopqrstuv"

MULTI_PART_LIST_TASK = "1. Add a login page.\n2. Fix the session timeout bug.\n3. Update the README."
MULTI_PART_CONJOINED_TASK = "Add a login page and fix the session timeout bug."
SINGLE_FOCUS_TASK = "Fix the bug in app.py"

QUESTION = "Should the clock be monotonic?"
ANSWER = "Yes — use time.monotonic()."
RATIONALE = "Wall clock jumps across DST."
DEFAULTS = ["Timezone is UTC."]
RISKS = ["Clock source unverified on target hosts."]


def _decisions_file(tmp_path: Path) -> Path:
    from src.tools.tools_config import agent_context_path

    return agent_context_path(tmp_path) / "decisions.json"


def _grill_decision(store, session_id: str, **overrides) -> None:
    kwargs = dict(
        question=QUESTION,
        answer=ANSWER,
        rationale=RATIONALE,
        assumed_defaults=DEFAULTS,
        open_risks=RISKS,
    )
    kwargs.update(overrides)
    store.add_grill_decision(session_id, **kwargs)


# ---------------------------------------------------------------------------
# 1. small-tier deterministic trigger (TG-27 lesson; TG-9 route)
# ---------------------------------------------------------------------------


def test_count_task_parts_detects_list_and_verb_parts() -> None:
    assert count_task_parts(MULTI_PART_LIST_TASK) >= 2
    assert count_task_parts(MULTI_PART_CONJOINED_TASK) >= 2
    assert count_task_parts(SINGLE_FOCUS_TASK) == 1
    assert count_task_parts("") == 0
    assert count_task_parts(None) == 0


def test_select_grill_trigger_fires_on_multi_part_prompt() -> None:
    trigger = select_grill_trigger(MULTI_PART_LIST_TASK, "small")
    assert trigger.startswith("<grill_trigger>")
    assert trigger.rstrip().endswith("</grill_trigger>")
    lower = trigger.lower()
    # The compact contract must be self-contained: small tiers collapse the
    # bundled skill catalog to one line (TG-27), so the trigger cannot rely
    # on the skill body reaching the prompt.
    assert "behavior-changing" in lower
    assert "one at a time" in lower
    assert "recommended answer" in lower
    assert "no user available" in lower
    assert "pre-answer every qualifying question" in lower
    assert "documented assumption" in lower
    assert "never stall" in lower
    assert "churn away" in lower
    assert "secrets never enter" in lower
    # stable part count so the reminder text is turn-invariant (FA26-F4)
    assert "3 parts" in trigger


def test_select_grill_trigger_noops_on_single_focus() -> None:
    assert select_grill_trigger(SINGLE_FOCUS_TASK, "small") == ""
    assert select_grill_trigger("", "small") == ""
    assert select_grill_trigger(None, "small") == ""


def test_select_grill_trigger_small_tier_only() -> None:
    # MEDIUM/FRONTIER keep leanness: the grill reaches them through the
    # skill catalog, not a harness-injected trigger.
    assert select_grill_trigger(MULTI_PART_LIST_TASK, "medium") == ""
    assert select_grill_trigger(MULTI_PART_LIST_TASK, "frontier") == ""
    assert select_grill_trigger(MULTI_PART_LIST_TASK, None) == ""


def test_trigger_text_is_stable_across_turns() -> None:
    # keep_sent_notes (FA26-F4) re-adds the reminder only when its text
    # changes; the trigger must carry no turn-varying content.
    first = select_grill_trigger(MULTI_PART_LIST_TASK, "small")
    second = select_grill_trigger(MULTI_PART_LIST_TASK, "small")
    assert first == second and first != ""


# ---------------------------------------------------------------------------
# 2. TG-9 route: the trigger rides the trailing <turn_state>, never msg[0]
# ---------------------------------------------------------------------------


def _build_small_prompt(tmp_path: Path, task_description: str):
    from src.core.context.context_builder import ContextBuilder

    ContextBuilder.clear_cache()
    cb = ContextBuilder(working_dir=str(tmp_path))
    return cb.build_prompt(
        role_name="operational",
        active_skills=[],
        task_description=task_description,
        tools=[{"name": "read_file", "description": "Read a file."}],
        conversation=[],
        model_tier="small",
        model_name="qwen3-8b",
        provider_capabilities={"model": "qwen3-8b", "supports_native_tools": True},
        include_prior_context=False,
    )


def test_grill_trigger_rides_turn_state_route_outside_system_message(tmp_path: Path) -> None:
    msgs = _build_small_prompt(tmp_path, MULTI_PART_LIST_TASK)
    assert "<grill_trigger>" not in msgs[0]["content"]
    # the trailing reminder is appended last (TG-9) — the trigger rides it.
    assert msgs[-1]["content"].startswith("<turn_state>")
    assert "<grill_trigger>" in msgs[-1]["content"]


def test_grill_trigger_absent_for_single_focus_small_tier(tmp_path: Path) -> None:
    msgs = _build_small_prompt(tmp_path, SINGLE_FOCUS_TASK)
    assert "<grill_trigger>" not in msgs[0]["content"]
    assert "<grill_trigger>" not in msgs[-1]["content"]


# ---------------------------------------------------------------------------
# 3. decisions.json grill schema + REDACTION pin (session-store artifact)
# ---------------------------------------------------------------------------


def test_decisions_json_carries_grill_schema(tmp_path: Path) -> None:
    from src.core.memory.session_store import SessionStore

    store = SessionStore(workdir=str(tmp_path))
    _grill_decision(store, "sess-1")
    records = json.loads(_decisions_file(tmp_path).read_text(encoding="utf-8"))
    rec = next(r for r in records if r.get("question") == QUESTION)
    assert rec["answer"] == ANSWER
    assert rec["rationale"] == RATIONALE
    assert rec["assumed_defaults"] == DEFAULTS
    assert rec["open_risks"] == RISKS
    # the legacy projection stays meaningful for old readers
    assert rec["decision"] == ANSWER


def test_decisions_json_redacts_secrets_in_every_grill_field(tmp_path: Path) -> None:
    from src.core.memory.session_store import SessionStore

    store = SessionStore(workdir=str(tmp_path))
    _grill_decision(
        store,
        "sess-1",
        question=f"Which API key ({SECRET}) should the client present?",
        answer=f"Present key {SECRET} as a bearer token.",
        rationale=f"The gateway issued {SECRET} for this project.",
        assumed_defaults=[f"Key {SECRET} is still valid."],
        open_risks=[f"Rotate {SECRET} after launch."],
    )
    raw = _decisions_file(tmp_path).read_text(encoding="utf-8")
    assert SECRET not in raw
    assert "[REDACTED]" in raw
    # fail-closed at the sink: the DB row itself carries no raw secret
    stored = json.dumps(store.get_decisions("sess-1"))
    assert SECRET not in stored


def test_legacy_decisions_keep_their_shape_after_grill_schema(tmp_path: Path) -> None:
    # backward compatibility: a plain add_decision record still projects
    # decision/rationale with no grill keys forced onto it.
    from src.core.memory.session_store import SessionStore

    store = SessionStore(workdir=str(tmp_path))
    store.add_decision("sess-1", "complete: add login", "tests pass")
    _grill_decision(store, "sess-1")
    records = json.loads(_decisions_file(tmp_path).read_text(encoding="utf-8"))
    legacy = next(r for r in records if r.get("decision") == "complete: add login")
    assert legacy["rationale"] == "tests pass"
    assert not legacy.get("question")


def test_decisions_details_column_migrates_from_schema_v5(tmp_path: Path) -> None:
    # An old on-disk store (v5, no details_json column) must migrate, not
    # crash: ensure_tables creates the missing tables, the v6 migration adds
    # the column, and grill decisions then round-trip.
    from src.core.memory.session_store import SessionStore
    from src.tools.tools_config import agent_context_path

    ac_dir = agent_context_path(tmp_path)
    conn = sqlite3.connect(ac_dir / "session.db")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            rationale TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS schema_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        INSERT INTO schema_meta (key, value) VALUES ('schema_version', '5');
        """
    )
    conn.commit()
    conn.close()

    store = SessionStore(workdir=str(tmp_path))
    _grill_decision(store, "sess-old")
    records = json.loads(_decisions_file(tmp_path).read_text(encoding="utf-8"))
    rec = next(r for r in records if r.get("question") == QUESTION)
    assert rec["answer"] == ANSWER


def test_grill_decision_jsonl_export_import_roundtrip(tmp_path: Path) -> None:
    # The grill schema must survive the real session-store artifact lifecycle:
    # export_session_jsonl -> import_session_jsonl, through the production
    # facade stores (not a hand-written file).
    from src.core.memory.jsonl_io import export_session_jsonl, import_session_jsonl
    from src.core.memory.session_store import SessionStore

    src_store = SessionStore(workdir=str(tmp_path / "src"))
    _grill_decision(src_store, "sess-1")
    dest = tmp_path / "out.jsonl"
    assert export_session_jsonl(src_store, "sess-1", dest) >= 1

    dst_store = SessionStore(workdir=str(tmp_path / "dst"))
    sid = import_session_jsonl(dst_store, dest, session_id="sess-import")
    records = json.loads(_decisions_file(tmp_path / "dst").read_text(encoding="utf-8"))
    rec = next(r for r in records if r.get("session_id") == sid)
    assert rec["question"] == QUESTION
    assert rec["answer"] == ANSWER
    assert rec["rationale"] == RATIONALE
    assert rec["assumed_defaults"] == DEFAULTS
    assert rec["open_risks"] == RISKS


# ---------------------------------------------------------------------------
# 4. skill contract: unattended never asks; tier-differentiated front matter
# ---------------------------------------------------------------------------


def test_requirements_grill_skill_frontmatter_valid() -> None:
    from src.core.orchestration.agent_brain import _parse_front_matter

    assert GRILL_SKILL.exists(), "AU-10 deliverable: requirements_grill skill"
    fm = _parse_front_matter(GRILL_SKILL.read_text(encoding="utf-8"))
    assert fm is not None
    assert fm.get("name") == "requirements_grill"
    assert fm.get("description")
    assert fm.get("triggers")
    roles = fm.get("roles") or []
    assert "operational" in roles
    assert "operational-small" in roles


def test_unattended_grill_never_asks_contract() -> None:
    # The trigger carries the unattended contract (small tiers may never see
    # the skill body — TG-27), and the skill body carries the full contract:
    # interactive mode asks one at a time with recommended answers; unattended
    # mode pre-answers everything into documented assumptions and churns away
    # without mid-run stalls; the decision record is redaction-pinned.
    trigger = select_grill_trigger(MULTI_PART_LIST_TASK, "small").lower()
    assert "no user available" in trigger
    assert "pre-answer every qualifying question" in trigger
    assert "never stall" in trigger

    body = GRILL_SKILL.read_text(encoding="utf-8").lower()
    assert "behavior-changing" in body  # CONTRA qualification filter
    assert "one at a time" in body
    assert "recommended answer" in body
    assert "pre-answer" in body
    assert "documented assumption" in body
    assert "no mid-run stalls" in body
    assert "churn away" in body
    assert "decisions.json" in body
    assert "secrets never enter" in body
    # tier differentiation: SMALL exhaustive front-load, MEDIUM leaner.
    assert "exhaustive" in body
    assert "leaner" in body

"""FU23-H3 regression pins — single session-id resolver, no shared fallbacks.

The audit (docs/audit/2026-12-24-full-engineering-audit.md, FU23-H3
carry-over) filed cross-session contamination via three coexisting
fallback vocabularies for one concept: ``"unknown"`` (durable/memory
stores, SessionStore facade), ``"default"`` (token budget, checkpoint
thread key, agent session state) and raw ``None`` pass-through.  The
remediation unifies them behind ``src.core.memory.session_ids.
resolve_session_id``: a non-empty candidate passes through; a missing one
resolves to a per-process ``session-<hex>`` id (WARNING once per calling
context), so id-less paths in different processes never share a bucket.

Pins here: resolver contract, per-process isolation semantics, the
facade/durable-state/checkpoint/budget wiring, the three retargeted
legacy-vocabulary tests, and a source drift guard that forbids the
legacy fallback literals from re-entering ``src/``.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest

import src.core.memory.session_ids as session_ids
from src.core.memory.session_ids import FALLBACK_PREFIX, resolve_session_id

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _REPO_ROOT / "src"

# Legacy fallback forms the FU23-H3 remediation removed from src/ (the
# audit's site list plus the same shapes elsewhere).  Any re-entry must
# fail this guard and be re-litigated deliberately.
_FORBIDDEN_FALLBACK_PATTERNS = (
    # session_id or "unknown" / or 'default'
    re.compile(r"""session_id\s+or\s+['"](?:unknown|default)['"]"""),
    # session_id = "default" / session_id: str = "default" (assignment or signature default)
    re.compile(r"""session_id\s*(?::\s*[^=\n]+?)?\s*=\s*['"](?:unknown|default)['"]"""),
    # {"session_id": "default", ...} / state.get("session_id", "default")
    re.compile(r"""['"]session_id['"]\s*[,:]\s*['"](?:unknown|default)['"]"""),
    # getattr(orch, "_current_task_id", "default") and the None) or "default" form
    re.compile(r"""_current_task_id['"]\s*,\s*(?:None\)\s*or\s*)?['"]default['"]"""),
    # self._task_id or "unknown" / or "default"
    re.compile(r"""_task_id\s+or\s+['"](?:unknown|default)['"]"""),
)


# ---------------------------------------------------------------------------
# Resolver contract
# ---------------------------------------------------------------------------


def test_resolver_passes_through_non_empty_candidate():
    assert resolve_session_id("task-abc", context="test-passthrough") == "task-abc"


@pytest.mark.parametrize("falsy", [None, "", "   "])
def test_resolver_fallback_is_process_stable_and_unique_vocabulary(falsy, monkeypatch):
    monkeypatch.setattr(session_ids, "_fallback_id", None)
    monkeypatch.setattr(session_ids, "_warned_contexts", set())
    sid = resolve_session_id(falsy, context="test-stability")
    assert sid.startswith(FALLBACK_PREFIX)
    # Stable within the process: every id-less call returns the same id.
    assert resolve_session_id(None, context="test-stability") == sid
    # The legacy shared buckets are gone from the vocabulary.
    assert sid not in ("unknown", "default")


def test_simulated_second_process_gets_a_different_bucket(monkeypatch):
    # A fresh module state models a second process: id-less sessions in
    # different processes must never share one bucket (FU23-H3).
    monkeypatch.setattr(session_ids, "_fallback_id", None)
    monkeypatch.setattr(session_ids, "_warned_contexts", set())
    first = resolve_session_id(None, context="proc-a")
    monkeypatch.setattr(session_ids, "_fallback_id", None)
    second = resolve_session_id(None, context="proc-b")
    assert first != second
    assert first.startswith(FALLBACK_PREFIX) and second.startswith(FALLBACK_PREFIX)


def test_resolver_warns_once_per_context(monkeypatch):
    # Cannot use pytest's caplog fixture because tests are run with
    # -p no:logging (which disables the logging plugin).  Use a manual
    # logging.Handler instead (repo pattern).
    monkeypatch.setattr(session_ids, "_fallback_id", None)
    monkeypatch.setattr(session_ids, "_warned_contexts", set())
    captured: list = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record)

    handler = _Capture(level=logging.WARNING)
    target_logger = logging.getLogger(session_ids.logger.name)
    target_logger.addHandler(handler)
    try:
        resolve_session_id(None, context="ctx-a")
        resolve_session_id(None, context="ctx-a")  # memoized: no second warning
        resolve_session_id(None, context="ctx-b")  # new context: warns again
    finally:
        target_logger.removeHandler(handler)

    messages = [r.getMessage() for r in captured if r.levelno >= logging.WARNING]
    assert len(messages) == 2
    assert any("ctx-a" in m for m in messages)
    assert any("ctx-b" in m for m in messages)


# ---------------------------------------------------------------------------
# Wiring pins: facade, durable state, checkpoint thread key, token budget
# ---------------------------------------------------------------------------


def test_facade_falsy_session_id_lands_on_process_fallback_bucket(tmp_path):
    from src.core.memory.session_store import SessionStore

    store = SessionStore(workdir=str(tmp_path))
    try:
        fallback = resolve_session_id(None, context="test-facade")
        store.add_message(session_id="", role="user", content="hello-fu23-h3")
        # The write lands in the per-process fallback bucket...
        rows = store.get_messages(session_id=fallback)
        assert rows, "facade write did not reach the process fallback bucket"
        assert any("hello-fu23-h3" in str(row) for row in rows)
        # ...and the legacy shared "unknown" bucket stays empty.
        assert store.get_messages(session_id="unknown") == []
    finally:
        store.close()


def test_durable_step_state_resolver_uses_process_fallback():
    from src.core.orchestration.durable_step_state import _resolve_session_id

    sid = _resolve_session_id(None, None)
    assert sid == resolve_session_id(None, context="durable-step-state")
    assert sid != "unknown"

    class _Orch:
        _current_task_id = "task-42"

    # Real identities still win over the resolver.
    assert _resolve_session_id(_Orch(), None) == "task-42"
    assert _resolve_session_id(None, {"session_id": "s-1"}) == "s-1"


def test_checkpoint_thread_key_is_not_the_default_literal():
    from src.core.orchestration.graph.checkpoint_saver import _safe_thread_id, thread_key

    key = thread_key(object())  # an orchestrator without a task id
    assert key == resolve_session_id(None, context="checkpoint-thread-key")
    assert key != "default"
    # The fallback id must stay filename-safe for the checkpoint temp path.
    assert _safe_thread_id(key) == key


def test_token_budget_check_budget_keys_process_fallback_bucket():
    from src.core.orchestration.token_budget import TokenBudgetMonitor

    monitor = TokenBudgetMonitor()
    monitor.check_budget({"history": []})  # state without a session_id key
    fallback = resolve_session_id(None, context="token-budget")
    assert fallback in monitor._budgets
    assert "default" not in monitor._budgets


# ---------------------------------------------------------------------------
# Drift guard: the legacy fallback literals must not re-enter src/
# ---------------------------------------------------------------------------


def test_no_legacy_session_fallback_literals_in_src():
    """FU23-H3 vocabulary unification tripwire (FU23-M13 drift-guard class).

    The resolver is the only sanctioned way to cope with a missing session
    id.  If a legacy ``or "unknown"`` / ``or "default"`` / literal-assignment
    form re-enters src/, id-less sessions silently start sharing buckets
    again — fail here and route through ``resolve_session_id`` instead.
    Roots are ``__file__``-resolved so the guard cannot fail open when
    pytest runs outside the repo root (the DE26-13 lesson).
    """
    assert _SRC_DIR.is_dir(), f"src root not found at {_SRC_DIR}"
    offenders = []
    for py in sorted(_SRC_DIR.rglob("*.py")):
        text = py.read_text(encoding="utf-8", errors="replace")
        for pattern in _FORBIDDEN_FALLBACK_PATTERNS:
            for match in pattern.finditer(text):
                offenders.append(
                    f"{py.relative_to(_REPO_ROOT).as_posix()}: {match.group(0)!r}"
                )
    assert offenders == [], (
        "Legacy session-id fallback literals re-entered src/ (FU23-H3):\n"
        + "\n".join(offenders)
    )

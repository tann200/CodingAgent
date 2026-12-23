"""AU-13/SEC23-H1: enforcement-honesty gates on durable verification records.

On hosts that do not actually enforce filesystem/network isolation (Windows job
object backend, un-sandboxed bash), receipts claiming ``sandbox_enforced`` must
not mint confirmed durable evidence or terminal receipts. The debt-side
negative path is covered by loop-guards case 5
(test_validation_authority_and_loop_guards.py); the job-object honesty
attributes are pinned in test_sandbox_windows.py (routing fake + live test).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import src.core.orchestration.durable_step_state as dss_mod
import src.core.orchestration.graph.validation_authority as va_mod
import src.tools.sandbox as sandbox_mod
from src.core.orchestration.durable_step_state import (
    persist_terminal_receipt,
    persist_verification_evidence,
)


class _FakeStore:
    def __init__(self) -> None:
        self.evidence: List[Dict[str, Any]] = []

    def record_verification_evidence(self, sid: str, **kwargs: Any) -> None:
        self.evidence.append({"session_id": sid, **kwargs})

    def record_action_revision(self, sid: str, **kwargs: Any) -> None:
        pass


def _fake_orch(store: _FakeStore) -> Any:
    return SimpleNamespace(session_store=store, session_id="s1", private=False)


def _set_predicate(monkeypatch, value: Any) -> None:
    # Lazy in-function imports in the gate helpers re-fetch the module attribute
    # at call time, so patching the module attribute is sufficient.
    monkeypatch.setattr(sandbox_mod, "sandbox_enforces_fs_and_network", value)


def test_host_gate_fail_closed_on_predicate_error(monkeypatch) -> None:
    def boom() -> bool:
        raise RuntimeError("probe exploded")

    _set_predicate(monkeypatch, boom)
    assert va_mod._host_enforces_sandbox() is False
    assert dss_mod._host_enforces_sandbox() is False


def test_host_gate_true_only_on_enforcing_host(monkeypatch) -> None:
    _set_predicate(monkeypatch, lambda: True)
    assert va_mod._host_enforces_sandbox() is True
    assert dss_mod._host_enforces_sandbox() is True
    _set_predicate(monkeypatch, lambda: False)
    assert va_mod._host_enforces_sandbox() is False
    assert dss_mod._host_enforces_sandbox() is False


def _persist_evidence(orch: Any, raw: Dict[str, Any]) -> None:
    persist_verification_evidence(
        orch,
        {"session_id": "s1"},
        results={"tests": raw},
        verification_passed=True,
        settlement="verified",
    )


def test_durable_evidence_raw_claim_gated_on_non_enforcing_host(monkeypatch) -> None:
    _set_predicate(monkeypatch, lambda: False)
    store = _FakeStore()
    _persist_evidence(
        _fake_orch(store),
        {
            "status": "ok",
            "ok": True,
            "returncode": 0,
            "sandbox_enforced": True,
            "command": "pytest -q",
        },
    )
    assert len(store.evidence) == 1
    ev = store.evidence[0]
    assert ev["passed"] is True  # honest about the check outcome
    assert ev["sandbox_enforced"] is False  # but not about confinement
    assert ev["authority"] == "unconfirmed"


def test_durable_evidence_raw_claim_counts_on_enforcing_host(monkeypatch) -> None:
    _set_predicate(monkeypatch, lambda: True)
    store = _FakeStore()
    _persist_evidence(
        _fake_orch(store),
        {
            "status": "ok",
            "ok": True,
            "returncode": 0,
            "sandbox_enforced": True,
            "command": "pytest -q",
        },
    )
    assert len(store.evidence) == 1
    ev = store.evidence[0]
    assert ev["sandbox_enforced"] is True
    assert ev["authority"] == "confirmed"


def test_durable_evidence_commands_fallback_also_gated(monkeypatch) -> None:
    commands_raw = {
        "status": "ok",
        "ok": True,
        "returncode": 0,
        "commands": [
            {"sandbox_enforced": True, "command": "pytest -q"},
            {"sandbox_enforced": True, "command": "mypy src"},
        ],
    }

    _set_predicate(monkeypatch, lambda: False)
    store = _FakeStore()
    _persist_evidence(_fake_orch(store), dict(commands_raw))
    assert len(store.evidence) == 1
    ev = store.evidence[0]
    assert ev["sandbox_enforced"] is False
    assert ev["authority"] == "unconfirmed"
    # Control flow preserved: command extraction still runs when the raw claim
    # is absent, independent of the enforcement gate.
    assert ev["command"] == "pytest -q"

    _set_predicate(monkeypatch, lambda: True)
    store2 = _FakeStore()
    _persist_evidence(_fake_orch(store2), dict(commands_raw))
    assert len(store2.evidence) == 1
    ev2 = store2.evidence[0]
    assert ev2["sandbox_enforced"] is True
    assert ev2["authority"] == "confirmed"


def test_durable_evidence_failed_check_mixed_with_one_claiming_enforcement(monkeypatch) -> None:
    _set_predicate(monkeypatch, lambda: False)
    store = _FakeStore()
    persist_verification_evidence(
        _fake_orch(store),
        {"session_id": "s1"},
        results={
            "lint": {"status": "ok", "ok": True, "returncode": 0, "sandbox_enforced": True},
            "tests": {"status": "fail", "ok": False, "returncode": 1, "sandbox_enforced": True},
        },
        verification_passed=False,
        settlement="unverified",
    )
    assert len(store.evidence) == 2
    by_name = {ev["check_name"]: ev for ev in store.evidence}
    assert by_name["lint"]["sandbox_enforced"] is False
    assert by_name["lint"]["authority"] == "unconfirmed"
    assert by_name["tests"]["passed"] is False
    assert by_name["tests"]["sandbox_enforced"] is False


def test_terminal_receipt_enforcement_gated(monkeypatch) -> None:
    receipt = {"outcome": "success", "exit_code": 0}

    _set_predicate(monkeypatch, lambda: False)
    store = _FakeStore()
    persist_terminal_receipt(_fake_orch(store), {"session_id": "s1"}, dict(receipt))
    assert len(store.evidence) == 1
    ev = store.evidence[0]
    assert ev["check_name"] == "terminal_receipt"
    assert ev["passed"] is True  # outcome stays honest
    assert ev["sandbox_enforced"] is False
    assert ev["authority"] == "unconfirmed"

    _set_predicate(monkeypatch, lambda: True)
    store2 = _FakeStore()
    persist_terminal_receipt(_fake_orch(store2), {"session_id": "s1"}, dict(receipt))
    assert len(store2.evidence) == 1
    ev2 = store2.evidence[0]
    assert ev2["passed"] is True
    assert ev2["sandbox_enforced"] is True
    assert ev2["authority"] == "confirmed"


def test_terminal_receipt_blocked_outcome_never_confirmed(monkeypatch) -> None:
    _set_predicate(monkeypatch, lambda: True)
    store = _FakeStore()
    persist_terminal_receipt(
        _fake_orch(store), {"session_id": "s1"}, {"outcome": "blocked"}
    )
    assert len(store.evidence) == 1
    ev = store.evidence[0]
    assert ev["passed"] is False
    assert ev["sandbox_enforced"] is False
    assert ev["authority"] == "unconfirmed"

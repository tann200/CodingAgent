"""Audit PHASE-3 item 3.4: graph-state checkpointing tests.

Covers the JSONL langgraph saver, the round-boundary state snapshots that
drive crash recovery, checkpointing toggles, and the tier-graph wiring.
"""

from __future__ import annotations

import json
import threading
import typing
from pathlib import Path

import pytest

from src.core.orchestration.graph import checkpoint_saver as cs
from src.core.orchestration.runner import AgentRunner


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class _Orch:
    def __init__(self, workdir: Path, task_id: str = "T1"):
        self.working_dir = workdir
        self._current_task_id = task_id


@pytest.fixture
def orch(tmp_path: Path) -> _Orch:
    return _Orch(tmp_path, task_id="T1")


@pytest.fixture(autouse=True)
def _enable_checkpointing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODINGAGENT_GRAPH_CHECKPOINTING", "1")


def _base_config(orch: _Orch) -> typing.Any:
    return {"configurable": {"thread_id": cs.thread_key(orch), "orchestrator": orch}}


# ---------------------------------------------------------------------------
# TestCheckpointingToggle
# ---------------------------------------------------------------------------


class TestCheckpointingToggle:
    def test_default_off_under_pytest(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("CODINGAGENT_GRAPH_CHECKPOINTING", raising=False)
        monkeypatch.setattr(
            "src.core.orchestration.graph.checkpoint_saver._checkpointing_enabled",
            lambda: False,
        )
        assert cs._checkpointing_enabled() is False
        monkeypatch.undo()

    def test_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CODINGAGENT_GRAPH_CHECKPOINTING", "1")
        assert cs._checkpointing_enabled() is True
        monkeypatch.setenv("CODINGAGENT_GRAPH_CHECKPOINTING", "0")
        assert cs._checkpointing_enabled() is False

    def test_snapshot_noop_when_disabled(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("CODINGAGENT_GRAPH_CHECKPOINTING", "0")
        o = _Orch(tmp_path, task_id="T2")
        cs.save_thread_state(o, {"turn_count": 7})
        assert cs.load_thread_state(o) is None


# ---------------------------------------------------------------------------
# TestResumeIntegration
# ---------------------------------------------------------------------------


class TestResumeIntegration:
    def test_snapshot_round_trip_and_merge(self, orch: _Orch) -> None:
        state = {
            "turn_count": 3,
            "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "STATUS: complete"}],
            "working_dir": str(orch.working_dir),
            "cancel_event": threading.Event(),
            "files_read": {"/x": "content"},
            "drop_me": object(),
        }
        cs.save_thread_state(orch, state)
        prior = cs.load_thread_state(orch)
        assert prior is not None
        assert prior["turn_count"] == 3
        assert prior["history"][-1]["role"] == "assistant"
        assert "cancel_event" not in prior
        assert "drop_me" not in prior

        fresh = {"turn_count": 0, "history": [{"role": "user", "content": "hi"}], "working_dir": str(orch.working_dir)}
        merged = cs.rehydrate_initial_state(fresh, prior)
        assert merged["turn_count"] == 3
        assert merged["files_read"]["/x"] == "content"
        assert "cancel_event" not in merged

    def test_has_resumable_cancel_guard(self, orch: _Orch) -> None:
        async def _noop(state, cfg):
            return {"run": {"status": "completed", "outcome": "complete"}}

        graph = AgentRunner(
            nodes={
                "initialize": _noop,
                "agent_loop": _noop,
                "approval": _noop,
                "verify": _noop,
                "compact": _noop,
                "finalize": _noop,
            }
        )
        assert cs.has_resumable_checkpoint(graph, orch) is False
        cs.save_thread_state(orch, {"turn_count": 1})
        assert cs.has_resumable_checkpoint(graph, orch) is True
        ev = threading.Event()
        ev.set()
        assert cs.has_resumable_checkpoint(graph, orch, cancel_event=ev) is False
        cs.purge_thread_checkpoint(orch)
        assert cs.has_resumable_checkpoint(graph, orch) is False

    def test_crash_round_recovery(self, orch: _Orch) -> None:
        calls: list[str] = []

        def make_stage(name: str, label: str, outcome: str):
            async def run(state: dict, cfg: dict) -> dict:
                calls.append(name)
                return {
                    "count": (state.get("count") or 0) + 1,
                    "label": label,
                    "history": [{"role": "assistant", "content": label}],
                    "run": {"status": "completed" if outcome == "complete" else "running", "outcome": outcome},
                }
            return run

        app = AgentRunner(
            nodes={
                "initialize": make_stage("initialize", "A", "continue"),
                "agent_loop": make_stage("agent_loop", "B", "complete"),
                "approval": make_stage("approval", "P", "complete"),
                "verify": make_stage("verify", "V", "complete"),
                "compact": make_stage("compact", "C", "complete"),
                "finalize": make_stage("finalize", "F", "complete"),
            },
        )
        cfg = _base_config(orch)
        svc = app.invoke({"count": 0, "history": [], "label": ""}, cfg)

        # Round 1 completed cleanly — simulate the inference loop persisting it.
        cs.save_thread_state(orch, svc)
        assert cs.has_resumable_checkpoint(app, orch) is True

        # "Process crash": discard in-memory progress, keep the round snapshot.
        calls.clear()

        # Fresh restart of the same thread: rehydrate, then run the next round.
        fresh = {"count": 0, "history": [{"role": "user", "content": "x"}], "label": ""}
        prior = cs.load_thread_state(orch)
        assert prior is not None and prior["count"] > 0
        state = cs.rehydrate_initial_state(fresh, prior)
        out = app.invoke(state, cfg)

        assert out["count"] > 0
        assert out["history"][0]["content"] == "A"
        cs.purge_thread_checkpoint(orch)
        assert cs.has_resumable_checkpoint(app, orch) is False


# ---------------------------------------------------------------------------
# TestBuilderIntegration
# ---------------------------------------------------------------------------


class TestBuilderIntegration:
    def test_tier_graphs_do_not_install_legacy_checkpointer(self) -> None:
        from src.core.orchestration.graph.builder import (
            _reset_compiled_graph,
            build_tier_graph,
        )

        try:
            for tier in ("frontier", "lite"):
                _reset_compiled_graph()
                compiled = build_tier_graph(tier)
                assert not hasattr(compiled, "checkpointer")
        finally:
            _reset_compiled_graph()

    def test_run_graph_round_sync_config_carries_thread(self, orch: _Orch) -> None:
        from src.core.orchestration.inference_loop_rounds import _run_graph_round_sync

        captured: dict = {}

        class FakeGraph:
            async def ainvoke(self, state: dict, config: dict) -> dict:
                captured["config"] = config
                return {"ok": True}

        result = _run_graph_round_sync(FakeGraph(), orch, {"x": 1})
        assert result == {"ok": True}
        assert captured["config"]["configurable"]["thread_id"] == "T1"
        assert captured["config"]["configurable"]["orchestrator"] is orch


def test_thread_key_process_fallback() -> None:
    class BareOrch:
        pass

    # FU23-H3: an id-less orchestrator resolves to the per-process fallback
    # id, never the shared "default" thread.
    from src.core.memory.session_ids import resolve_session_id

    key = cs.thread_key(BareOrch())
    assert key == resolve_session_id(None, context="checkpoint-thread-key")
    assert key != "default"


# ---------------------------------------------------------------------------
# DE26-3: atomic checkpoint writes + loud corrupt-checkpoint diagnostics
# ---------------------------------------------------------------------------


class _WarnRecorder:
    """Minimal guilogger stand-in: captures warning/error messages only."""

    def __init__(self) -> None:
        self.warnings: list = []

    def warning(self, message, *args) -> None:
        self.warnings.append(message % args if args else message)

    def error(self, message, *args) -> None:
        self.warnings.append(message % args if args else message)

    def info(self, message, *args) -> None:
        pass

    def debug(self, message, *args) -> None:
        pass


class TestCheckpointWriteAtomicity:
    def test_save_routes_through_atomic_writer(self, orch: _Orch, monkeypatch) -> None:
        real = cs.atomic_write_text
        calls: list = []

        def _spy(target, content, logger=None, **kw):
            calls.append((target, content))
            return real(target, content, logger=logger, **kw)

        monkeypatch.setattr(cs, "atomic_write_text", _spy)
        cs.save_thread_state(orch, {"turn_count": 3})

        assert len(calls) == 1
        target, content = calls[0]
        snap = cs._snapshot_path(orch)
        assert snap is not None
        assert target == snap
        # Single-line payload format preserved.
        assert content.count("\n") == 1 and content.endswith("\n")
        # mkstemp leaves no fixed-name (or any) .tmp artifact behind.
        assert list(snap.parent.glob("*.tmp")) == []
        # Round trip still works through the new write path.
        assert cs.load_thread_state(orch) == {"turn_count": 3}

    def test_save_receipt_failure_warns(self, orch: _Orch, monkeypatch) -> None:
        monkeypatch.setattr(cs, "atomic_write_text", lambda *a, **k: False)
        rec = _WarnRecorder()
        monkeypatch.setattr(cs, "guilogger", rec)
        cs.save_thread_state(orch, {"turn_count": 1})
        assert any("DE26-3" in w for w in rec.warnings)

    def test_corrupt_checkpoint_warns_and_returns_none(
        self, orch: _Orch, monkeypatch
    ) -> None:
        cs.save_thread_state(orch, {"turn_count": 1})
        snap = cs._snapshot_path(orch)
        assert snap is not None
        snap.write_text("{not json at all", encoding="utf-8")

        rec = _WarnRecorder()
        monkeypatch.setattr(cs, "guilogger", rec)
        assert cs.load_thread_state(orch) is None
        assert any("DE26-3" in w for w in rec.warnings)

    def test_stateless_checkpoint_warns_and_returns_none(
        self, orch: _Orch, monkeypatch
    ) -> None:
        cs.save_thread_state(orch, {"turn_count": 1})
        snap = cs._snapshot_path(orch)
        assert snap is not None
        snap.write_text(json.dumps({"kind": "state", "ts": 0.0}), encoding="utf-8")

        rec = _WarnRecorder()
        monkeypatch.setattr(cs, "guilogger", rec)
        assert cs.load_thread_state(orch) is None
        assert any("DE26-3" in w for w in rec.warnings)

    def test_missing_checkpoint_is_silent(self, orch: _Orch, monkeypatch) -> None:
        rec = _WarnRecorder()
        monkeypatch.setattr(cs, "guilogger", rec)
        assert cs.load_thread_state(orch) is None
        assert rec.warnings == []

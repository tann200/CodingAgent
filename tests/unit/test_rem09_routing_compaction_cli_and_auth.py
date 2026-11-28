"""REM-09 regression tests: routing, verification cancellation/deletion,
/compact persistence & unified MessageManager lock, TurnGroup-safe distiller &
CompactionEngine, headless CLI hygiene & ParallelWorktreeSession safety,
ConfigReloader weakref/atomic swap, and serialized OAuth refresh.
"""

from __future__ import annotations

import gc
import json
import subprocess
import threading
import time
import weakref
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. Approval routing & scope isolation
# ---------------------------------------------------------------------------


def test_route_after_approval_rejects_cancelled_even_with_stale_flags() -> None:
    from src.core.orchestration.graph.canonical_routing import route_after_approval

    stale_cancelled = {
        "plan_mode_approved": True,
        "preview_confirmed": True,
        "run": {"outcome": "cancelled", "status": "cancelled"},
    }
    assert route_after_approval(stale_cancelled) == "finalize"

    stale_rejected = {
        "plan_mode_approved": True,
        "run": {"outcome": "rejected", "status": "failed"},
    }
    assert route_after_approval(stale_rejected) == "finalize"

    explicit_continue = {
        "run": {"outcome": "continue", "status": "running"},
    }
    assert route_after_approval(explicit_continue) == "agent_loop"


@pytest.mark.asyncio
async def test_approval_node_preview_confirm_does_not_bleed_into_plan_mode_approved() -> None:
    from src.core.orchestration.graph.nodes.approval_node import (
        approval_node,
        compute_action_digest,
    )

    orch = SimpleNamespace(_plan_mode_approved=False)
    args = {"path": "foo.py", "content": "x = 1\n"}
    state = {
        "pending_preview_id": "prev-1",
        "pending_action": {
            "name": "write_file",
            "arguments": args,
            "digest": compute_action_digest("write_file", args),
        },
        "next_action": {"name": "write_file", "arguments": args},
        "run": {"status": "awaiting_approval", "outcome": "approval_required"},
    }
    config = {"configurable": {"orchestrator": orch}}

    async def _fake_wait(_state: Any, _cfg: Any) -> Dict[str, Any]:
        return {"preview_confirmed": True, "awaiting_user_input": False}

    with patch("src.core.orchestration.graph.nodes.approval_node._wait_for_user", side_effect=_fake_wait):
        res = await approval_node(state, config)

    assert res["run"]["outcome"] == "continue"
    assert orch._plan_mode_approved is False


# ---------------------------------------------------------------------------
# 2. verification_node cancellation & deletion loop bounds
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verification_node_honors_orch_cancel_event_before_deletion(tmp_path: Path) -> None:
    from src.core.orchestration.graph.nodes.verification_node import verification_node

    cancel_ev = threading.Event()
    cancel_ev.set()
    orch = SimpleNamespace(cancel_event=cancel_ev, _session_modified_files=set())
    state = {
        "working_dir": str(tmp_path),
        "last_result": {"result": {"status": "ok", "deleted": True, "path": "gone.py"}},
        "run": {"status": "running", "outcome": "verify"},
    }
    res = await verification_node(state, {"configurable": {"orchestrator": orch}})
    assert res["verification_passed"] is False
    assert res["run"]["status"] == "cancelled"
    assert res["run"]["outcome"] == "cancelled"


@pytest.mark.asyncio
async def test_verification_node_deletion_failure_increments_recoveries_and_stops(tmp_path: Path) -> None:
    from src.core.orchestration.graph.nodes.verification_node import verification_node

    still_here = tmp_path / "stubborn.py"
    still_here.write_text("x = 1\n", encoding="utf-8")

    state = {
        "working_dir": str(tmp_path),
        "last_result": {"result": {"status": "ok", "deleted": True, "path": "stubborn.py"}},
        "run": {"status": "running", "outcome": "verify", "recoveries": 1},
        "runtime": {"policy": {"recovery_limit": 1}},
    }
    res = await verification_node(state, {})
    assert res["verification_passed"] is False
    assert res["run"]["recoveries"] == 2
    assert res["run"]["status"] == "failed"
    assert res["run"]["outcome"] == "failed"


@pytest.mark.asyncio
async def test_verification_node_deletion_success_still_verifies_other_modified_files(tmp_path: Path) -> None:
    from src.core.orchestration.graph.nodes.verification_node import verification_node

    broken_py = tmp_path / "broken.py"
    broken_py.write_text("def broken(:\n", encoding="utf-8")

    state = {
        "working_dir": str(tmp_path),
        "modified_files": ["deleted.py", "broken.py"],
        "last_result": {"result": {"status": "ok", "deleted": True, "path": "deleted.py"}},
        "runtime": {"policy": {"verification_mode": "targeted", "recovery_limit": 0}},
        "run": {"status": "running", "outcome": "verify"},
    }
    res = await verification_node(state, {})
    assert res["verification_result"]["deletion_verification"]["status"] == "ok"
    assert res["verification_passed"] is False
    assert res["verification_result"]["syntax"]["status"] == "fail"


# ---------------------------------------------------------------------------
# 3. /compact writes back to msg_mgr + unified lock + CompactionEngine + distiller
# ---------------------------------------------------------------------------


def test_compact_context_impl_persists_compacted_history_and_resets_kv_cache(tmp_path: Path) -> None:
    from src.core.orchestration.message_manager import MessageManager
    from src.core.orchestration.orchestrator_helpers import compact_context_impl

    mm = MessageManager(max_tokens=100_000)
    for i in range(10):
        mm.append("user", f"Turn {i}: " + ("word " * 40))
        mm.append("assistant", f"Answer {i}: " + ("reply " * 40))

    kv_reset_called = False

    class _FakeKv:
        def reset(self) -> None:
            nonlocal kv_reset_called
            kv_reset_called = True

    orch = SimpleNamespace(
        msg_mgr=mm,
        _msg_mgr_lock=mm._lock,
        working_dir=tmp_path,
        event_bus=None,
        kv_cache_governor=_FakeKv(),
    )

    before_len = len(mm.messages)
    with patch("src.core.memory.distiller.distill_context", side_effect=RuntimeError("offline")):
        ok = compact_context_impl(orch)

    assert ok is True
    assert len(mm.messages) < before_len
    assert kv_reset_called is True


def test_orchestrator_unifies_msg_mgr_lock(tmp_path: Path) -> None:
    from src.core.orchestration.orchestrator import Orchestrator

    orch = Orchestrator(
        working_dir=tmp_path,
        allow_external_working_dir=True,
        defer_provider_probe=True,
        private=True,
    )
    try:
        assert orch._msg_mgr_lock is orch.msg_mgr._lock
    finally:
        orch.close()


def test_compaction_engine_uses_live_estimator_and_actually_compacts_deterministically(tmp_path: Path) -> None:
    from src.core.memory.compaction_engine import CompactionEngine

    history: List[Dict[str, Any]] = []
    for i in range(8):
        history.append({"role": "user", "content": f"user turn {i} " + ("abc " * 20)})
        history.append({"role": "assistant", "content": f"assistant turn {i} " + ("def " * 20)})

    engine = CompactionEngine(history, working_dir=tmp_path, prefer_deterministic=True)
    assert engine._estimate_tokens(history) > 100
    res = engine.compact()
    assert res.success is True
    assert res.method == "deterministic"
    assert len(res.compacted_history) < len(history)


def test_distill_context_preserves_atomic_tool_turn_groups(tmp_path: Path) -> None:
    from src.core.memory import distiller

    messages: List[Dict[str, Any]] = [
        {"role": "user", "content": "start " + ("x" * 2000)},
        {"role": "assistant", "content": "mid " + ("y" * 2000)},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "tc_a", "function": {"name": "read_file", "arguments": '{"path": "a.py"}'}},
                {"id": "tc_b", "function": {"name": "read_file", "arguments": '{"path": "b.py"}'}},
            ],
        },
        {"role": "tool", "tool_call_id": "tc_a", "content": "contents of a"},
        {"role": "tool", "tool_call_id": "tc_b", "content": "contents of b"},
        {"role": "assistant", "content": "done reading both"},
        {"role": "user", "content": "next step"},
        {"role": "assistant", "content": "working on it"},
    ]

    with (
        patch.object(distiller, "compact_messages_to_prose", return_value="Summary of work."),
        patch.object(
            distiller,
            "_call_llm_sync",
            return_value='{"current_task": "t", "current_state": "s", "next_step": "n"}',
        ),
        patch("src.core.config_loader.get", return_value=100),
    ):
        out = distiller.distill_context(messages, working_dir=tmp_path)

    compacted = out.get("_compacted_history") or []
    assert compacted
    # Must never contain an orphan role="tool" message without its preceding assistant.tool_calls
    for idx, msg in enumerate(compacted):
        if msg.get("role") == "tool":
            assert idx > 0
            # Walk back over consecutive tool messages to find the assistant with tool_calls
            j = idx - 1
            while j >= 0 and compacted[j].get("role") == "tool":
                j -= 1
            assert j >= 0
            assert compacted[j].get("role") == "assistant" and compacted[j].get("tool_calls")


# ---------------------------------------------------------------------------
# 4. Headless CLI hygiene & ParallelWorktreeSession safety
# ---------------------------------------------------------------------------


def test_main_headless_tty_fast_fails_instead_of_hanging(capsys: pytest.CaptureFixture[str]) -> None:
    import src.main as main_mod

    fake_stdin = MagicMock()
    fake_stdin.isatty.return_value = True
    fake_stdin.read.side_effect = AssertionError("stdin.read() should never be called on TTY")

    with patch.object(main_mod.sys, "stdin", fake_stdin):
        rc = main_mod.main(["--output-format", "json"])

    assert rc == 2
    out = capsys.readouterr().out.strip()
    payload = json.loads(out)
    assert payload["status"] == "failed"
    assert "TTY" in payload["error"]


def test_headless_runner_resume_session_appends_task_closes_orch_and_redacts_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from src.cli.headless_runner import run_headless

    session_file = tmp_path / "saved.json"
    session_file.write_text(
        json.dumps(
            {
                "version": 1,
                "session_id": "sess-rem09",
                "task_name": "old",
                "working_dir": str(tmp_path),
                "messages": [{"role": "user", "content": "earlier question"}],
            }
        ),
        encoding="utf-8",
    )

    fake_orch = MagicMock()
    fake_orch.event_bus = MagicMock()
    fake_orch._usage_buffer = {"input_tokens": 10, "output_tokens": 5}
    fake_orch.run_agent_once.return_value = {
        "status": "completed",
        "assistant_message": "done with sk-1234567890abcdefghijklmnop",
    }

    with patch("src.core.orchestration.orchestrator.Orchestrator", return_value=fake_orch):
        rc = run_headless(
            task="follow-up task",
            output_format="json",
            workdir=str(tmp_path),
            resume_session=str(session_file),
            private=True,
        )

    assert rc == 0
    fake_orch.close.assert_called_once()
    sent_messages = fake_orch.run_agent_once.call_args.kwargs["messages"]
    assert len(sent_messages) == 2
    assert sent_messages[0]["content"] == "earlier question"
    assert sent_messages[1] == {"role": "user", "content": "follow-up task"}

    stdout = capsys.readouterr().out.strip()
    assert "sk-1234567890abcdefghijklmnop" not in stdout
    parsed = json.loads(stdout)
    assert parsed["status"] in ("complete", "completed")


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=str(repo), check=True, capture_output=True)
    (repo / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)


def test_parallel_worktree_excludes_codingagent_dir_and_preserves_worktree_on_commit_failure(
    tmp_path: Path,
) -> None:
    from src.cli.headless_stream import ParallelWorktreeSession

    # 1) .codingAgent artifacts are never swept into squash-merge
    repo1 = tmp_path / "repo_exclude"
    _init_repo(repo1)
    sess1 = ParallelWorktreeSession(repo1)
    wt1 = sess1.create()
    (wt1 / "real_change.py").write_text("print(1)\n", encoding="utf-8")
    (wt1 / ".codingAgent").mkdir()
    (wt1 / ".codingAgent" / "trace.json").write_text('{"secret": 1}\n', encoding="utf-8")

    res1 = sess1.finalize(print_fn=lambda _: None)
    assert res1["status"] == "merged"
    assert (repo1 / "real_change.py").exists()
    assert not (repo1 / ".codingAgent").exists()

    # 2) Failed git commit preserves worktree instead of deleting user edits
    repo2 = tmp_path / "repo_commit_fail"
    _init_repo(repo2)
    sess2 = ParallelWorktreeSession(repo2)
    wt2 = sess2.create()
    (wt2 / "important.py").write_text("keep_me = True\n", encoding="utf-8")

    from src.cli import headless_stream as _hs

    real_run_git = _hs._run_git

    def _failing_commit_run_git(cwd: Path, args: List[str]) -> subprocess.CompletedProcess[str]:
        if "commit" in args:
            return subprocess.CompletedProcess(
                args=["git", *args], returncode=1, stdout="", stderr="pre-commit hook failed"
            )
        return real_run_git(cwd, args)

    try:
        with patch.object(_hs, "_run_git", side_effect=_failing_commit_run_git):
            res2 = sess2.finalize(print_fn=lambda _: None)
        assert res2["status"] == "commit_failed"
        assert wt2.exists()
        assert (wt2 / "important.py").read_text(encoding="utf-8") == "keep_me = True\n"
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt2)],
            cwd=str(repo2),
            capture_output=True,
        )


# ---------------------------------------------------------------------------
# 5. ConfigReloader weakref GC & atomic registry swap
# ---------------------------------------------------------------------------


def test_config_reloader_does_not_leak_orchestrator_strong_reference() -> None:
    from src.core.config_hot_reload import ConfigReloader
    from src.core.orchestration.orchestrator_config_reload import register_config_reload_handlers

    reloader = ConfigReloader(initial_load=False)
    try:
        class _DummyOrch:
            pass

        dummy = _DummyOrch()
        ref = weakref.ref(dummy)
        with patch("src.core.config_hot_reload.get_config_reloader", return_value=reloader):
            register_config_reload_handlers(dummy)
        del dummy
        gc.collect()
        assert ref() is None
        # Invoking callbacks prunes the dead callback cleanly without raising
        reloader._invoke_callbacks(None)
    finally:
        reloader.stop()


# ---------------------------------------------------------------------------
# 6. GitHub Copilot OAuth serialized token refresh
# ---------------------------------------------------------------------------


def test_github_copilot_oauth_refresh_serialized_across_concurrent_threads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.core.inference.adapters import github_copilot_auth as gca

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    # Write a near-expiry token
    gca.save_token(
        gca.TokenResult(
            access_token="ghu_old_token",
            refresh_token="ghr_refresh_1",
            expires_in=10,  # within TOKEN_REFRESH_MARGIN (300s)
        )
    )

    refresh_calls = 0
    refresh_calls_lock = threading.Lock()
    barrier = threading.Barrier(4)

    def _slow_refresh(refresh_tok: str, domain: str = "github.com") -> Any:
        nonlocal refresh_calls
        time.sleep(0.05)
        with refresh_calls_lock:
            refresh_calls += 1
        return gca.TokenResult(
            access_token="ghu_fresh_token",
            refresh_token="ghr_refresh_2",
            expires_in=3600,
        )

    results: List[str | None] = []

    def _worker() -> None:
        barrier.wait()
        results.append(gca.load_token())

    with patch.object(gca, "refresh_access_token", side_effect=_slow_refresh):
        threads = [threading.Thread(target=_worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert refresh_calls == 1
    assert results == ["ghu_fresh_token"] * 4

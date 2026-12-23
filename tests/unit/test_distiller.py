import json
import pytest
from unittest.mock import patch
from src.core.memory.distiller import distill_context


def test_distill_context_success(tmp_path):
    expected_output = {
        "current_task": "Write test cases for MVP",
        "completed_steps": ["Read MVP roadmap", "Created ContextBuilder tests"],
        "next_step": "Create distiller tests",
        "current_state": "in progress",
        "files_modified": [],
        "errors_resolved": [],
    }

    (tmp_path / ".codingAgent").mkdir(parents=True, exist_ok=True)

    with patch(
        "src.core.memory.distiller._call_llm_sync",
        return_value=json.dumps(expected_output),
    ):
        result = distill_context(
            [{"role": "user", "content": "Let's do this."}],
            working_dir=tmp_path,
        )

    assert result["current_task"] == "Write test cases for MVP"

    task_state_file = tmp_path / ".codingAgent" / "TASK_STATE.md"
    assert task_state_file.exists()
    content = task_state_file.read_text()
    assert "Write test cases for MVP" in content
    assert "- Read MVP roadmap" in content
    assert "Create distiller tests" in content


def test_distill_context_empty_messages(tmp_path):
    result = distill_context([], working_dir=tmp_path)
    assert result == {}


def test_distill_context_llm_failure(tmp_path):
    with patch(
        "src.core.memory.distiller._call_llm_sync",
        return_value="This is not valid JSON.",
    ):
        result = distill_context(
            [{"role": "user", "content": "test"}],
            working_dir=tmp_path,
        )
    assert result == {}


# ---------------------------------------------------------------------------
# C9: _call_llm_sync must not call asyncio.run() from inside a running loop
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_call_llm_sync_safe_inside_running_loop():
    """C9: _call_llm_sync must work when called from within an async context.

    Previously, _call_llm_sync called asyncio.run() even when a loop was already
    running (detected via asyncio.get_running_loop()), which raises:
        RuntimeError: This function cannot be called when another event loop is running
    The fix dispatches the coroutine to a fresh ThreadPoolExecutor thread.
    """
    from src.core.memory.distiller import _call_llm_sync

    async def _fake_call_model(*_args, **_kwargs):
        return {"choices": [{"message": {"content": "hello from async"}}]}

    # call_model is imported locally inside _call_llm_sync, so patch it at source
    with patch(
        "src.core.inference.llm_manager.call_model", side_effect=_fake_call_model
    ):
        # This must not raise RuntimeError even though we are inside an async test
        result = _call_llm_sync([{"role": "user", "content": "hi"}])

    assert result == "hello from async"


def test_call_llm_sync_safe_outside_loop():
    """C9: _call_llm_sync still works when called from a non-async context."""
    from src.core.memory.distiller import _call_llm_sync

    async def _fake(*_args, **_kwargs):
        return {"choices": [{"message": {"content": "sync context ok"}}]}

    with patch("src.core.inference.llm_manager.call_model", side_effect=_fake):
        result = _call_llm_sync([{"role": "user", "content": "test"}])

    assert result == "sync context ok"


def test_call_llm_sync_uses_thread_executor_not_asyncio_run_in_running_loop():
    """C9/HR-1: Verify the source submits to an executor when a running loop is
    detected (not a raw asyncio.run() in the hot path) and uses the singleton."""
    import inspect
    from src.core.memory import distiller as dist_mod

    src = inspect.getsource(dist_mod._call_llm_sync)
    # HR-1 fix: uses _get_distiller_executor() singleton instead of per-call constructor
    assert "_get_distiller_executor" in src, (
        "C9/HR-1: must use _get_distiller_executor() singleton when loop is running"
    )
    # The running-loop branch must still exist
    assert "Running loop detected" in src or "running loop" in src.lower()


def test_distill_context_excludes_leading_system_prompt_and_anchors_user(tmp_path):
    """Leading role=='system' prompts must not be sent as messages[0] anchor to distiller."""
    captured = {}

    def _fake_sync(msgs, **_kwargs):
        captured["prompt"] = msgs[0]["content"]
        return json.dumps(
            {
                "current_task": "Fix sorter.py",
                "completed_steps": [],
                "next_step": "Done",
                "current_state": "finished",
                "files_modified": [],
                "errors_resolved": [],
            }
        )

    messages = [
        {"role": "system", "content": "SECRET_SYSTEM_IDENTITY_HEADER"},
        {"role": "user", "content": "ACTUAL_USER_TASK_ANCHOR"},
    ] + [{"role": "assistant", "content": f"step {i}"} for i in range(60)]

    with patch("src.core.memory.distiller._call_llm_sync", side_effect=_fake_sync):
        distill_context(messages, working_dir=tmp_path)

    assert "ACTUAL_USER_TASK_ANCHOR" in captured["prompt"]
    assert "SECRET_SYSTEM_IDENTITY_HEADER" not in captured["prompt"]


def test_distiller_injects_small_model(monkeypatch):
    from typing import Any

    monkeypatch.setattr("src.core.config_loader.get_small_model", lambda: "tiny-model")
    recorded: dict[str, Any] = {"kwargs": None}

    def fake_call_model(*args, **kwargs):
        recorded["kwargs"] = dict(kwargs)
        body = json.dumps({"current_task": "t", "current_state": "s", "next_step": "n"})
        return {"choices": [{"message": {"content": body}}]}

    monkeypatch.setattr("src.core.inference.llm_manager.call_model", fake_call_model)
    res = distill_context([{"role": "user", "content": "Do something"}], working_dir=None)
    assert isinstance(res, dict)
    assert recorded["kwargs"] is not None
    assert recorded["kwargs"].get("model") == "tiny-model"


def test_distiller_writes_file_summaries(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    (src / "big.py").write_text("\n".join([f"line {i}" for i in range(400)]), encoding="utf-8")
    ac = tmp_path / ".codingAgent"
    ac.mkdir()
    (ac / "repo_index.json").write_text(
        json.dumps({"files": [{"path": "src/big.py"}], "symbols": []}),
        encoding="utf-8",
    )

    def _dummy_sync(msgs, format_json=False, **kw):
        return json.dumps({"current_task": "X", "completed_steps": [], "next_step": "Y"})

    monkeypatch.setattr("src.core.memory.distiller._call_llm_sync", _dummy_sync)
    _ = distill_context([{"role": "user", "content": "summarize"}], working_dir=tmp_path)
    s_path = ac / "file_summaries.json"
    assert s_path.exists()
    js = json.loads(s_path.read_text(encoding="utf-8"))
    assert "src/big.py" in js
    assert "[...skipped...]" in js["src/big.py"]


def test_distiller_executor_timeout_does_not_kill_thread() -> None:
    import concurrent.futures
    import threading
    import time
    from src.core.memory.distiller import _get_distiller_executor

    ex = _get_distiller_executor()
    completed = threading.Event()

    def _worker() -> str:
        time.sleep(0.05)
        completed.set()
        return "done"

    fut = ex.submit(_worker)
    try:
        fut.result(timeout=0.001)
        assert False, "Expected TimeoutError from fut.result(timeout=...)"
    except concurrent.futures.TimeoutError:
        pass

    assert completed.wait(timeout=1.0), "Worker thread did not finish after timeout"
    assert ex is _get_distiller_executor()



# ---------------------------------------------------------------------------
# DP-10g pinning tests (Nov-28 audit §9 residual: secret redaction on
# compact_messages_to_prose return paths)
# ---------------------------------------------------------------------------

def test_compact_messages_to_prose_redacts_llm_return(monkeypatch):
    """Secrets echoed by the LLM summary must be redacted before injection."""
    import src.core.memory.distiller as distiller
    from src.core.memory.distiller import compact_messages_to_prose

    secret = "sk-" + "Zx1cV3bN5mL7kJ9pR2sT"  # synthetic, 24 chars
    monkeypatch.setattr(
        distiller, "_call_llm_sync", lambda msgs, **kw: f"Goal: fix auth. Discovery: key {secret} seen."
    )
    msgs = [{"role": "user", "content": "summarize"}]
    out = compact_messages_to_prose(msgs)
    assert secret not in out
    assert "[REDACTED]" in out


def test_compact_messages_to_prose_redacts_fallback_return(monkeypatch):
    """The offline fallback transcript must also be scrubbed."""
    import src.core.memory.distiller as distiller
    from src.core.memory.distiller import compact_messages_to_prose

    secret = "sk-" + "Qw2eRt4yUi6iOp8aSd0f"
    monkeypatch.setattr(distiller, "_call_llm_sync", lambda msgs, **kw: (_ for _ in ()).throw(RuntimeError("no provider")))
    msgs = [{"role": "user", "content": f"my token is {secret} remember it"}]
    out = compact_messages_to_prose(msgs)
    assert secret not in out
    assert "[REDACTED]" in out

"""Regression coverage for the audit's transaction and diff-review findings."""

import pytest

from src.cli.headless_stream import classify_headless_status, exit_code_for_status
from src.core.orchestration.event_bus import EventBus
from src.core.orchestration.graph.builder import get_compiled_graph_for_orchestrator
from src.core.orchestration.orchestrator import Orchestrator
from tests.integration.mocks.deterministic_adapter import DeterministicAdapter


@pytest.mark.parametrize("fail_rollback", [False, True])
@pytest.mark.asyncio
async def test_verifier_exception_settles_without_reentering_runner(tmp_path, monkeypatch, fail_rollback):
    path = tmp_path / "example.py"
    path.write_text("VALUE = 1\n", encoding="utf-8")
    adapter = DeterministicAdapter(scenarios={
        "edit": [
            "```yaml\nname: read_file\narguments:\n  path: example.py\n```",
            "```yaml\nname: edit_file_atomic\narguments:\n  path: example.py\n"
            "  old_string: VALUE = 1\n  new_string: VALUE = 2\n```",
            "Updated the value.",
        ],
    })
    adapter.set_scenario("edit")
    model_calls = []
    verify_calls = []

    async def scripted(messages, model=None, provider=None, **kwargs):
        model_calls.append(True)
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    async def interrupted_verifier(state, config):
        verify_calls.append(path.read_text(encoding="utf-8"))
        raise RuntimeError("synthetic verifier failure")

    def deny_rollback(snapshot_id, **_kw):
        # FA26-21: the chokepoint passes a ``reason`` keyword; accept it.
        return {"ok": False, "failed_files": ["example.py"]}

    monkeypatch.setattr("src.core.orchestration.graph.nodes.frontier_loop_node.call_model", scripted)
    monkeypatch.setattr("src.core.inference.llm_manager.call_model", scripted)
    orch = Orchestrator(adapter=adapter, working_dir=str(tmp_path), allow_external_working_dir=True)
    orch.session_id = "audit-settlement"
    runner = get_compiled_graph_for_orchestrator(orch)
    monkeypatch.setitem(runner._node_fns, "verify", interrupted_verifier)
    if fail_rollback:
        monkeypatch.setattr(orch.rollback_manager, "rollback", deny_rollback)
    try:
        # A caller with a running event loop drives the public worker path.
        result = orch.run_agent_once(None, [
            {"role": "user", "content": "Change VALUE to 2 in example.py"},
        ], {})
        assert verify_calls == ["VALUE = 2\n"]
        assert len(model_calls) == 3
        assert result["status"] == "failed"
        assert exit_code_for_status(classify_headless_status(result)) == 1
        report = result["quality_report"]
        if fail_rollback:
            assert report["settlement"] == "rollback_failed"
            assert report["residual_files"]["paths"] == ["example.py"]
            assert orch._step_snapshot_id == report["snapshot_id"]
            assert result["receipt"]["outcome"] == "recovery-required"
            assert orch.session_store.get_errors("audit-settlement")
            assert path.read_text(encoding="utf-8") == "VALUE = 2\n"
        else:
            assert report["settlement"] == "rolled_back"
            assert result["receipt"]["outcome"] == "blocked"
            assert orch._step_snapshot_id is None
            assert path.read_text(encoding="utf-8") == "VALUE = 1\n"
    finally:
        orch.close()


@pytest.mark.parametrize("operation", ["rename_file", "delete_file", "apply_patch"])
def test_dispatch_rejects_stale_preview(tmp_path, monkeypatch, operation):
    from src.core.orchestration.approval_gate import resolve_tool_gate

    source = tmp_path / "source.txt"
    source.write_text("before\n", encoding="utf-8")
    destination = tmp_path / "destination.txt"
    bus = EventBus()
    orch = Orchestrator(working_dir=str(tmp_path), event_bus=bus)
    orch.session_id = "audit-preview"
    if operation == "rename_file":
        from src.tools._file_io import rename_file
        from src.tools._tool import PermissionKind

        # The helper is not advertised by the bundled toolsets.
        orch.tool_registry.register(
            "rename_file", rename_file, side_effects=["write"],
            permission_kind=PermissionKind.WRITE_FILE, schema_visibility="alias_only",
        )
    monkeypatch.setattr("src.tools.tools_config.requires_preview_confirmation", lambda: True)
    monkeypatch.setattr("src.core.orchestration.event_bus.get_event_bus", lambda: bus)

    def approve_after_change(payload):
        if operation == "rename_file":
            destination.write_text("keep this\n", encoding="utf-8")
        else:
            source.write_text("changed outside review\n", encoding="utf-8")
        bus.publish("preview.confirmed", {"path": payload["path"], "preview_id": payload["preview_id"]})

    bus.subscribe("file.diff.preview", approve_after_change)
    bus.subscribe("tool.permission_required", lambda p: resolve_tool_gate(
        p["tool_id"], True, session_id=orch.session_id, action_digest=p["action_digest"],
    ))
    try:
        orch.begin_step_transaction()
        assert orch.execute_tool({"name": "read_file", "arguments": {"path": source.name}})["ok"]
        args = {"path": source.name}
        if operation == "rename_file":
            args["new_path"] = destination.name
        elif operation == "apply_patch":
            args["patch"] = "--- a/source.txt\n+++ b/source.txt\n@@ -1 +1 @@\n-before\n+after\n"
        result = orch.execute_tool({"name": operation, "arguments": args})
        assert result["ok"] is False, result
        assert "changed while awaiting" in result["error"]
        if operation == "rename_file":
            assert source.read_text(encoding="utf-8") == "before\n"
            assert destination.read_text(encoding="utf-8") == "keep this\n"
        else:
            assert source.read_text(encoding="utf-8") == "changed outside review\n"
    finally:
        orch.close()


@pytest.mark.parametrize("unexpected_file", [False, True])
def test_create_directory_journals_parents_and_rolls_back_without_removing_untracked_content(
    tmp_path, unexpected_file,
):
    from src.core.orchestration.rollback_manager import RollbackManager

    orch = Orchestrator(working_dir=str(tmp_path))
    try:
        sid = orch.begin_step_transaction()
        result = orch.execute_tool({"name": "create_directory", "arguments": {"path": "one/two/three"}})
        assert result["ok"] is True, result
        directory = tmp_path / "one/two/three"
        assert directory.is_dir()
        incidental = directory / "not-from-the-tool.txt"
        if unexpected_file:
            incidental.write_text("keep", encoding="utf-8")
        # A fresh manager must reconstruct directory-only cleanup from disk.
        restored = RollbackManager(str(tmp_path)).rollback(sid)
        if unexpected_file:
            assert not restored["ok"], restored
            assert incidental.read_text(encoding="utf-8") == "keep"
        else:
            assert restored["ok"], restored
            assert not (tmp_path / "one").exists()
    finally:
        orch.close()


def test_preimage_fault_denies_write_and_preserves_existing_journal(tmp_path, monkeypatch):
    orch = Orchestrator(working_dir=str(tmp_path))
    try:
        sid = orch.begin_step_transaction()

        def write(path, text):
            return orch.execute_tool({
                "name": "write_file", "arguments": {"path": path, "content": text},
            })

        assert write("one.txt", "first\n")["ok"]
        journal = orch.rollback_manager.snapshot_dir / f"{sid}.json"
        first_journal = journal.read_bytes()
        with monkeypatch.context() as fault:
            fault.setattr(orch.rollback_manager, "_persist_snapshot_disk", lambda *_: False)
            denied = write("two.txt", "second\n")
            assert denied["ok"] is False
            assert "preimages" in denied["error"]
            assert not (tmp_path / "two.txt").exists()
            assert journal.read_bytes() == first_journal
            assert [item.path for item in orch.rollback_manager.snapshots[sid]] == ["one.txt"]
        assert orch.execute_tool({"name": "read_file", "arguments": {"path": "one.txt"}})["ok"]
        assert write("one.txt", "changed\n")["ok"]
        assert journal.read_bytes() == first_journal
        assert orch.rollback_step_transaction()["ok"]
        assert not (tmp_path / "one.txt").exists()
    finally:
        orch.close()


@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("decision", ["approve", "reject", "missing", "stale"])
def test_scoped_preview_uses_dispatch_and_writes_only_reviewed_content(tmp_path, monkeypatch, edit, decision):
    from src.tools._diff_gate import resolve_preview_gate

    path = tmp_path / "example.py"
    before = "print('old')\n" if edit else None
    if before:
        path.write_text(before, encoding="utf-8")
    callback_bus = EventBus()
    orch = Orchestrator(working_dir=str(tmp_path), event_bus=callback_bus)
    captured = []
    monkeypatch.setattr("src.tools.tools_config.requires_preview_confirmation", lambda: True)
    # Use the same bus that a TUI responder would subscribe to.
    monkeypatch.setattr("src.core.orchestration.event_bus.get_event_bus", lambda: callback_bus)
    stale_path = str(path.resolve())
    if decision == "stale":
        resolve_preview_gate(stale_path, approved=True)

    def answer(payload):
        captured.append(payload)
        if decision == "stale":
            # A prior approval for the same path must not override this rejection.
            resolve_preview_gate(stale_path, approved=True)
        callback_bus.publish(
            "preview.confirmed" if decision == "approve" else "preview.rejected",
            {"path": payload["path"], "preview_id": payload["preview_id"]},
        )

    if decision != "missing":
        callback_bus.subscribe("file.diff.preview", answer)
    try:
        updated = "print('new')\n"
        if edit:
            assert orch.execute_tool({"name": "read_file", "arguments": {"path": path.name}})["ok"]
            result = orch.execute_tool({
                "name": "edit_file_atomic", "arguments": {
                    "path": path.name, "old_string": "print('old')", "new_string": "print('new')",
                },
            })
        else:
            result = orch.execute_tool({
                "name": "write_file", "arguments": {"path": path.name, "content": updated},
            })
        if decision == "approve":
            assert result["ok"] is True, result
            assert path.read_bytes().replace(b"\r\n", b"\n") == updated.encode()
        else:
            assert result["ok"] is False, result
            assert (path.read_text(encoding="utf-8") if path.exists() else None) == before
        if decision != "missing":
            assert captured[0]["preview_id"] != stale_path
            assert "+print('new')" in captured[0]["diff"]
    finally:
        orch.close()

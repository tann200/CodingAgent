"""Exercise repository and LSP updates through the paths used by the tool loop."""

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from src.core.orchestration.graph.nodes import repo_context


def test_retrieval_uses_latest_index_for_map_and_related_tests(tmp_path):
    state = {"working_dir": str(tmp_path), "task": "inspect `billing`"}
    billing = tmp_path / "billing.py"
    billing.write_text("def previous(): pass\n")
    (tmp_path / "test_billing.py").write_text("import billing\n")
    secret = tmp_path / "client_secret.py"
    secret.write_text("def hidden_constant(): pass\n")
    os.link(secret, tmp_path / "alias.py")
    try:
        (tmp_path / "linked.py").symlink_to(secret)
    except OSError:
        pass  # Windows without Developer Mode cannot create symlinks
    repo_context.build_repo_context_block(state, state["task"])

    def retrieve():
        return asyncio.run(repo_context._retrieve_context(state, SimpleNamespace(tool_registry={})))

    snippets = retrieve()
    assert next(s["snippet"] for s in snippets if s["file_path"] == "repo_map").startswith("- billing.py")
    assert any(s["file_path"] == "test_billing.py" for s in snippets)
    assert all("hidden_constant" not in str(s) for s in snippets)

    billing.write_text("def replacement(): pass\n")
    repo_context.refresh_index_after_write("edit_file_atomic", {"path": "billing.py"}, str(tmp_path))
    updated = next(s["snippet"] for s in retrieve() if s["file_path"] == "repo_map")
    assert "replacement" in updated and "previous" not in updated
    billing.unlink()
    repo_context.refresh_index_after_write("delete_file", {"path": "billing.py"}, str(tmp_path))
    assert "replacement" not in next(s["snippet"] for s in retrieve() if s["file_path"] == "repo_map")
    assert not (tmp_path / ".codingAgent" / "symbol_graph.json").exists()


def test_repo_context_rename_follows_both_ends(tmp_path):
    """A rename_file refresh must prune the old path and anchor the new one."""
    state = {"working_dir": str(tmp_path), "task": "inspect `previous`"}
    (tmp_path / "billing.py").write_text("def previous(): pass\n")
    repo_context.build_repo_context_block(state, state["task"])

    (tmp_path / "billing.py").rename(tmp_path / "invoicing.py")
    repo_context.refresh_index_after_write(
        "rename_file", {"path": "billing.py", "new_path": "invoicing.py"}, str(tmp_path)
    )

    snippets = asyncio.run(repo_context._retrieve_context(state, SimpleNamespace(tool_registry={})))
    repo_map = next(s["snippet"] for s in snippets if s["file_path"] == "repo_map")
    assert "invoicing.py" in repo_map
    assert "billing.py" not in repo_map


def test_rename_destination_aliases_reach_index_refresh(tmp_path):
    """Every documented rename_file src/dst alias must refresh both ends."""
    from src.tools._path_utils import changed_paths

    for args in (
        {"src_path": "billing.py", "dst_path": "invoicing.py"},
        {"src": "billing.py", "dst": "invoicing.py"},
        {"old_path": "billing.py", "new_name": "invoicing.py"},
        {"path": "billing.py", "new_path": "invoicing.py"},
    ):
        assert sorted(changed_paths("rename_file", args)) == ["billing.py", "invoicing.py"], args

    state = {"working_dir": str(tmp_path), "task": "inspect `previous`"}
    (tmp_path / "billing.py").write_text("def previous(): pass\n")
    repo_context.build_repo_context_block(state, state["task"])

    (tmp_path / "billing.py").rename(tmp_path / "invoicing.py")
    repo_context.refresh_index_after_write(
        "rename_file", {"src_path": "billing.py", "dst_path": "invoicing.py"}, str(tmp_path)
    )

    snippets = asyncio.run(repo_context._retrieve_context(state, SimpleNamespace(tool_registry={})))
    repo_map = next(s["snippet"] for s in snippets if s["file_path"] == "repo_map")
    assert "invoicing.py" in repo_map
    assert "billing.py" not in repo_map


def test_directory_delete_prunes_nested_index_entries(tmp_path):
    """delete_file can remove a whole package dir; no indexed path may survive."""
    import shutil

    state = {"working_dir": str(tmp_path), "task": "inspect `core_fn`"}
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "core.py").write_text("def core_fn():\n    return 1\n", encoding="utf-8")
    (pkg / "helper.py").write_text("CORE = 1\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("import pkg.core\n", encoding="utf-8")
    repo_context.build_repo_context_block(state, state["task"])

    shutil.rmtree(pkg)
    repo_context.refresh_index_after_write("delete_file", {"path": "pkg"}, str(tmp_path))

    nested = os.path.join("pkg", "core.py")
    snippets = asyncio.run(repo_context._retrieve_context(state, SimpleNamespace(tool_registry={})))
    repo_map = next(s["snippet"] for s in snippets if s["file_path"] == "repo_map")
    assert nested not in repo_map
    assert nested.replace(os.sep, "/") not in repo_map
    assert "main.py" in repo_map

    index = json.loads((tmp_path / ".codingAgent" / "repo_index.json").read_text(encoding="utf-8"))
    assert all(not str(entry.get("path", "")).startswith("pkg" + os.sep) for entry in index["files"])
    assert all(
        not str(symbol.get("file_path", "")).startswith("pkg" + os.sep)
        for symbol in index["symbols"]
    )


def test_retrieval_tools_do_not_satisfy_read_before_write(tmp_path):
    """find_symbol/find_references must never authorize a write on their own."""
    from src.tools import guardrails
    from src.tools.repo_read_tools import find_references, find_symbol

    state = {"working_dir": str(tmp_path), "task": "inspect `previous`"}
    (tmp_path / "billing.py").write_text("def previous(): pass\n")
    repo_context.build_repo_context_block(state, state["task"])

    guardrails.reset_guardrail_state()
    find_symbol(name="previous", workdir=str(tmp_path))
    find_references(name="previous", workdir=str(tmp_path))

    violation = guardrails.check_read_before_write("billing.py", str(tmp_path))
    assert violation.get("requires_read_first") is True

    guardrails.mark_file_read(str((tmp_path / "billing.py").resolve()))
    assert guardrails.check_read_before_write("billing.py", str(tmp_path)) == {}


# A minimal framed stdio peer. Hover reports the document state the *server*
# observed, independently of the client's cache or its caller's event loop.
_PEER = """\
import json, os, sys, time
docs = {}
def send(msg):
    body = json.dumps(msg).encode()
    sys.stdout.buffer.write(b'Content-Length: %d\\r\\n\\r\\n' % len(body) + body)
    sys.stdout.buffer.flush()

while True:
    header = sys.stdin.buffer.readline()
    if not header:
        break
    size = int(header.split(b':')[1])
    sys.stdin.buffer.readline()
    msg = json.loads(sys.stdin.buffer.read(size))
    method, params = msg['method'], msg['params']
    doc = params.get('textDocument', {})
    uri = doc.get('uri')
    result = {}
    if method.endswith('/didOpen'):
        docs[uri] = [doc['version'], doc['text']]
        send({'jsonrpc':'2.0','method':'textDocument/publishDiagnostics',
              'params':{'uri':uri,'diagnostics':[{'message':'example diagnostic'}]}})
    elif method.endswith('/didChange'):
        docs[uri] = [doc['version'], params['contentChanges'][0]['text']]
    elif method.endswith('/didClose'):
        del docs[uri]
    elif method.endswith('/hover'):
        result = {'contents': json.dumps(docs)}
    elif method == 'test/disconnect':
        os.close(1)
        time.sleep(0.05)
        break
    elif method == 'exit':
        break
    if 'id' in msg:
        send({'jsonrpc':'2.0','id':msg['id'],'result':result})
"""


def test_stdio_peer_survives_tool_loops_receives_edits_deletes_and_reopens(tmp_path, monkeypatch):
    from src.core.indexing import lsp_manager, lsp_client
    from src.core.indexing.lsp_context import get_lsp_diagnostics_block
    from src.core.indexing.lsp_runtime import run_rpc
    from src.core.orchestration.orchestrator import Orchestrator

    mgr = lsp_manager.get_lsp_manager(tmp_path)
    peer = tmp_path / "peer.txt"
    peer.write_text(_PEER)
    monkeypatch.setattr(mgr, "_config", {"python": {"cmd": [sys.executable, str(peer)]}})
    monkeypatch.setattr(lsp_client, "_RESTART_BACKOFF_BASE", 0.01)
    monkeypatch.setenv("CODINGAGENT_LSP_CONTEXT", "1")
    monkeypatch.setenv("CODINGAGENT_LSP_ALLOW_UNTRUSTED", "1")
    anchor, target = tmp_path / "anchor.py", tmp_path / "target.py"
    anchor.write_text("# anchor")
    target.write_text("one")
    orch = Orchestrator(working_dir=str(tmp_path), allow_external_working_dir=True, defer_provider_probe=True)

    def documents(path: Path):
        result = orch.execute_tool({
            "name": "lsp", "arguments": {"action": "hover", "path": path.name, "line": 0, "col": 0},
        })
        assert result["ok"], result
        return json.loads(result["result"]["output"].split("\n", 1)[1])

    async def crash_and_wait_for_restart():
        client = await mgr.get_client("python")
        proc = client._proc
        assert await client._request("test/disconnect", {}) is None
        while not (client.available and client._proc is not proc):
            await asyncio.sleep(0.01)

    try:
        assert documents(target)[target.as_uri()] == [1, "one"]
        assert "example diagnostic" in get_lsp_diagnostics_block(tmp_path, [target.name])
        target.write_text("two")
        repo_context.refresh_index_after_write("write_file", {"path": target.name}, str(tmp_path))
        assert documents(anchor)[target.as_uri()] == [2, "two"]
        target.unlink()
        repo_context.refresh_index_after_write("delete_file", {"path": target.name}, str(tmp_path))
        assert target.as_uri() not in documents(anchor)
        assert not get_lsp_diagnostics_block(tmp_path, [target.name])
        asyncio.run(asyncio.wait_for(run_rpc(crash_and_wait_for_restart()), 5))
        assert documents(anchor)[anchor.as_uri()] == [1, "# anchor"]
    finally:
        asyncio.run(run_rpc(mgr.shutdown_all()))
        orch.close()


def test_lsp_client_cross_loop_lock_restart_and_did_change(tmp_path):
    from unittest.mock import AsyncMock, MagicMock
    from src.core.indexing.lsp_client import LSPClient
    from src.core.indexing.lsp_manager import _get_manager_lock, LSPManager

    f = tmp_path / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")

    client = LSPClient(["python"], tmp_path)
    sent: list[dict] = []

    async def _fake_send(msg):
        async with client._get_lock():
            sent.append(msg)

    client._send = _fake_send  # type: ignore[method-assign]
    client._started = True
    client._proc = SimpleNamespace(returncode=None, stdin=MagicMock())

    asyncio.run(client.notify_file_changed(f.as_uri(), "x = 1\n"))
    asyncio.run(client.notify_file_changed(f.as_uri(), "x = 2\n"))

    assert [m["method"] for m in sent] == ["textDocument/didOpen", "textDocument/didChange"]
    assert sent[1]["params"]["textDocument"]["version"] == 2
    assert sent[1]["params"]["contentChanges"] == [{"text": "x = 2\n"}]

    mgr = LSPManager(tmp_path)

    async def _use_locks():
        async with _get_manager_lock():
            async with mgr._get_lock():
                return True

    assert asyncio.run(_use_locks()) is True
    assert asyncio.run(_use_locks()) is True

    client._restart_count = 0
    client._shutting_down = False
    client.start = AsyncMock()  # type: ignore[method-assign]
    asyncio.run(client._restart())
    assert client._open_documents == set()


def test_symbol_graph_batch_rebuild_walk_and_pagerank(monkeypatch, tmp_path):
    from src.core.indexing.symbol_graph import SymbolGraph
    from src.core.indexing import repo_indexer

    (tmp_path / "core.py").write_text("def core_fn():\n    return 1\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("import core\n\ndef fa():\n    return core.core_fn()\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("import core\n\ndef fb():\n    return core.core_fn()\n", encoding="utf-8")
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    (venv_dir / "ignored.py").write_text("def ignored():\n    pass\n", encoding="utf-8")

    sg = SymbolGraph(workdir=str(tmp_path))
    save_calls = 0
    orig_save = sg._save_graph

    def _counting_save():
        nonlocal save_calls
        save_calls += 1
        return orig_save()

    monkeypatch.setattr(sg, "_save_graph", _counting_save)
    sg.rebuild_index()

    assert save_calls == 1
    assert "core.py" in sg.nodes and "a.py" in sg.nodes and "b.py" in sg.nodes
    assert not any("ignored.py" in k for k in sg.nodes)
    assert all(not k.startswith("/") for k in sg.file_hashes)

    ranked = sg.rank_important_files(top_n=3)
    assert ranked[0][0] == "core.py"
    ctx_map = sg.get_call_graph_context(top_n=3)
    assert "core.py" in ctx_map and "core_fn" in ctx_map
    assert hasattr(repo_indexer, "_INDEX_WRITE_LOCK")

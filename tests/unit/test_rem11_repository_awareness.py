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
    (tmp_path / "linked.py").symlink_to(secret)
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

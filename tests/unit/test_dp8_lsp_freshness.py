"""DP-8: LSP result freshness and repo-context invalidation on external change.

External edits (user, git, test runs) never pass through ``notify_file_changed``,
so the client must detect and re-sync stale server documents itself on every pull
query, and the repo-context revision gate must notice external add/edit/delete
at the next loop entry.
"""

import asyncio
import json
import os
from types import SimpleNamespace

from src.core.orchestration.graph.nodes import repo_context


def _fake_client(tmp_path):
    """An LSPClient wired to capture outgoing notifications (existing harness)."""
    from unittest.mock import MagicMock
    from src.core.indexing.lsp_client import LSPClient

    client = LSPClient(["python"], tmp_path)
    sent: list = []

    async def _fake_send(msg):
        sent.append(msg)

    client._send = _fake_send  # type: ignore[method-assign]
    client._started = True
    client._proc = SimpleNamespace(returncode=None, stdin=MagicMock())
    return client, sent


def test_external_edit_resyncs_open_document_on_pull(tmp_path):
    f = tmp_path / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")
    client, sent = _fake_client(tmp_path)

    async def _fake_request(method, params, timeout=30):
        return {"items": []}

    client._request = _fake_request  # type: ignore[method-assign]
    uri = f.as_uri()

    asyncio.run(client.get_diagnostics(uri))
    opens = [m for m in sent if m["method"] == "textDocument/didOpen"]
    assert len(opens) == 1
    assert opens[0]["params"]["textDocument"]["text"] == "x = 1\n"
    assert client._document_mtimes.get(uri) == f.stat().st_mtime_ns

    # External edit: no notify_file_changed — the pull guard must catch it.
    f.write_text("x = 22222\n", encoding="utf-8")
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    asyncio.run(client.get_diagnostics(uri))
    changes = [m for m in sent if m["method"] == "textDocument/didChange"]
    assert len(changes) == 1
    assert changes[0]["params"]["contentChanges"] == [{"text": "x = 22222\n"}]
    assert changes[0]["params"]["textDocument"]["version"] == 2
    assert client._document_mtimes.get(uri) == f.stat().st_mtime_ns

    # Unchanged file on disk: no further didChange.
    asyncio.run(client.get_diagnostics(uri))
    assert len([m for m in sent if m["method"] == "textDocument/didChange"]) == 1


def test_external_delete_closes_document_and_purges_caches(tmp_path):
    from src.core.indexing.lsp_client import Diagnostic

    f = tmp_path / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")
    client, sent = _fake_client(tmp_path)

    async def _fake_request(method, params, timeout=30):
        return {"items": []}

    client._request = _fake_request  # type: ignore[method-assign]
    uri = f.as_uri()

    # Seed the state a prior pull/push cycle would have left behind.
    client._open_documents.add(uri)
    client._document_versions[uri] = 3
    client._document_mtimes[uri] = f.stat().st_mtime_ns
    client._diagnostics_cache[uri] = [
        Diagnostic(severity=1, line=0, col=0, message="stale")
    ]

    f.unlink()
    diags = asyncio.run(client.get_diagnostics(uri))

    closes = [m for m in sent if m["method"] == "textDocument/didClose"]
    assert len(closes) == 1
    assert closes[0]["params"]["textDocument"]["uri"] == uri
    assert diags == []
    assert uri not in client._open_documents
    assert uri not in client._document_versions
    assert uri not in client._document_mtimes
    assert uri not in client._diagnostics_cache
    assert client.get_cached_diagnostics(uri) == []


def test_notify_file_changed_deleted_file_closes_document(tmp_path):
    f = tmp_path / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")
    client, sent = _fake_client(tmp_path)
    uri = f.as_uri()

    asyncio.run(client.notify_file_changed(uri))
    assert [m["method"] for m in sent] == ["textDocument/didOpen"]

    # External deletion: the client API must not leave the server holding a
    # document that no longer exists on disk.
    f.unlink()
    asyncio.run(client.notify_file_changed(uri))
    assert [m["method"] for m in sent] == [
        "textDocument/didOpen",
        "textDocument/didClose",
    ]
    assert uri not in client._open_documents


def test_restart_clears_document_sync_state(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    import src.core.indexing.lsp_client as lsp_client_mod

    monkeypatch.setattr(lsp_client_mod, "_RESTART_BACKOFF_BASE", 0.01)
    f = tmp_path / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")
    client, _sent = _fake_client(tmp_path)
    uri = f.as_uri()
    client._document_mtimes[uri] = 12345
    client._document_versions[uri] = 2
    client._open_documents.add(uri)

    client._restart_count = 0
    client._shutting_down = False
    client.start = AsyncMock()  # type: ignore[method-assign]
    asyncio.run(client._restart())
    assert client._document_mtimes == {}
    assert client._document_versions == {}
    assert client._open_documents == set()


def test_workspace_revision_detects_external_changes(tmp_path):
    compute = repo_context._compute_workspace_revision
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    rev = compute(str(tmp_path))
    assert rev == compute(str(tmp_path))

    (tmp_path / "a.py").write_text("x = 1111111\n", encoding="utf-8")
    assert compute(str(tmp_path)) != rev

    (tmp_path / "b.py").unlink()
    assert compute(str(tmp_path)) != rev


def test_external_rename_and_delete_reach_repo_context(tmp_path):
    state = {"working_dir": str(tmp_path), "task": "inspect `previous`"}
    (tmp_path / "billing.py").write_text("def previous(): pass\n", encoding="utf-8")
    (tmp_path / "gone.py").write_text("def vanished(): pass\n", encoding="utf-8")
    repo_context.build_repo_context_block(state, state["task"])

    # Purely external rename + delete: no tool-driven refresh involved.
    (tmp_path / "billing.py").rename(tmp_path / "invoicing.py")
    (tmp_path / "gone.py").unlink()

    # The revision gate must re-index before the next retrieval.
    repo_context.build_repo_context_block(state, state["task"])
    snippets = asyncio.run(
        repo_context._retrieve_context(state, SimpleNamespace(tool_registry={}))
    )
    repo_map = next(s["snippet"] for s in snippets if s["file_path"] == "repo_map")
    assert "invoicing.py" in repo_map
    assert "billing.py" not in repo_map
    assert "gone.py" not in repo_map


def test_cross_directory_rename_prunes_old_entry(tmp_path):
    from src.tools._path_utils import changed_paths

    (tmp_path / "src").mkdir()
    (tmp_path / "dst").mkdir()
    (tmp_path / "src" / "a.py").write_text(
        "def old_name(): pass\n", encoding="utf-8"
    )
    state = {"working_dir": str(tmp_path), "task": "inspect `old_name`"}
    repo_context.build_repo_context_block(state, state["task"])

    args = {"path": "src/a.py", "new_path": "dst/b.py"}
    assert sorted(changed_paths("rename_file", args)) == ["dst/b.py", "src/a.py"]

    (tmp_path / "src" / "a.py").rename(tmp_path / "dst" / "b.py")
    repo_context.refresh_index_after_write("rename_file", args, str(tmp_path))

    index = json.loads(
        (tmp_path / ".codingAgent" / "repo_index.json").read_text(encoding="utf-8")
    )
    entry_paths = [str(e.get("path", "")).replace("\\", "/") for e in index["files"]]
    assert any(p.endswith("b.py") for p in entry_paths)
    assert not any(p.endswith("a.py") for p in entry_paths)

"""test_lsp_tools.py — Unit tests for S2-A (LSP client) and S2-B (LSP tools).

All tests use ``_DummyLSPClient`` — no live language server required.
"""


# ruff: noqa: E501
from __future__ import annotations

import asyncio
import contextlib
import pytest
from unittest.mock import patch


# ── S2-A: LSP data classes ────────────────────────────────────────────────────

class TestLSPDataClasses:
    def test_diagnostic_severity_label(self):
        from src.core.indexing.lsp_client import Diagnostic

        assert Diagnostic(1, 0, 0, "err").severity_label == "error"
        assert Diagnostic(2, 0, 0, "warn").severity_label == "warning"
        assert Diagnostic(3, 0, 0, "info").severity_label == "info"
        assert Diagnostic(4, 0, 0, "hint").severity_label == "hint"
        assert Diagnostic(99, 0, 0, "?").severity_label == "unknown"

    def test_document_symbol_kind_label(self):
        from src.core.indexing.lsp_client import DocumentSymbol

        sym = DocumentSymbol(name="MyClass", kind=5, start_line=0, end_line=10)
        assert sym.kind_label == "Class"

        fn = DocumentSymbol(name="my_func", kind=12, start_line=1, end_line=5)
        assert fn.kind_label == "Function"

    def test_workspace_edit_defaults(self):
        from src.core.indexing.lsp_client import WorkspaceEdit

        edit = WorkspaceEdit()
        assert edit.changes == {}

    def test_location_fields(self):
        from src.core.indexing.lsp_client import Location

        loc = Location(uri="file:///x.py", start_line=3, start_col=0, end_line=3, end_col=10)
        assert loc.uri == "file:///x.py"
        assert loc.start_line == 3


# ── S2-A: _DummyLSPClient ─────────────────────────────────────────────────────

class TestDummyLSPClient:
    @pytest.mark.asyncio
    async def test_start_is_noop(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        client = _DummyLSPClient()
        await client.start()  # should not raise

    @pytest.mark.asyncio
    async def test_get_diagnostics_returns_empty(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        client = _DummyLSPClient()
        result = await client.get_diagnostics("file:///foo.py")
        assert result == []

    @pytest.mark.asyncio
    async def test_get_hover_returns_empty_string(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        client = _DummyLSPClient()
        result = await client.get_hover("file:///foo.py", 0, 0)
        assert result == ""

    @pytest.mark.asyncio
    async def test_get_references_returns_empty(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        client = _DummyLSPClient()
        result = await client.get_references("file:///foo.py", 0, 0)
        assert result == []

    @pytest.mark.asyncio
    async def test_get_definition_returns_empty(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        client = _DummyLSPClient()
        result = await client.get_definition("file:///foo.py", 0, 0)
        assert result == []

    @pytest.mark.asyncio
    async def test_get_symbols_returns_empty(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        client = _DummyLSPClient()
        result = await client.get_symbols("file:///foo.py")
        assert result == []

    @pytest.mark.asyncio
    async def test_rename_returns_empty_edit(self):
        from src.core.indexing.lsp_client import _DummyLSPClient, WorkspaceEdit

        client = _DummyLSPClient()
        result = await client.rename("file:///foo.py", 0, 0, "new_name")
        assert isinstance(result, WorkspaceEdit)
        assert result.changes == {}

    def test_available_is_false(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        assert _DummyLSPClient().available is False

    @pytest.mark.asyncio
    async def test_shutdown_is_noop(self):
        from src.core.indexing.lsp_client import _DummyLSPClient

        client = _DummyLSPClient()
        await client.shutdown()  # should not raise


# ── S2-A: LSPClient parsers ───────────────────────────────────────────────────

class TestLSPClientParsers:
    def test_parse_diagnostic(self):
        from src.core.indexing.lsp_client import LSPClient

        raw = {
            "severity": 1,
            "range": {"start": {"line": 2, "character": 4}},
            "message": "Undefined name 'foo'",
            "source": "pyright",
            "code": "reportUndefinedVariable",
        }
        d = LSPClient._parse_diagnostic(raw)
        assert d.severity == 1
        assert d.line == 2
        assert d.col == 4
        assert "foo" in d.message
        assert d.source == "pyright"

    def test_parse_location(self):
        from src.core.indexing.lsp_client import LSPClient

        raw = {
            "uri": "file:///src/main.py",
            "range": {
                "start": {"line": 10, "character": 4},
                "end": {"line": 10, "character": 12},
            },
        }
        loc = LSPClient._parse_location(raw)
        assert loc.uri == "file:///src/main.py"
        assert loc.start_line == 10
        assert loc.end_col == 12

    def test_parse_symbol(self):
        from src.core.indexing.lsp_client import LSPClient

        raw = {
            "name": "MyClass",
            "kind": 5,
            "location": {
                "range": {
                    "start": {"line": 0, "character": 0},
                    "end": {"line": 20, "character": 0},
                }
            },
            "detail": "class MyClass",
        }
        sym = LSPClient._parse_symbol(raw)
        assert sym.name == "MyClass"
        assert sym.kind == 5
        assert sym.start_line == 0
        assert sym.end_line == 20


# ── S2-A: LSPManager ─────────────────────────────────────────────────────────

class TestLSPManager:
    @pytest.mark.asyncio
    async def test_get_client_returns_dummy_for_unknown_lang(self, tmp_path):
        from src.core.indexing.lsp_manager import LSPManager
        from src.core.indexing.lsp_client import _DummyLSPClient

        mgr = LSPManager(workspace=tmp_path)
        client = await mgr.get_client("brainfuck")
        assert isinstance(client, _DummyLSPClient)

    @pytest.mark.asyncio
    async def test_get_client_for_file_python(self, tmp_path):
        from src.core.indexing.lsp_manager import LSPManager

        mgr = LSPManager(workspace=tmp_path)
        # pylsp is likely not installed in test env — should return DummyLSPClient
        client = await mgr.get_client_for_file("main.py")
        assert client is not None

    @pytest.mark.asyncio
    async def test_get_client_for_file_unknown_ext(self, tmp_path):
        from src.core.indexing.lsp_manager import LSPManager
        from src.core.indexing.lsp_client import _DummyLSPClient

        mgr = LSPManager(workspace=tmp_path)
        client = await mgr.get_client_for_file("file.xyz")
        assert isinstance(client, _DummyLSPClient)

    def test_language_for_file(self):
        from src.core.indexing.lsp_manager import LSPManager

        assert LSPManager.language_for_file("foo.py") == "python"
        assert LSPManager.language_for_file("bar.ts") == "typescript"
        assert LSPManager.language_for_file("baz.go") == "go"
        assert LSPManager.language_for_file("unknown.xyz") == ""

    @pytest.mark.asyncio
    async def test_caching_returns_same_client(self, tmp_path):
        from src.core.indexing.lsp_manager import LSPManager

        mgr = LSPManager(workspace=tmp_path)
        c1 = await mgr.get_client("python")
        c2 = await mgr.get_client("python")
        assert c1 is c2  # cached

    @pytest.mark.asyncio
    async def test_shutdown_all(self, tmp_path):
        from src.core.indexing.lsp_manager import LSPManager

        mgr = LSPManager(workspace=tmp_path)
        await mgr.get_client("python")
        await mgr.shutdown_all()
        assert len(mgr._clients) == 0

    @pytest.mark.asyncio
    async def test_limit_concurrency_caps_concurrent_ops(self, tmp_path):
        """RA-3: the manager semaphore must actually gate LSP operations."""
        from src.core.indexing.lsp_manager import LSPManager

        mgr = LSPManager(workspace=tmp_path, max_concurrent=2)
        active = 0
        peak = 0

        async def _op():
            nonlocal active, peak
            async with mgr.limit_concurrency():
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0.02)
                active -= 1

        await asyncio.gather(*[_op() for _ in range(6)])
        assert peak == 2

    @pytest.mark.asyncio
    async def test_limit_concurrency_reuses_single_semaphore(self, tmp_path):
        from src.core.indexing.lsp_manager import LSPManager

        mgr = LSPManager(workspace=tmp_path, max_concurrent=3)
        for _ in range(3):
            async with mgr.limit_concurrency():
                pass
        assert mgr._semaphore is not None
        assert mgr._semaphore._value == 3


# ── S2-B: LSP tools with DummyLSPClient ──────────────────────────────────────

class TestLSPToolsWithDummy:
    """All tools should degrade gracefully via DummyLSPClient."""

    @pytest.mark.asyncio
    async def test_lsp_diagnostics_unavailable(self, tmp_path):
        from src.tools.lsp_tools import lsp_diagnostics

        result = await lsp_diagnostics("main.py", working_dir=str(tmp_path))
        assert result["ok"] is True
        assert "unavailable" in result["output"].lower() or "clean" in result["output"].lower()

    @pytest.mark.asyncio
    async def test_lsp_diagnostics_routed_through_limiter(self, tmp_path):
        """RA-3: LSP tool requests must be gated by limit_concurrency()."""

        class _DummyAvailable:
            available = True

            async def get_diagnostics(self, uri):
                return []

        entered = []

        class _Mgr:
            @contextlib.asynccontextmanager
            async def limit_concurrency(self):
                entered.append(1)
                yield

            async def get_client_for_file(self, path):
                return _DummyAvailable()

        from src.tools.lsp_tools import lsp_diagnostics

        with patch("src.tools.lsp_tools._get_manager", return_value=_Mgr()):
            result = await lsp_diagnostics("main.py", working_dir=str(tmp_path))

        assert result["ok"] is True
        assert entered == [1]

    @pytest.mark.asyncio
    async def test_lsp_references_unavailable(self, tmp_path):
        from src.tools.lsp_tools import lsp_references

        result = await lsp_references("main.py", 0, 0, working_dir=str(tmp_path))
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_lsp_definition_unavailable(self, tmp_path):
        from src.tools.lsp_tools import lsp_definition

        result = await lsp_definition("main.py", 0, 0, working_dir=str(tmp_path))
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_lsp_symbols_unavailable(self, tmp_path):
        from src.tools.lsp_tools import lsp_symbols

        result = await lsp_symbols("main.py", working_dir=str(tmp_path))
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_lsp_hover_unavailable(self, tmp_path):
        from src.tools.lsp_tools import lsp_hover

        result = await lsp_hover("main.py", 0, 0, working_dir=str(tmp_path))
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_lsp_rename_unavailable(self, tmp_path):
        from src.tools.lsp_tools import lsp_rename

        result = await lsp_rename("main.py", 0, 0, "new_name", working_dir=str(tmp_path))
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_tools_never_raise_on_bad_path(self, tmp_path):
        """All tools must return a dict even for non-existent paths."""
        from src.tools.lsp_tools import (
            lsp_diagnostics, lsp_references, lsp_definition,
            lsp_symbols, lsp_hover, lsp_rename,
        )

        bad_path = "/nonexistent/path/file.py"
        results = await asyncio.gather(
            lsp_diagnostics(bad_path, working_dir=str(tmp_path)),
            lsp_references(bad_path, 0, 0, working_dir=str(tmp_path)),
            lsp_definition(bad_path, 0, 0, working_dir=str(tmp_path)),
            lsp_symbols(bad_path, working_dir=str(tmp_path)),
            lsp_hover(bad_path, 0, 0, working_dir=str(tmp_path)),
            lsp_rename(bad_path, 0, 0, "x", working_dir=str(tmp_path)),
        )
        for r in results:
            assert isinstance(r, dict)
            assert "ok" in r


# ── FU23-H1: lsp_rename write guardrails ─────────────────────────────────────

def _text_edit(line: int, start_col: int, end_col: int, new_text: str) -> dict:
    return {
        "range": {
            "start": {"line": line, "character": start_col},
            "end": {"line": line, "character": end_col},
        },
        "newText": new_text,
    }


def _fake_orchestrator(*, capture_result: str = "snap-new", capture_raises: Exception | None = None):
    from types import SimpleNamespace

    calls: list[dict] = []

    class _RB:
        def capture_preimages(self, paths, snapshot_id=None, expected_revision=None, step_id=None):
            calls.append(
                {
                    "paths": list(paths),
                    "snapshot_id": snapshot_id,
                    "expected_revision": expected_revision,
                    "step_id": step_id,
                }
            )
            if capture_raises is not None:
                raise capture_raises
            return capture_result

    orch = SimpleNamespace(
        explore_mode=False,
        plan_mode=None,
        rollback_manager=_RB(),
        _step_snapshot_id=None,
        _current_snapshot_id="snap-prev",
        _validation_debt_tracker=SimpleNamespace(revision=3),
        _affected_files=None,
        change_log=None,
    )
    return orch, calls


class TestLSPRenameWriteGuardrails:
    """FU23-H1: lsp_rename is a first-class write tool with fail-closed guards."""

    @pytest.mark.asyncio
    async def test_rename_applies_and_journals_sid_fallback(self, tmp_path, monkeypatch):
        """With an active orchestrator, preimages are journaled and the returned
        snapshot id is written back to ``_current_snapshot_id``."""
        from src.tools import lsp_tools
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR, mark_file_read
        from src.core.indexing.lsp_client import WorkspaceEdit

        target = tmp_path / "a.py"
        target.write_text("def foo():\n    return 1\n", encoding="utf-8")
        mark_file_read(str(target))
        orch, calls = _fake_orchestrator()

        async def _fake_query(*_a, **_kw):
            edit = WorkspaceEdit()
            edit.changes[str(target)] = [_text_edit(0, 4, 7, "bar")]
            return edit

        monkeypatch.setattr(lsp_tools, "_query", _fake_query)
        tok = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
        try:
            result = await lsp_tools.lsp_rename(
                "a.py", 0, 4, "bar", working_dir=str(tmp_path)
            )
        finally:
            _ACTIVE_ORCHESTRATOR_VAR.reset(tok)

        assert result["ok"] is True
        assert "bar" in target.read_text(encoding="utf-8")
        assert len(calls) == 1
        # _step_snapshot_id missing -> falls back to the pipeline journal id.
        assert calls[0]["snapshot_id"] == "snap-prev"
        assert calls[0]["step_id"] == "snap-prev"
        assert calls[0]["expected_revision"] == 4
        assert orch._current_snapshot_id == "snap-new"

    @pytest.mark.asyncio
    async def test_rename_blocked_without_rollback_manager(self, tmp_path, monkeypatch):
        """Fail closed: an active orchestrator without a rollback manager must
        block the write (no unrevertible mutation)."""
        from src.tools import lsp_tools
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR
        from src.core.indexing.lsp_client import WorkspaceEdit
        from types import SimpleNamespace

        target = tmp_path / "a.py"
        target.write_text("def foo():\n    return 1\n", encoding="utf-8")

        async def _fake_query(*_a, **_kw):
            edit = WorkspaceEdit()
            edit.changes[str(target)] = [_text_edit(0, 4, 7, "bar")]
            return edit

        monkeypatch.setattr(lsp_tools, "_query", _fake_query)
        orch = SimpleNamespace(
            explore_mode=False, plan_mode=None, rollback_manager=None,
            _step_snapshot_id=None, _current_snapshot_id=None,
            _validation_debt_tracker=None, _affected_files=None, change_log=None,
        )
        tok = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
        try:
            result = await lsp_tools.lsp_rename(
                "a.py", 0, 4, "bar", working_dir=str(tmp_path)
            )
        finally:
            _ACTIVE_ORCHESTRATOR_VAR.reset(tok)

        assert result["ok"] is False
        assert result.get("error_code") == "rollback_preimage_unavailable"
        assert target.read_text(encoding="utf-8") == "def foo():\n    return 1\n"

    @pytest.mark.asyncio
    async def test_rename_blocked_when_preimage_capture_raises(self, tmp_path, monkeypatch):
        """A raising capture_preimages must not degrade into a written file."""
        from src.tools import lsp_tools
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR
        from src.core.indexing.lsp_client import WorkspaceEdit

        target = tmp_path / "a.py"
        target.write_text("def foo():\n    return 1\n", encoding="utf-8")

        async def _fake_query(*_a, **_kw):
            edit = WorkspaceEdit()
            edit.changes[str(target)] = [_text_edit(0, 4, 7, "bar")]
            return edit

        monkeypatch.setattr(lsp_tools, "_query", _fake_query)
        orch, _calls = _fake_orchestrator(capture_raises=OSError("disk full"))
        tok = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
        try:
            result = await lsp_tools.lsp_rename(
                "a.py", 0, 4, "bar", working_dir=str(tmp_path)
            )
        finally:
            _ACTIVE_ORCHESTRATOR_VAR.reset(tok)

        assert result["ok"] is False
        assert result.get("error_code") == "rollback_preimage_unavailable"
        assert target.read_text(encoding="utf-8") == "def foo():\n    return 1\n"

    @pytest.mark.asyncio
    async def test_rename_per_file_failure_is_honest(self, tmp_path, monkeypatch):
        """One target failing to write must surface as ok=False with the
        failure collected — never a degraded success receipt."""
        from src.tools import lsp_tools
        from src.core.indexing.lsp_client import WorkspaceEdit
        import src.tools._edit_tools as edit_tools

        a_py = tmp_path / "a.py"
        b_py = tmp_path / "b.py"
        a_py.write_text("def foo():\n    pass\n", encoding="utf-8")
        b_py.write_text("from a import foo\n", encoding="utf-8")
        from src.tools.guardrails import mark_file_read

        mark_file_read(str(a_py))
        mark_file_read(str(b_py))

        async def _fake_query(*_a, **_kw):
            edit = WorkspaceEdit()
            edit.changes[str(a_py)] = [_text_edit(0, 4, 7, "bar")]
            edit.changes[str(b_py)] = [_text_edit(0, 5, 8, "bar")]
            return edit

        real_write = edit_tools._atomic_write

        def _flaky_write(path, content, *a, **kw):
            if str(path).endswith("b.py"):
                raise OSError("simulated disk error")
            return real_write(path, content, *a, **kw)

        monkeypatch.setattr(lsp_tools, "_query", _fake_query)
        monkeypatch.setattr(edit_tools, "_atomic_write", _flaky_write)

        result = await lsp_tools.lsp_rename(
            "a.py", 0, 4, "bar", working_dir=str(tmp_path)
        )

        assert result["ok"] is False
        assert "INCOMPLETE" in result["error"]
        assert len(result["edited_files"]) == 1
        assert len(result["failed_files"]) == 1
        # The successful target was still written; the failed one is untouched.
        assert "bar" in a_py.read_text(encoding="utf-8")
        assert b_py.read_text(encoding="utf-8") == "from a import foo\n"

    @pytest.mark.asyncio
    async def test_rename_blocked_when_mode_guard_cannot_be_evaluated(self, tmp_path, monkeypatch):
        """Fail closed: if the explore/plan guard itself cannot be evaluated,
        the mutation is blocked rather than allowed."""
        from src.tools import lsp_tools
        import src.tools.guardrails as guardrails

        target = tmp_path / "a.py"
        target.write_text("def foo():\n    return 1\n", encoding="utf-8")

        class _Boom:
            def get(self, _default=None):
                raise RuntimeError("contextvar unavailable")

        monkeypatch.setattr(guardrails, "_ACTIVE_ORCHESTRATOR_VAR", _Boom())

        result = await lsp_tools.lsp_rename(
            "a.py", 0, 4, "bar", working_dir=str(tmp_path)
        )

        assert result["ok"] is False
        assert "mode guard" in result["error"]
        assert target.read_text(encoding="utf-8") == "def foo():\n    return 1\n"

    @pytest.mark.asyncio
    async def test_rename_without_orchestrator_still_applies(self, tmp_path, monkeypatch):
        """Direct calls with no active orchestrator keep the pre-hardening
        behaviour: edits apply without a journal (test harness / CLI path)."""
        from src.tools import lsp_tools
        from src.tools.guardrails import mark_file_read
        from src.core.indexing.lsp_client import WorkspaceEdit

        target = tmp_path / "a.py"
        target.write_text("def foo():\n    return 1\n", encoding="utf-8")
        mark_file_read(str(target))

        async def _fake_query(*_a, **_kw):
            edit = WorkspaceEdit()
            edit.changes[str(target)] = [_text_edit(0, 4, 7, "bar")]
            return edit

        monkeypatch.setattr(lsp_tools, "_query", _fake_query)

        result = await lsp_tools.lsp_rename(
            "a.py", 0, 4, "bar", working_dir=str(tmp_path)
        )

        assert result["ok"] is True
        assert "bar" in target.read_text(encoding="utf-8")



# ── S2-C: Formatter ───────────────────────────────────────────────────────────

class TestFormatter:
    def test_run_formatter_returns_false_for_missing_binary(self, tmp_path):
        """When binary not installed, run_formatter returns False without raising."""
        from src.tools.verification_tools import run_formatter, _CMD_CACHE

        # Use a non-existent binary name via a temp YAML override
        with patch("src.tools.verification_tools._get_config") as mock_cfg:
            mock_cfg.return_value = {
                ".testfmt": {"cmd": ["__nonexistent_binary_xyz__", "{file}"]}
            }
            _CMD_CACHE.clear()
            test_file = tmp_path / "foo.testfmt"
            test_file.write_text("hello", encoding="utf-8")
            result = run_formatter(str(test_file))
            assert result is False

    def test_run_formatter_no_config_for_extension(self, tmp_path):
        """Unknown extension returns False without error."""
        from src.tools.verification_tools import run_formatter, _CMD_CACHE

        _CMD_CACHE.clear()
        f = tmp_path / "file.zzz"
        f.write_text("x", encoding="utf-8")
        result = run_formatter(str(f))
        assert result is False

    def test_run_formatter_caches_unavailable(self, tmp_path):
        """Second call for same unavailable binary uses cache (no subprocess)."""
        from src.tools.verification_tools import run_formatter, _CMD_CACHE

        _CMD_CACHE.clear()
        f = tmp_path / "a.zzz"
        f.write_text("x", encoding="utf-8")
        run_formatter(str(f))
        with patch("subprocess.run") as mock_run:
            run_formatter(str(f))
            mock_run.assert_not_called()  # cache hit — no subprocess

    def test_write_file_result_includes_formatted_key(self, tmp_path):
        """write_file returns 'formatted: True' when formatter ran successfully."""
        import sys

        sys.path.insert(0, str(tmp_path))
        with patch("src.tools._file_io._run_formatter", return_value=True) as mock_fmt:
            from src.tools.file_tools import write_file

            f = tmp_path / "test.py"
            result = write_file(str(f), "x = 1\n", workdir=tmp_path)
            # formatter was called
            mock_fmt.assert_called_once_with(str(f.resolve()))
            assert result.get("formatted") is True

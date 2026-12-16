"""lsp_tools.py — LSP-backed tools for the LLM agent (S2-B).

Six read-only / workspace-write tools that surface language-server
intelligence to the model:

- ``lsp_diagnostics`` — lint / type errors for a file
- ``lsp_references``  — all references to a symbol
- ``lsp_definition``  — go-to-definition
- ``lsp_symbols``     — list all symbols in a file
- ``lsp_hover``       — type info / docs at a position
- ``lsp_rename``      — rename symbol across workspace

All tools degrade gracefully: when no language server is installed the
function returns a human-readable ``"LSP unavailable"`` message rather
than raising.

Registration
------------
These tools are discovered from their ``@tool`` decorators by the shared
``ToolRegistry``; no manual schema list or registration helper is required.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from src.tools._tool import PermissionKind, ok as _raw_ok, tool


def ok(output: Any = "", **extra: Any) -> Dict[str, Any]:
    if isinstance(output, str) and output:
        from src.core.security.redaction import redact_secrets

        output = redact_secrets(output)
    return _raw_ok(output, **extra)

logger = logging.getLogger(__name__)

_UNAVAILABLE_MSG = (
    "LSP unavailable — install a language server for this file type "
    "(see src/config/lsp_servers.yaml for setup instructions)."
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _validate_lsp_path(
    path: str, working_dir: Optional[str] = None, *, for_write: bool = False
) -> tuple[Optional[Path], Optional[Dict[str, Any]]]:
    """Confine *path* to *working_dir* and reject secret/git-internal paths."""
    from src.tools._path_utils import safe_resolve
    from src.tools._workspace_guard import check_file_safety

    root = Path(working_dir).resolve() if working_dir else Path.cwd().resolve()
    try:
        resolved = safe_resolve(path, root)
    except (PermissionError, ValueError) as exc:
        return None, {"ok": False, "status": "error", "error": str(exc)}
    safety_err = check_file_safety(str(resolved), workdir=root, for_write=for_write)
    if safety_err is not None:
        return None, {"ok": False, **safety_err}
    return resolved, None


def _get_manager(working_dir: Optional[str] = None):
    """Return the LSPManager for the given working directory."""
    from src.core.indexing.lsp_manager import get_lsp_manager

    root = Path(working_dir) if working_dir else Path.cwd()
    return get_lsp_manager(workspace=root)


async def _query(working_dir: Optional[str], path: Path, method: str, *args: Any) -> Any:
    from src.core.indexing.lsp_runtime import run_rpc

    async def request():
        mgr = _get_manager(working_dir)
        client = await mgr.get_client_for_file(str(path))
        if not client.available:
            return None
        async with mgr.limit_concurrency():
            return await getattr(client, method)(path.as_uri(), *args)

    return await run_rpc(request())


# ---------------------------------------------------------------------------
# lsp_diagnostics
# ---------------------------------------------------------------------------


async def lsp_diagnostics(
    path: str,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Get lint / type errors for *path* from the language server.

    Parameters
    ----------
    path:
        Absolute or workspace-relative file path.
    working_dir:
        Workspace root (used to select the LSP server).

    Returns
    -------
    dict
        ``{"ok": True, "output": "<formatted diagnostics>"}`` or
        ``{"ok": True, "output": "No issues found."}`` when clean.
    """
    resolved, path_err = _validate_lsp_path(path, working_dir, for_write=False)
    if path_err is not None or resolved is None:
        return path_err or {"ok": False, "status": "error", "error": "Invalid path"}
    try:
        diags = await _query(working_dir, resolved, "get_diagnostics")
        if diags is None:
            return ok(_UNAVAILABLE_MSG)
        if not diags:
            return ok("No diagnostics — file looks clean.")
        lines = []
        for d in diags:
            lines.append(
                f"  [{d.severity_label.upper()}] line {d.line + 1}:{d.col + 1} "
                f"{d.message}" + (f" ({d.source})" if d.source else "")
            )
        return ok(f"Diagnostics for {path}:\n" + "\n".join(lines))
    except Exception as exc:
        logger.debug("lsp_diagnostics: error: %s", exc)
        return ok(_UNAVAILABLE_MSG)


# ---------------------------------------------------------------------------
# lsp_references
# ---------------------------------------------------------------------------


async def lsp_references(
    path: str,
    line: int,
    col: int,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Find all references to the symbol at *line*/*col* in *path*.

    Parameters
    ----------
    path:
        File containing the symbol.
    line:
        0-based line number.
    col:
        0-based column number.
    """
    resolved, path_err = _validate_lsp_path(path, working_dir, for_write=False)
    if path_err is not None or resolved is None:
        return path_err or {"ok": False, "status": "error", "error": "Invalid path"}
    try:
        refs = await _query(working_dir, resolved, "get_references", line, col)
        if refs is None:
            return ok(_UNAVAILABLE_MSG)
        if not refs:
            return ok("No references found.")
        lines = [f"  {r.uri}:{r.start_line + 1}:{r.start_col + 1}" for r in refs]
        return ok(f"References ({len(refs)}):\n" + "\n".join(lines))
    except Exception as exc:
        logger.debug("lsp_references: error: %s", exc)
        return ok(_UNAVAILABLE_MSG)


# ---------------------------------------------------------------------------
# lsp_definition
# ---------------------------------------------------------------------------


async def lsp_definition(
    path: str,
    line: int,
    col: int,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Go to the definition of the symbol at *line*/*col* in *path*.

    Parameters
    ----------
    path:
        File containing the symbol.
    line:
        0-based line number.
    col:
        0-based column number.
    """
    resolved, path_err = _validate_lsp_path(path, working_dir, for_write=False)
    if path_err is not None or resolved is None:
        return path_err or {"ok": False, "status": "error", "error": "Invalid path"}
    try:
        locs = await _query(working_dir, resolved, "get_definition", line, col)
        if locs is None:
            return ok(_UNAVAILABLE_MSG)
        if not locs:
            return ok("No definition found.")
        lines = [
            f"  {loc.uri}:{loc.start_line + 1}:{loc.start_col + 1}" for loc in locs
        ]
        return ok("Definition:\n" + "\n".join(lines))
    except Exception as exc:
        logger.debug("lsp_definition: error: %s", exc)
        return ok(_UNAVAILABLE_MSG)


# ---------------------------------------------------------------------------
# lsp_symbols
# ---------------------------------------------------------------------------


async def lsp_symbols(
    path: str,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """List all symbols (functions, classes, variables) in *path*.

    Parameters
    ----------
    path:
        File to inspect.
    """
    resolved, path_err = _validate_lsp_path(path, working_dir, for_write=False)
    if path_err is not None or resolved is None:
        return path_err or {"ok": False, "status": "error", "error": "Invalid path"}
    try:
        syms = await _query(working_dir, resolved, "get_symbols")
        if syms is None:
            return ok(_UNAVAILABLE_MSG)
        if not syms:
            return ok("No symbols found.")
        lines = [
            f"  {s.kind_label:12} {s.name}  (line {s.start_line + 1}–{s.end_line + 1})"
            + (f" — {s.detail}" if s.detail else "")
            for s in syms
        ]
        return ok(f"Symbols in {path} ({len(syms)}):\n" + "\n".join(lines))
    except Exception as exc:
        logger.debug("lsp_symbols: error: %s", exc)
        return ok(_UNAVAILABLE_MSG)


# ---------------------------------------------------------------------------
# lsp_hover
# ---------------------------------------------------------------------------


async def lsp_hover(
    path: str,
    line: int,
    col: int,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Get type information and documentation for the symbol at *line*/*col*.

    Parameters
    ----------
    path:
        File containing the symbol.
    line:
        0-based line number.
    col:
        0-based column number.
    """
    resolved, path_err = _validate_lsp_path(path, working_dir, for_write=False)
    if path_err is not None or resolved is None:
        return path_err or {"ok": False, "status": "error", "error": "Invalid path"}
    try:
        text = await _query(working_dir, resolved, "get_hover", line, col)
        if text is None:
            return ok(_UNAVAILABLE_MSG)
        if not text:
            return ok("No hover information available.")
        return ok(f"Hover at {path}:{line + 1}:{col + 1}:\n{text}")
    except Exception as exc:
        logger.debug("lsp_hover: error: %s", exc)
        return ok(_UNAVAILABLE_MSG)


# ---------------------------------------------------------------------------
# lsp_rename
# ---------------------------------------------------------------------------


async def lsp_rename(
    path: str,
    line: int,
    col: int,
    new_name: str,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Rename the symbol at *line*/*col* and all its references across the workspace.

    Parameters
    ----------
    path:
        File containing the symbol to rename.
    line:
        0-based line number.
    col:
        0-based column number.
    new_name:
        New name for the symbol.
    """
    resolved, path_err = _validate_lsp_path(path, working_dir, for_write=True)
    if path_err is not None or resolved is None:
        return path_err or {"ok": False, "status": "error", "error": "Invalid path"}
    try:
        edit = await _query(working_dir, resolved, "rename", line, col, new_name)
        if edit is None:
            return ok(_UNAVAILABLE_MSG)
        if not edit.changes:
            return ok("No rename edits produced — symbol may not support renaming.")

        # Apply the edits to disk
        total_edits = 0
        edited_files = []
        for file_uri, text_edits in edit.changes.items():
            try:
                # BUG-FIX: use proper URI decoding instead of naive replace
                from urllib.parse import unquote
                from urllib.request import url2pathname

                if file_uri.startswith("file://"):
                    file_path = Path(url2pathname(file_uri[7:]))
                else:
                    file_path = Path(unquote(file_uri))
                resolved_path = file_path.resolve()
                workdir_path = Path(working_dir).resolve() if working_dir else Path.cwd()
                if not resolved_path.is_relative_to(workdir_path):
                    logger.debug(
                        "lsp_rename: path %s is outside workdir %s, skipping",
                        resolved_path,
                        workdir_path,
                    )
                    continue
                if not file_path.exists():
                    continue

                from src.tools._file_io import _pre_write_check
                from src.tools._edit_tools import _atomic_write
                from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

                checked_path, pre_err = _pre_write_check(
                    str(resolved_path),
                    workdir_path,
                    operation="lsp_rename",
                )
                if pre_err is not None or checked_path is None:
                    logger.warning(
                        "lsp_rename: %s blocked by pre-write guard: %s",
                        resolved_path,
                        (pre_err or {}).get("error"),
                    )
                    continue

                active_orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
                if active_orch is not None:
                    aff = getattr(active_orch, "_affected_files", None) or []
                    if aff:
                        rel_p = str(resolved_path.relative_to(workdir_path)).replace("\\", "/")
                        norm_aff = {str((workdir_path / str(a)).resolve().relative_to(workdir_path)).replace("\\", "/") for a in aff}
                        if rel_p not in norm_aff:
                            logger.warning("lsp_rename: %s outside _affected_files scope, skipping", rel_p)
                            continue
                    rb = getattr(active_orch, "rollback_manager", None)
                    if rb is not None and hasattr(rb, "snapshot_files"):
                        try:
                            rb.snapshot_files([str(resolved_path)])
                        except Exception:
                            pass

                content = file_path.read_text(encoding="utf-8")
                lines = content.splitlines(keepends=True)
                # Apply edits in reverse order to preserve line numbers
                for te in sorted(
                    text_edits,
                    key=lambda e: (
                        e["range"]["start"]["line"],
                        e["range"]["start"]["character"],
                    ),
                    reverse=True,
                ):
                    r = te["range"]
                    sl, sc = r["start"]["line"], r["start"]["character"]
                    el, ec = r["end"]["line"], r["end"]["character"]
                    new_text = te.get("newText", "")
                    if sl == el and sl < len(lines):
                        line_str = lines[sl]
                        lines[sl] = line_str[:sc] + new_text + line_str[ec:]
                new_content = "".join(lines)
                _atomic_write(file_path, new_content)
                if active_orch is not None:
                    cl = getattr(active_orch, "change_log", None)
                    if cl is not None and hasattr(cl, "record"):
                        try:
                            cl.record(str(resolved_path), content, new_content, tool="lsp_rename")
                        except Exception:
                            pass
                total_edits += len(text_edits)
                edited_files.append(str(file_path))
            except Exception as file_exc:
                logger.debug(
                    "lsp_rename: failed to apply edit to %s: %s", file_uri, file_exc
                )

        return ok(
            f"Renamed to '{new_name}' in {len(edited_files)} file(s) ({total_edits} edit(s)):\n"
            + "\n".join(f"  {f}" for f in edited_files)
        )
    except Exception as exc:
        logger.debug("lsp_rename: error: %s", exc)
        return ok(_UNAVAILABLE_MSG)


@tool(
    name="lsp",
    description="Unified LSP query (`diagnostics`, `definition`, `references`, `symbols`, `hover`, or `rename`).",
    permission_kind=PermissionKind.LSP_READ,
    tags=["coding", "debug"],
)
async def lsp(
    action: Literal["diagnostics", "definition", "references", "symbols", "hover", "rename"],
    path: str,
    line: Optional[int] = None,
    col: Optional[int] = None,
    new_name: Optional[str] = None,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Run a language server query or workspace symbol rename on *path*.

    Args:
        action: Query type: ``diagnostics``, ``definition``, ``references``, ``symbols``, ``hover``, or ``rename``.
        path: Workspace-relative or absolute file path.
        line: 0-based line number (required for ``definition``, ``references``, ``hover``, ``rename``).
        col: 0-based column number (required for ``definition``, ``references``, ``hover``, ``rename``).
        new_name: New symbol identifier (required when ``action="rename"``).
    """
    act = (action or "").strip().lower()
    if act == "diagnostics":
        return await lsp_diagnostics(path=path, working_dir=working_dir)
    if act == "symbols":
        return await lsp_symbols(path=path, working_dir=working_dir)
    if act == "rename":
        if line is None or col is None or not (new_name or "").strip():
            return {
                "ok": False,
                "status": "error",
                "error": "lsp(action='rename') requires integer 'line', 'col', and non-empty 'new_name'.",
            }
        # Fail closed on read-only / explore / plan modes before performing mutating rename
        try:
            from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

            orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
            if orch is not None:
                if getattr(orch, "explore_mode", False):
                    return {
                        "ok": False,
                        "status": "error",
                        "error": "lsp(action='rename') is blocked in read-only explore mode.",
                    }
                pm = getattr(orch, "plan_mode", None)
                if pm is not None and getattr(pm, "enabled", False):
                    return {
                        "ok": False,
                        "status": "error",
                        "error": "lsp(action='rename') is blocked in plan mode.",
                    }
        except Exception:
            pass
        return await lsp_rename(
            path=path,
            line=line,
            col=col,
            new_name=str(new_name).strip(),
            working_dir=working_dir,
        )
    if act in ("definition", "references", "hover"):
        if line is None or col is None:
            return {
                "ok": False,
                "status": "error",
                "error": f"lsp(action='{act}') requires integer 'line' and 'col' (0-based).",
            }
        if act == "definition":
            return await lsp_definition(path=path, line=line, col=col, working_dir=working_dir)
        if act == "references":
            return await lsp_references(path=path, line=line, col=col, working_dir=working_dir)
        return await lsp_hover(path=path, line=line, col=col, working_dir=working_dir)
    return {
        "ok": False,
        "status": "error",
        "error": (
            f"Unknown lsp action {action!r}. "
            "Expected 'diagnostics', 'definition', 'references', 'symbols', 'hover', or 'rename'."
        ),
    }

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
These tools are registered in ``toolsets/coding.yaml`` and
``toolsets/debug.yaml``.  Add them to the orchestrator's
``example_registry()`` via::

    from src.tools.lsp_tools import register_lsp_tools
    register_lsp_tools(registry)
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from src.tools._tool import TOOL_ATTR, PermissionKind, ok, tool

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


def _path_to_uri(path: str) -> str:
    return Path(path).resolve().as_uri()


def _get_manager(working_dir: Optional[str] = None):
    """Return the LSPManager for the given working directory."""
    from src.core.indexing.lsp_manager import get_lsp_manager

    root = Path(working_dir) if working_dir else Path.cwd()
    return get_lsp_manager(workspace=root)




# ---------------------------------------------------------------------------
# lsp_diagnostics
# ---------------------------------------------------------------------------


@tool(
    name="lsp_diagnostics",
    description="Get lint and type errors for a file from the language server.",
    permission_kind=PermissionKind.LSP_READ,
    tags=["coding", "debug"],
)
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
        mgr = _get_manager(working_dir)
        client = await mgr.get_client_for_file(str(resolved))
        if not client.available:
            return ok(_UNAVAILABLE_MSG)
        uri = resolved.as_uri()
        async with mgr.limit_concurrency():
            diags = await client.get_diagnostics(uri)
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


@tool(
    name="lsp_references",
    description="Find all references to the symbol at line/col in path.",
    permission_kind=PermissionKind.LSP_READ,
    tags=["coding", "debug"],
)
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
        mgr = _get_manager(working_dir)
        client = await mgr.get_client_for_file(str(resolved))
        if not client.available:
            return ok(_UNAVAILABLE_MSG)
        uri = resolved.as_uri()
        async with mgr.limit_concurrency():
            refs = await client.get_references(uri, line, col)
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


@tool(
    name="lsp_definition",
    description="Go to the definition of the symbol at the given line/column.",
    permission_kind=PermissionKind.LSP_READ,
    tags=["coding", "debug"],
)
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
        mgr = _get_manager(working_dir)
        client = await mgr.get_client_for_file(str(resolved))
        if not client.available:
            return ok(_UNAVAILABLE_MSG)
        uri = resolved.as_uri()
        async with mgr.limit_concurrency():
            locs = await client.get_definition(uri, line, col)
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


@tool(
    name="lsp_symbols",
    description="List all symbols (functions, classes, variables) in a file.",
    permission_kind=PermissionKind.LSP_READ,
    tags=["coding", "debug"],
)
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
        mgr = _get_manager(working_dir)
        client = await mgr.get_client_for_file(str(resolved))
        if not client.available:
            return ok(_UNAVAILABLE_MSG)
        uri = resolved.as_uri()
        async with mgr.limit_concurrency():
            syms = await client.get_symbols(uri)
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


@tool(
    name="lsp_hover",
    description="Get type information and documentation for symbol at position.",
    permission_kind=PermissionKind.LSP_READ,
    tags=["coding", "debug"],
)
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
        mgr = _get_manager(working_dir)
        client = await mgr.get_client_for_file(str(resolved))
        if not client.available:
            return ok(_UNAVAILABLE_MSG)
        uri = resolved.as_uri()
        async with mgr.limit_concurrency():
            text = await client.get_hover(uri, line, col)
        if not text:
            return ok("No hover information available.")
        return ok(f"Hover at {path}:{line + 1}:{col + 1}:\n{text}")
    except Exception as exc:
        logger.debug("lsp_hover: error: %s", exc)
        return ok(_UNAVAILABLE_MSG)


# ---------------------------------------------------------------------------
# lsp_rename
# ---------------------------------------------------------------------------


@tool(
    name="lsp_rename",
    description="Rename a symbol and all its references across the workspace.",
    side_effects=["write"],
    permission_kind=PermissionKind.LSP_WRITE,
    tags=["coding"],
)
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
        mgr = _get_manager(working_dir)
        client = await mgr.get_client_for_file(str(resolved))
        if not client.available:
            return ok(_UNAVAILABLE_MSG)
        uri = resolved.as_uri()
        async with mgr.limit_concurrency():
            edit = await client.rename(uri, line, col, new_name)
        if not edit.changes:
            return ok("No rename edits produced — symbol may not support renaming.")

        # Apply the edits to disk
        total_edits = 0
        edited_files = []
        for file_uri, text_edits in edit.changes.items():
            try:
                # BUG-FIX: use proper URI decoding instead of naive replace
                from urllib.parse import unquote

                if file_uri.startswith("file://"):
                    file_path = Path(unquote(file_uri[7:]))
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
                _atomic_write(file_path, "".join(lines))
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
    description="Unified read-only LSP query (`diagnostics`, `definition`, `references`, `symbols`, or `hover`).",
    permission_kind=PermissionKind.LSP_READ,
    tags=["coding", "debug"],
)
async def lsp(
    action: Literal["diagnostics", "definition", "references", "symbols", "hover"],
    path: str,
    line: Optional[int] = None,
    col: Optional[int] = None,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Run a read-only language server query on *path*.

    Args:
        action: Query type: ``diagnostics``, ``definition``, ``references``, ``symbols``, or ``hover``.
        path: Workspace-relative or absolute file path.
        line: 0-based line number (required for ``definition``, ``references``, ``hover``).
        col: 0-based column number (required for ``definition``, ``references``, ``hover``).
    """
    act = (action or "").strip().lower()
    if act == "diagnostics":
        return await lsp_diagnostics(path=path, working_dir=working_dir)
    if act == "symbols":
        return await lsp_symbols(path=path, working_dir=working_dir)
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
            "Expected 'diagnostics', 'definition', 'references', 'symbols', or 'hover'."
        ),
    }


# ---------------------------------------------------------------------------
# Tool schema definitions (used by ToolRegistry.register)
# ---------------------------------------------------------------------------

LSP_TOOL_SCHEMAS = [
    {
        "name": "lsp",
        "description": "Unified read-only LSP query (`diagnostics`, `definition`, `references`, `symbols`, or `hover`).",
        "permission": "read_only",
        "permission_kind": "LSP",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["diagnostics", "definition", "references", "symbols", "hover"],
                    "description": "LSP query type.",
                },
                "path": {"type": "string", "description": "Path to the target file."},
                "line": {"type": "integer", "description": "0-based line number (for definition/references/hover)."},
                "col": {"type": "integer", "description": "0-based column number (for definition/references/hover)."},
            },
            "required": ["action", "path"],
        },
        "fn": lsp,
    },
    {
        "name": "lsp_diagnostics",
        "description": "Get lint/type errors for a file from the language server.",
        "permission": "read_only",
        "permission_kind": "LSP",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the file to check."},
            },
            "required": ["path"],
        },
        "fn": lsp_diagnostics,
    },
    {
        "name": "lsp_references",
        "description": "Find all references to the symbol at the given line/column.",
        "permission": "read_only",
        "permission_kind": "LSP",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File containing the symbol.",
                },
                "line": {"type": "integer", "description": "0-based line number."},
                "col": {"type": "integer", "description": "0-based column number."},
            },
            "required": ["path", "line", "col"],
        },
        "fn": lsp_references,
    },
    {
        "name": "lsp_definition",
        "description": "Go to the definition of the symbol at the given line/column.",
        "permission": "read_only",
        "permission_kind": "LSP",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File containing the symbol.",
                },
                "line": {"type": "integer", "description": "0-based line number."},
                "col": {"type": "integer", "description": "0-based column number."},
            },
            "required": ["path", "line", "col"],
        },
        "fn": lsp_definition,
    },
    {
        "name": "lsp_symbols",
        "description": "List all symbols (functions, classes, variables) in a file.",
        "permission": "read_only",
        "permission_kind": "LSP",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to inspect.",
                },
            },
            "required": ["path"],
        },
        "fn": lsp_symbols,
    },
    {
        "name": "lsp_hover",
        "description": "Get type information and documentation for symbol at position.",
        "permission": "read_only",
        "permission_kind": "LSP",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File containing the symbol.",
                },
                "line": {"type": "integer", "description": "0-based line number."},
                "col": {"type": "integer", "description": "0-based column number."},
            },
            "required": ["path", "line", "col"],
        },
        "fn": lsp_hover,
    },
    {
        "name": "lsp_rename",
        "description": "Rename a symbol and all its references across the workspace.",
        "permission": "workspace_write",
        "permission_kind": "LSPWrite",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File containing the symbol.",
                },
                "line": {"type": "integer", "description": "0-based line number."},
                "col": {"type": "integer", "description": "0-based column number."},
                "new_name": {
                    "type": "string",
                    "description": "New name for the symbol.",
                },
            },
            "required": ["path", "line", "col", "new_name"],
        },
        "fn": lsp_rename,
    },
]


def register_lsp_tools(registry: Any) -> None:
    """Register all LSP tools into *registry*.

    Supports both ``ToolRegistry`` instances and legacy registries.
    """
    for schema in LSP_TOOL_SCHEMAS:
        try:
            fn = schema["fn"]
            name = schema["name"]
            if hasattr(registry, "register_definition") and hasattr(fn, TOOL_ATTR):
                registry.register_definition(getattr(fn, TOOL_ATTR))
            elif hasattr(registry, "register"):
                registry.register(
                    name=name,
                    fn=fn,
                    side_effects=["write"] if schema.get("permission") == "workspace_write" else [],
                    description=schema.get("description", ""),
                    tags=["coding", "debug"],
                )
            elif hasattr(registry, "tools") and isinstance(registry.tools, dict):
                registry.tools[name] = {
                    "fn": fn,
                    "side_effects": ["write"] if schema.get("permission") == "workspace_write" else [],
                    "description": schema.get("description", ""),
                }
            logger.debug("lsp_tools: registered %s", name)
        except Exception as exc:
            logger.warning(
                "lsp_tools: failed to register %s: %s", schema.get("name"), exc
            )

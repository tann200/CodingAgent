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
The read-only sub-tools are internal functions reached through the unified
``lsp`` dispatcher (the only registered read-only LSP tool).  ``lsp_rename``
is a first-class mutating tool (FU23-H1): it carries its own ``@tool``
decorator so the write guard chain — permission mode, dry-run,
read-before-write, explore/plan mode, and rollback preimages — applies to
renames by tool name (SPEC.md:94).  Tools are discovered from their
``@tool`` decorators by the shared ``ToolRegistry``; no manual schema list
or registration helper is required.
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


def _resolved_workdir(working_dir: Optional[str] = None) -> Path:
    """Resolve *working_dir* (or the cwd) to an absolute Path.

    A sync helper: the async ``lsp_rename`` should not do pathlib work
    inside the coroutine (ASYNC240); behaviour is unchanged.
    """
    return Path(working_dir).resolve() if working_dir else Path.cwd()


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


def _readonly_mode_guard_error() -> Optional[Dict[str, Any]]:
    """FU23-H1: fail-closed explore/plan-mode guard for mutating LSP tools.

    Returns an error receipt when the mutation must be blocked, ``None`` when
    it may proceed.  Unlike the old dispatcher-side checks this fails closed:
    if the guard itself cannot be evaluated, the write is blocked.
    """
    try:
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

        orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
    except Exception as exc:
        return {
            "ok": False,
            "status": "error",
            "error": f"lsp_rename blocked: mode guard could not be evaluated ({exc}).",
        }
    if orch is None:
        return None
    if getattr(orch, "explore_mode", False):
        return {
            "ok": False,
            "status": "error",
            "error": "lsp_rename is blocked in read-only explore mode.",
        }
    pm = getattr(orch, "plan_mode", None)
    if pm is not None and getattr(pm, "enabled", False):
        return {
            "ok": False,
            "status": "error",
            "error": "lsp_rename is blocked in plan mode.",
        }
    return None


def _apply_rename_targets(edit: Any, new_name: str, workdir_path: Path) -> Dict[str, Any]:
    """Journal preimages for every rename target, then apply the edits.

    FU23-H1: the pipeline preflight can only snapshot the single ``path``
    argument, so the full workspace-wide edit set must be captured here before
    the first write lands (DP-7 preimage contract, SPEC.md:94).  Fail-closed:
    no preimages, no writes.  Raises unexpected errors so the caller can
    return an honest failure receipt instead of a degraded success.
    """
    from urllib.parse import unquote
    from urllib.request import url2pathname

    from src.core.security.redaction import redact_secrets
    from src.tools._edit_tools import _atomic_write
    from src.tools._file_io import _pre_write_check
    from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

    targets: list[tuple[str, Path, Path, Any]] = []  # (uri, file_path, resolved, edits)
    skipped: list[str] = []
    for file_uri, text_edits in edit.changes.items():
        # BUG-FIX: use proper URI decoding instead of naive replace
        if file_uri.startswith("file://"):
            file_path = Path(url2pathname(file_uri[7:]))
        else:
            file_path = Path(unquote(file_uri))
        resolved_path = file_path.resolve()
        if not resolved_path.is_relative_to(workdir_path):
            logger.debug(
                "lsp_rename: path %s is outside workdir %s, skipping",
                resolved_path,
                workdir_path,
            )
            skipped.append(str(resolved_path))
            continue
        if not file_path.exists():
            skipped.append(str(file_path))
            continue
        targets.append((file_uri, file_path, resolved_path, text_edits))

    active_orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)

    # FU23-H1: DP-7 preimage contract — fail closed.  No preimages, no writes
    # (mirrors the enforced pipeline contract in preflight.py).  When an
    # orchestrator is active, a missing rollback manager is a broken
    # environment, not a licence to write unrevertible.
    if active_orch is not None and targets:
        rb = getattr(active_orch, "rollback_manager", None)
        if rb is None or not hasattr(rb, "capture_preimages"):
            logger.warning("lsp_rename: rollback manager unavailable; write blocked")
            return {
                "ok": False,
                "status": "error",
                "error": (
                    "Could not capture rollback preimages: no rollback manager "
                    "available. Rename blocked."
                ),
                "error_code": "rollback_preimage_unavailable",
            }
        try:
            step_id = getattr(active_orch, "_step_snapshot_id", None)
            if not isinstance(step_id, str):
                # Fall back to the journal the pipeline preflight already
                # opened for the ``path`` argument so all targets merge.
                fallback = getattr(active_orch, "_current_snapshot_id", None)
                step_id = fallback if isinstance(fallback, str) else None
            tracker = getattr(active_orch, "_validation_debt_tracker", None)
            try:
                expected_revision = int(getattr(tracker, "revision", 0) or 0) + 1
            except Exception:
                expected_revision = None
            new_sid = rb.capture_preimages(
                [str(p) for _, p, _, _ in targets],
                snapshot_id=step_id,
                expected_revision=expected_revision,
                step_id=step_id,
            )
            if isinstance(new_sid, str):
                active_orch._current_snapshot_id = new_sid
        except Exception as exc:
            logger.warning("lsp_rename: preimage capture denied write: %s", exc)
            return {
                "ok": False,
                "status": "error",
                "error": "Could not capture rollback preimages. Rename blocked.",
                "error_code": "rollback_preimage_unavailable",
            }

    # Apply the edits to disk; per-file problems are collected, not swallowed.
    total_edits = 0
    edited_files: list[str] = []
    failed_files: list[str] = []
    for file_uri, file_path, resolved_path, text_edits in targets:
        try:
            checked_path, pre_err = _pre_write_check(
                str(resolved_path),
                workdir_path,
                operation="lsp_rename",
            )
            if pre_err is not None or checked_path is None:
                raise RuntimeError(
                    f"blocked by pre-write guard: {(pre_err or {}).get('error')}"
                )

            if active_orch is not None:
                aff = getattr(active_orch, "_affected_files", None) or []
                if aff:
                    rel_p = str(resolved_path.relative_to(workdir_path)).replace("\\", "/")
                    norm_aff = {str((workdir_path / str(a)).resolve().relative_to(workdir_path)).replace("\\", "/") for a in aff}
                    if rel_p not in norm_aff:
                        raise RuntimeError(f"{rel_p} outside _affected_files scope")

            content = file_path.read_bytes().decode("utf-8")  # with its own line endings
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
            logger.warning(
                "lsp_rename: failed to apply edit to %s: %s", file_uri, file_exc
            )
            failed_files.append(redact_secrets(f"{file_uri}: {file_exc}"))

    if failed_files:
        return {
            "ok": False,
            "status": "error",
            "error": (
                f"lsp_rename INCOMPLETE: {total_edits} edit(s) applied to "
                f"{len(edited_files)} file(s) but {len(failed_files)} target(s) "
                "failed — the workspace may be inconsistent. Preimages were "
                "captured; roll back or fix the failures before continuing."
            ),
            "edited_files": edited_files,
            "failed_files": failed_files,
            "skipped_files": skipped,
        }

    summary = (
        f"Renamed to '{new_name}' in {len(edited_files)} file(s) ({total_edits} edit(s)):\n"
        + "\n".join(f"  {f}" for f in edited_files)
    )
    if skipped:
        summary += (
            f"\nNote: {len(skipped)} proposed target(s) were not edited "
            "(outside workdir or missing):\n" + "\n".join(f"  {s}" for s in skipped)
        )
    return ok(summary)


@tool(
    side_effects=["write"],
    tags=["coding"],
    permission_kind=PermissionKind.LSP_WRITE,
    description=(
        "lsp_rename(path, line, col, new_name) -> rename the symbol at the "
        "0-based line/col of *path* and all references across the workspace. "
        "Mutating: read the file first; every edited file is snapshotted for "
        "rollback before any write; blocked in explore/plan/read-only modes."
    ),
)
async def lsp_rename(
    path: str,
    line: int,
    col: int,
    new_name: str,
    working_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Rename the symbol at *line*/*col* and all its references across the workspace.

    FU23-H1: registered as a first-class write tool (``side_effects=["write"]``,
    ``PermissionKind.LSP_WRITE``) so the full guard chain — permission mode,
    dry-run, read-before-write, explore/plan mode, and the DP-7 preimage
    contract (SPEC.md:94) — applies to renames by tool name.  Per-file
    failures are surfaced in the receipt instead of being swallowed.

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
    from src.core.security.redaction import redact_secrets

    mode_err = _readonly_mode_guard_error()
    if mode_err is not None:
        return mode_err
    if not (new_name or "").strip():
        return {
            "ok": False,
            "status": "error",
            "error": "lsp_rename requires a non-empty 'new_name'.",
        }
    if (
        isinstance(line, bool)
        or isinstance(col, bool)
        or not isinstance(line, int)
        or not isinstance(col, int)
    ):
        return {
            "ok": False,
            "status": "error",
            "error": "lsp_rename requires integer 'line' and 'col' (0-based).",
        }

    resolved, path_err = _validate_lsp_path(path, working_dir, for_write=True)
    if path_err is not None or resolved is None:
        return path_err or {"ok": False, "status": "error", "error": "Invalid path"}

    try:
        edit = await _query(working_dir, resolved, "rename", line, col, new_name)
    except Exception as exc:
        logger.warning("lsp_rename: rename query failed: %s", exc)
        return {
            "ok": False,
            "status": "error",
            "error": f"lsp_rename failed: {redact_secrets(str(exc))}",
        }
    if edit is None:
        # Clean degradation: no language server available — nothing was modified.
        return ok(_UNAVAILABLE_MSG)
    if not edit.changes:
        return ok("No rename edits produced — symbol may not support renaming.")

    workdir_path = _resolved_workdir(working_dir)

    try:
        return _apply_rename_targets(edit, new_name, workdir_path)
    except Exception as exc:
        # FU23-H1: honest failure receipt — never degrade an unexpected error
        # into a fake "LSP unavailable" success.
        logger.warning("lsp_rename: unexpected failure: %s", exc)
        return {
            "ok": False,
            "status": "error",
            "error": f"lsp_rename failed: {redact_secrets(str(exc))}",
        }


@tool(
    name="lsp",
    description="Unified read-only LSP query (`diagnostics`, `definition`, `references`, `symbols`, `hover`).",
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
    if act == "rename":
        # FU23-H1: mutating renames are no longer reachable through the read-only
        # dispatcher.  Fail closed with a redirect instead of silently allowing
        # the write under a read-only permission kind.
        return {
            "ok": False,
            "status": "error",
            "error": (
                "lsp(action='rename') is not supported by the read-only lsp tool. "
                "Use the dedicated lsp_rename tool instead."
            ),
        }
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

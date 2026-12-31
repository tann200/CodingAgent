"""Tool execution pipeline — read-before-write guard (split from preflight.py).

Stage-1 enforcement of "read before write" for mutating tools.  Content the
session itself wrote counts as known: a file created or edited earlier in the
same session does not need a fresh read before the next write, because the
agent produced the current bytes.  Faceoff evidence 2026-12-26 (click-3362
CA cell): the agent was blocked from re-writing its own freshly created
scratch file.  Files the session neither read nor wrote stay blocked —
the fail-closed contract is unchanged.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Collection, Dict, Optional, cast

from src.core.orchestration.graph.build_output import is_build_folder
from src.core.orchestration.pipeline.permissions import get_effective_workdir
from src.core.security.placeholders import placeholder_error

logger = logging.getLogger("src.core.orchestration.tool_execution_pipeline")

_PATH_ARG_KEYS = ("path", "file_path", "src_path", "src", "old_path", "dir_path", "directory")


def _extract_path_arg(args: dict) -> Optional[str]:
    """Extract the primary path argument from a tool's args dict."""
    for key in _PATH_ARG_KEYS:
        val = args.get(key)
        if val:
            return cast(str, val)
    return None


def _all_known(orch: Any, root: Path, folder: Path) -> bool:
    """The session read or wrote every file in *folder*, build output aside (FA26-79)."""
    from src.tools.guardrails import known_in_session, version_matches

    found = 0
    for place, folders, files in os.walk(folder.resolve()):
        here = Path(place)
        if any((here / name).is_symlink() for name in folders):
            return False
        folders[:] = [name for name in folders if not is_build_folder(root, here / name)]
        for name in files:
            path = str(here / name)
            found += 1
            if found > 200 or not known_in_session(orch, path) or not version_matches(orch, path):
                return False
    return found > 0


def _check_read_before_write(
    orch: Any,
    name: str,
    args: dict,
    workspace_guard_tools: Collection[str],
) -> Optional[Dict[str, Any]]:
    """Enforce read-before-write for write tools."""
    if name not in workspace_guard_tools:
        return None
    path_arg = _extract_path_arg(args)
    if not path_arg:
        return None

    try:
        eff_wd = get_effective_workdir(orch) or Path(".")
        target = Path(eff_wd) / path_arg
        resolved_path = str(target.resolve())
        refused = placeholder_error(args, target, getattr(getattr(orch, "msg_mgr", None), "messages", None))
        if refused is not None:
            return refused
        if name == "delete_file" and target.is_dir() and is_build_folder(Path(eff_wd).resolve(), target.resolve()):
            return None  # caches and build output: nothing in them has to be read first
        from src.tools.guardrails import _get_ctx_read_files, _global_lock, note_unseen_change, remember_file_version, version_matches

        with _global_lock:
            in_guardrails = resolved_path in _get_ctx_read_files()
        if in_guardrails:
            orch._session_read_files.add(resolved_path)

        # The session's own writes are known content (module docstring): the
        # agent produced the current bytes, so a fresh read cannot add
        # knowledge it does not already have.  Only the files a file tool
        # wrote count (D2): a command's touch of the file (a formatter, a
        # generator, git checkout) is in _session_modified_files, not here.
        authored = getattr(orch, "_session_authored_files", None)
        written_set = (
            authored
            if authored is not None
            else (getattr(orch, "_session_modified_files", None) or ())
        )
        session_written = resolved_path in written_set

        known = resolved_path in orch._session_read_files or session_written
        # An edit by exact text compares that text with the file as it is now, so it cannot
        # remove work the model has not seen, even in a changed file (FA26-74).
        by_text = name in ("edit_file", "edit_file_atomic") and bool(args.get("old_string"))
        current = known and version_matches(orch, resolved_path)
        if known and by_text and not current and target.exists():
            note_unseen_change(orch, resolved_path)  # a later whole-file write still needs a read
            return None
        if name == "delete_file" and not current and target.is_dir() and _all_known(orch, Path(eff_wd).resolve(), target):
            orch._session_read_files.add(resolved_path)  # the tool checks once more
            remember_file_version(orch, resolved_path)
            return None
        if target.exists() and not current:
            from src.core.orchestration.tool_output_reducer import is_surgical_preview_edit_allowed
            if not known and is_surgical_preview_edit_allowed(orch, name, args, resolved_path):
                return None
            return {
                "ok": False,
                "error": (
                    f"Security/Logic violation: You must read '{path_arg}' "
                    + ("again: it changed after you last read or wrote it. " if known else "before writing to it. ")
                    + "Use read_file first to inspect the current content."
                ),
            }
    except Exception as exc:
        logger.error("read-before-write security check failed for %r: %s", name, exc)
        return {"ok": False, "error": f"Security check (read-before-write) failed closed: {exc}"}
    return None

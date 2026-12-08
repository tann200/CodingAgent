from typing import Dict, Any, Optional
from pathlib import Path
import difflib

from src.tools import file_tools
from src.tools._path_utils import safe_resolve as _safe_resolve
from src.tools._tool import tool, PermissionKind


def generate_unified_diff(
    old_content: str,
    new_content: str,
    from_file: str = "a",
    to_file: str = "b",
) -> str:
    """Return a unified diff string comparing old_content to new_content.

    TASK-14: Standalone helper (not a registered tool) so that
    ``edit_file_atomic`` and ``edit_by_line_range`` can include a diff payload
    in their results without duplicating ``difflib`` boilerplate.

    Args:
        old_content: Original file content.
        new_content: Modified file content.
        from_file:   Label for the "a" side of the diff (typically the file path).
        to_file:     Label for the "b" side of the diff (typically the same path).

    Returns:
        A unified diff string, or an empty string if the contents are identical.
    """
    old_lines = old_content.splitlines(keepends=True)
    new_lines = new_content.splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=from_file,
            tofile=to_file,
            lineterm="\n",
        )
    )
    return "".join(diff_lines)


@tool(tags=["coding"], permission_kind=PermissionKind.READ_FILE)
def generate_patch(
    path: str, new_content: str, workdir: Optional[Path] = None
) -> Dict[str, Any]:
    """Generate a unified diff patch between existing file content and new_content.
    Returns {'status':'ok','patch': '...'} or error.
    """
    workdir = Path(workdir) if workdir else Path.cwd()
    try:
        try:
            p = _safe_resolve(path, workdir)
        except PermissionError as pe:
            return {"status": "error", "error": str(pe)}
        from src.core.security.redaction import is_secret_path, redact_secrets
        from src.tools._workspace_guard import check_file_safety
        if is_secret_path(p):
            return {
                "status": "error",
                "error": f"Access denied: '{p.name}' is a protected secret file.",
            }
        safety_err = check_file_safety(p, workdir=workdir, for_write=False)
        if safety_err is not None:
            return {"status": "error", "error": safety_err}
        if not p.exists():
            return {"status": "error", "error": "file not found"}
        from src.tools._file_io import _is_binary_file

        if _is_binary_file(p):
            return {"status": "error", "error": f"Cannot generate text diff for binary file: {path}"}
        old = p.read_text(encoding="utf-8").splitlines(keepends=True)
        new = new_content.splitlines(keepends=True)
        patch_lines = list(
            difflib.unified_diff(old, new, fromfile=str(p), tofile=str(p), lineterm="\n")
        )
        patch = redact_secrets("".join(patch_lines))
        return {"status": "ok", "patch": patch}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)
def apply_patch(
    path: str, patch: str, workdir: Optional[Path] = None
) -> Dict[str, Any]:
    """Apply a unified diff patch to a file by delegating to file_tools.edit_file logic.
    This function is a thin wrapper meant to be registered as a tool.
    """
    # BUG-VOL22-2: Guard missing workdir — fall back to cwd, matching _edit_tools.py pattern.
    if workdir is None:
        workdir = Path.cwd()
    try:
        return file_tools.edit_file(path=path, patch=patch, workdir=workdir)
    except Exception as e:
        return {"status": "error", "error": str(e)}


@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)
def edit_code_block(
    path: str, block_to_find: str, new_block: str, workdir: str
) -> Dict[str, Any]:
    """
    Edits a code block in a file by replacing an existing block with a new one.
    block_to_find must appear exactly once — ambiguous matches are rejected.
    """
    try:
        workdir_path = Path(workdir)
        from src.tools._file_io import _pre_write_check

        try:
            file_path, pre_err = _pre_write_check(
                path,
                workdir_path,
                operation="edit_code_block",
                check_binary=True,
                check_read=True,
            )
        except PermissionError as e:
            return {"status": "error", "error": str(e)}
        if pre_err is not None or file_path is None:
            return pre_err or {"status": "error", "error": "Pre-write check failed"}

        if not file_path.exists():
            return {"status": "not_found", "error": f"File not found: {path}"}

        try:
            old_content = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {"status": "error", "error": f"File '{file_path.name}' is not valid UTF-8. Cannot edit as text."}
        except Exception as exc:
            return {"status": "error", "error": f"Failed to read file: {exc}"}

        # C2: Uniqueness check — reject if 0 or >1 occurrences
        count = old_content.count(block_to_find)
        if count == 0:
            return {
                "status": "error",
                "error": f"block_to_find not found in file: {path}",
            }
        if count > 1:
            return {
                "status": "error",
                "error": f"block_to_find appears {count} times in {path}. "
                "Provide more context to make it unique.",
            }

        new_content = old_content.replace(block_to_find, new_block, 1)

        return file_tools.write_file(
            path=path, content=new_content, workdir=workdir_path
        )
    except Exception as e:
        return {"status": "error", "error": str(e)}

"""Dependency-free, flat Node and TypeScript projects without package.json."""
from __future__ import annotations

import tempfile
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable

from src.tools._verification_formatters import run_required_check


def standalone_checks(
    root: Path, paths: list[str], trusted: bool, cancelled: Callable[[], bool],
    debt: list[str], task: str,
) -> dict[str, Any] | None:
    if (root / "package.json").exists():
        return None
    ts = (root / "tsconfig.json").is_file()
    test = (root / "test.cjs").is_file()
    suffixes = {".js", ".cjs", ".mjs", ".ts", ".tsx"}
    if not (test or ts) or not any(
        Path(p).suffix in suffixes or Path(p).name == "tsconfig.json" for p in paths
    ):
        return None
    if not ts and any(Path(p).suffix in {".ts", ".tsx"} for p in paths):
        return {"ts_check": {"status": "error", "error": "missing_tsconfig"}}
    if not trusted:
        return {"standalone": {"status": "error", "error": "blocked_approval"}}
    root = root.resolve()
    for modified in paths:
        path = root / modified
        if path.suffix in suffixes and (path.parent.resolve() != root or not path.is_file()):
            return {"standalone": {"status": "error", "error": "unsupported_source"}}
    out: dict[str, Any] = {}
    # Never emit into the user's tree or consume a previous build. Limit
    # discovery to regular top-level sources; never follow repository links.
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        remaining = 16 * 1024 * 1024
        hashes: dict[str, bytes] = {}
        for path in root.iterdir():
            if path.suffix not in suffixes and path.name != "tsconfig.json":
                continue
            if len(hashes) >= 512 or path.is_symlink() or not path.is_file() or path.stat().st_size > remaining:
                return {"standalone": {"status": "error", "error": "unsupported_source"}}
            data = path.read_bytes()
            remaining -= len(data)
            hashes[path.name] = sha256(data).digest()
            (stage / path.name).write_bytes(data)
        if ts:
            out["ts_check"] = run_required_check(stage, ["tsc", "-p", "tsconfig.json"])
            if out["ts_check"]["status"] != "ok" or cancelled():
                return out
        if test:
            strict = "node --unhandled-rejections=strict test.cjs"
            command = strict if strict in debt or strict in task else "node test.cjs"
            out["js_tests"] = run_required_check(stage, command.split())
        for name, digest in hashes.items():
            for path in (root / name, stage / name):
                if (path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024
                        or sha256(path.read_bytes()).digest() != digest):
                    out["revision"] = {"status": "fail", "error": "workspace_changed"}
                    return out
        return out

"""Turn-1 deterministic workspace bootstrap summary (TASK-34).

Performs stat-only / lightweight root manifest reads (zero subprocesses!) to
produce a compact ``<workspace_bootstrap>`` block injected once into
turn-1 context so small models skip 2-4 blind discovery turns.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple


def _read_small(path: Path, max_bytes: int = 16_384) -> str:
    try:
        if not path.is_file():
            return ""
        with path.open("rb") as fh:
            return fh.read(max_bytes).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _detect_python(wd: Path) -> Optional[Tuple[str, str, str]]:
    pyproject = wd / "pyproject.toml"
    pytest_ini = wd / "pytest.ini"
    setup_cfg = wd / "setup.cfg"
    reqs = wd / "requirements.txt"
    if not any(p.is_file() for p in (pyproject, pytest_ini, setup_cfg, reqs)):
        return None

    text = _read_small(pyproject) + "\n" + _read_small(setup_cfg) + "\n" + _read_small(reqs)
    lower = text.lower()

    # FA26-2 (audit 2026-12-26): both venv layouts, trust-gated via the
    # shared resolver.  The old check only knew ``.venv/bin/python``, so
    # Windows models were told to use bare ``python`` -- which mapped to
    # CodingAgent's interpreter, not the workspace's.
    from src.core.context.workspace_interpreter import find_workspace_venv_python

    venv_rel = find_workspace_venv_python(wd)
    py_bin = venv_rel if venv_rel else "python"

    if (wd / "uv.lock").is_file():
        pm = "uv"
    elif (wd / "poetry.lock").is_file():
        pm = "poetry"
    else:
        pm = "pip"

    frameworks: List[str] = []
    if pytest_ini.is_file() or "pytest" in lower:
        frameworks.append("pytest")
    if "ruff" in lower:
        frameworks.append("ruff")
    if "mypy" in lower:
        frameworks.append("mypy")

    test_cmd = f"{py_bin} -m pytest -q" if ("pytest" in frameworks or (wd / "tests").is_dir()) else f"{py_bin} -m unittest"
    fw_str = ", ".join(frameworks) if frameworks else "stdlib"
    return f"Python ({pm})", fw_str, test_cmd


def _detect_js(wd: Path) -> Optional[Tuple[str, str, str]]:
    pkg = wd / "package.json"
    if not pkg.is_file():
        if (wd / "tsconfig.json").is_file():
            tests = " && node test.cjs" if (wd / "test.cjs").is_file() else ""
            return "TypeScript", "tsc", "tsc -p tsconfig.json" + tests
        if (wd / "test.cjs").is_file():
            return "JavaScript", "Node", "node test.cjs"
        return None
    raw = _read_small(pkg)
    try:
        data = json.loads(raw) if raw else {}
    except Exception:
        data = {}

    if (wd / "pnpm-lock.yaml").is_file():
        pm = "pnpm"
    elif (wd / "yarn.lock").is_file():
        pm = "yarn"
    elif (wd / "bun.lockb").is_file() or (wd / "bun.lock").is_file():
        pm = "bun"
    else:
        pm = "npm"

    deps: dict[str, object] = {}
    if isinstance(data, dict):
        deps.update(data.get("dependencies") or {})
        deps.update(data.get("devDependencies") or {})
    raw_scripts = data.get("scripts") if isinstance(data, dict) else None
    scripts: dict[str, object] = raw_scripts if isinstance(raw_scripts, dict) else {}

    lang = "TypeScript" if ("typescript" in deps or (wd / "tsconfig.json").is_file()) else "JavaScript"
    frameworks: List[str] = []
    for cand in ("vitest", "jest", "mocha", "eslint", "next", "react", "vite"):
        if cand in deps:
            frameworks.append(cand)
    test_cmd = f"{pm} test" if "test" in scripts else (f"npx {frameworks[0]}" if frameworks else f"{pm} test")
    return f"{lang} ({pm})", ", ".join(frameworks) if frameworks else "node", test_cmd


def _detect_rust(wd: Path) -> Optional[Tuple[str, str, str]]:
    if not (wd / "Cargo.toml").is_file():
        return None
    return "Rust (cargo)", "cargo", "cargo test"


def _detect_go(wd: Path) -> Optional[Tuple[str, str, str]]:
    if not (wd / "go.mod").is_file():
        return None
    return "Go (go modules)", "go test", "go test ./..."


def _detect_make_targets(wd: Path) -> List[str]:
    mf = wd / "Makefile"
    if not mf.is_file():
        return []
    text = _read_small(mf, max_bytes=8_192)
    targets = []
    for target in ("test", "check", "lint", "build"):
        if re.search(rf"^{target}\s*:", text, re.MULTILINE):
            targets.append(target)
    return targets


def _shell_operators_allowed() -> bool:
    """Whether ``bash`` accepts ``&&``, ``|`` and the like here (see tool_preflight)."""
    from src.tools._bash_safety import _is_os_sandbox_enforced
    from src.tools._bash_steps import chains_enabled

    return _is_os_sandbox_enforced() or chains_enabled()


def _shell_line() -> str:
    """What ``bash`` accepts here; empty when it is an ordinary shell."""
    from src.tools._bash_safety import _is_os_sandbox_enforced

    if not _shell_operators_allowed():
        return "bash: one command per call, already in the working directory; && ; | > < are refused"
    if _is_os_sandbox_enforced():
        return ""
    return (
        "bash: already in the working directory, no shell; a && b, a ; b, 2>&1 and | head/tail/grep/wc -l work, "
        "other pipes, > and < do not"
    )


def _environment_lines(wd: Path) -> List[str]:
    """Where the run is and how its shell works, in at most two lines (FA26-40)."""
    system = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
    in_git = any((p / ".git").exists() for p in (wd, *wd.parents))
    lines = [f"Working directory: {wd.as_posix()} | Git repository: {'yes' if in_git else 'no'} | System: {system}"]
    if shell := _shell_line():
        lines.append(shell)
    return lines


def build_workspace_bootstrap_summary(workdir: str | Path) -> str:
    """Build a deterministic workspace summary of a few lines without spawning subprocesses."""
    try:
        wd = Path(workdir).resolve()
    except OSError:
        return ""
    if not wd.is_dir():
        return ""

    stacks: List[Tuple[str, str, str]] = []
    for detector in (_detect_python, _detect_js, _detect_rust, _detect_go):
        hit = detector(wd)
        if hit is not None:
            stacks.append(hit)

    make_targets = _detect_make_targets(wd)
    lines: List[str] = ["<workspace_bootstrap>", *_environment_lines(wd)]
    if stacks:
        langs = ", ".join(s[0] for s in stacks)
        fws = ", ".join(s[1] for s in stacks if s[1])
        test_cmds = " | ".join(s[2] for s in stacks)
        lines.append(f"Stack: {langs}")
        lines.append(f"Tools/Frameworks: {fws}")
        lines.append(f"Test command: {test_cmds}")
    if make_targets:
        lines.append(f"Makefile targets: {', '.join(make_targets)}")
    lines.append("</workspace_bootstrap>")
    return "\n".join(lines)

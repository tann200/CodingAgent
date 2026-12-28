"""JS/TS verification tools and auto-formatters extracted from verification_tools.py (OPT-06).

All public and helper symbols are re-exported from ``src/tools/verification_tools.py``
and look up ``_run_subprocess`` / ``shutil`` / formatter caches via ``verification_tools``
so existing monkeypatches remain 100% transparent.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

_logger = logging.getLogger(__name__)


def _vt() -> Any:
    from src.tools import verification_tools

    return verification_tools


_HINT = (
    "This check needs a sandbox and this computer has none, so nothing was checked. The user can allow it with "
    '"sandbox": "optional" in the user config.json.'
)


def _run_check(workdir: Path, argv: list[str], home: str, sandboxed: bool, timeout: int) -> Any:
    limits = {"GOTOOLCHAIN": "local", "GOPROXY": "off", "GOSUMDB": "off"}
    if sandboxed:
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "LANG") if k in os.environ}
        env.update(HOME=home, TMPDIR=home, TMP=home, TEMP=home, GOCACHE=str(Path(home) / "go-build"), **limits)
        return _vt()._run_subprocess(argv, cwd=str(workdir), capture_output=True, text=True, env=env,
                                     check=False, timeout=timeout, sandbox_level="full")
    from src.tools.sandbox import _scrub_sandbox_env

    # As run_tests does: the user's environment without secrets, so installed modules are found.
    # The whole path of the program, because Windows does not find tsc.cmd by the name tsc.
    program = _vt().shutil.which(argv[0]) or argv[0]
    return _vt()._run_subprocess([program, *argv[1:]], cwd=str(workdir), capture_output=True, text=True,
                                 env={**_scrub_sandbox_env(os.environ), **limits}, check=False, timeout=timeout)


def run_required_check(workdir: Path, argv: list[str], timeout: int = 120) -> Dict[str, Any]:
    """Run a fixed verifier stage. Never turn absent or unenforced checks green."""
    from src.tools.sandbox import sandbox_enforces_fs_and_network
    from src.tools.sandbox_setting import counts_without_sandbox

    receipt: Dict[str, Any] = {"command": shlex.join(argv), "status": "error"}
    if not _vt().shutil.which(argv[0]):
        return {**receipt, "error": "missing_toolchain"}
    sandboxed = sandbox_enforces_fs_and_network()
    if not sandboxed and not counts_without_sandbox():
        return {**receipt, "error": "verifier_unavailable", "hint": _HINT}
    try:
        if sandboxed:
            with tempfile.TemporaryDirectory(dir=workdir) as home:
                proc = _run_check(workdir, argv, home, True, timeout)
        else:
            proc = _run_check(workdir, argv, "", False, timeout)
    except subprocess.TimeoutExpired:
        return {**receipt, "error": "timeout"}
    except Exception:
        return {**receipt, "error": "verifier_unavailable"}
    receipt.update(returncode=proc.returncode, sandbox_enforced=getattr(proc, "sandbox_enforced", False) is True)
    if sandboxed and not receipt["sandbox_enforced"]:
        return {**receipt, "error": "verifier_unavailable"}
    from src.core.security.redaction import redact_secrets

    output = f"{getattr(proc, 'stdout', '') or ''}\n{getattr(proc, 'stderr', '') or ''}".strip()
    if output:
        receipt["output"] = redact_secrets(output)[-1500:]
    if proc.returncode != 0:
        return {**receipt, "status": "fail", "error": "verifier_failed"}
    return {**receipt, "status": "ok"}


def run_js_tests(
    workdir: str, test_files: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Run JS/TypeScript tests using jest, vitest, or mocha (whichever is available)."""
    vt = _vt()
    try:
        scripts = _package(workdir).get("scripts")
        script = str(scripts.get("test") or "") if isinstance(scripts, dict) else ""
        # The runner has to be a command of the script, not a word in an argument.
        named = [
            word for part in re.split(r"&&|\|\||[;|&]", script) for word in part.split()[:3]
            if word in ("vitest", "jest", "mocha", "jasmine")
        ][:1]
        starts = {"vitest": "npx --no-install vitest run"}
        for runner in [*named, "jest", "vitest", "mocha"]:
            if not vt.shutil.which("npx") or not _is_installed(workdir, runner):
                continue
            runner_cmd = starts.get(runner, f"npx --no-install {runner}")
            parts = runner_cmd.split()
            cmd = parts[:]
            if test_files:
                cmd.append("--")
                cmd.extend(test_files)
            proc = vt._run_subprocess(
                cmd,
                cwd=workdir,
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            stdout = proc.stdout + proc.stderr
            passed_m = re.search(r"(\d+)\s+(?:tests? )?passed", stdout, re.IGNORECASE)
            failed_m = re.search(r"(\d+)\s+(?:tests? )?failed", stdout, re.IGNORECASE)
            return {
                "status": "ok" if proc.returncode == 0 else "fail",
                "runner": runner_cmd,
                "command": shlex.join(cmd),
                "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
                "returncode": proc.returncode,
                "passed": int(passed_m.group(1)) if passed_m else None,
                "failed": int(failed_m.group(1)) if failed_m else None,
                "summary": stdout[-1000:],
            }

        if named:
            return {"status": "skipped", "unchecked": True, "reason": f"{named[0]} is not installed in the project"}
        return {
            "status": "skipped",
            "reason": "No JS test runner found (jest/vitest/mocha). Install via npm.",
        }
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "JS tests timed out after 120 seconds"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def _parse_tsc_output(output: str) -> List[Dict[str, Any]]:
    """Parse tsc output: path(line,col): error TSxxxx: message."""
    errors = []
    pattern = r"^(.+?)\((\d+),(\d+)\):\s+error\s+(TS\d+):\s+(.+)$"
    for line in output.splitlines():
        m = re.match(pattern, line.strip())
        if m:
            errors.append(
                {
                    "file": m.group(1),
                    "line": int(m.group(2)),
                    "column": int(m.group(3)),
                    "code": m.group(4),
                    "message": m.group(5),
                }
            )
    return errors


def run_ts_check(workdir: str) -> Dict[str, Any]:
    """Run TypeScript type-checking via tsc --noEmit."""
    vt = _vt()
    try:
        if not (Path(workdir) / "tsconfig.json").is_file():
            return {"status": "skipped", "reason": "the project has no tsconfig.json"}
        has_local_tsc = _is_installed(workdir, "tsc")
        has_global_tsc = bool(vt.shutil.which("tsc"))
        if has_local_tsc and vt.shutil.which("npx"):
            cmd = ["npx", "--no-install", "tsc", "--noEmit"]
        elif has_global_tsc:
            cmd = ["tsc", "--noEmit"]
        else:
            return {
                "status": "skipped",
                "reason": "tsc not found and npx not available",
            }

        proc = vt._run_subprocess(
            cmd, cwd=workdir, capture_output=True, text=True, check=False, timeout=120
        )
        stdout = proc.stdout + proc.stderr
        errors = _parse_tsc_output(stdout)
        return {
            "status": "ok" if proc.returncode == 0 else "fail",
            "command": " ".join(cmd),
            "returncode": proc.returncode,
            "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
            "error_count": len(errors),
            "errors": errors,
            "summary": stdout[-2000:],
        }
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "tsc timed out after 120 seconds"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def _parse_eslint_compact(output: str) -> List[Dict[str, Any]]:
    """Parse ESLint --format=compact: path: line N, col M, severity - message."""
    errors = []
    pattern = r"^(.+?):\s+line\s+(\d+),\s+col\s+(\d+),\s+(Error|Warning)\s+-\s+(.+)$"
    for line in output.splitlines():
        m = re.match(pattern, line.strip())
        if m:
            errors.append(
                {
                    "file": m.group(1),
                    "line": int(m.group(2)),
                    "column": int(m.group(3)),
                    "severity": m.group(4).lower(),
                    "message": m.group(5),
                }
            )
    return errors


_ESLINT_CONFIGS = ("eslint.config.*", ".eslintrc", ".eslintrc.*")


def _package(workdir: str) -> Dict[str, Any]:
    try:
        value = json.loads((Path(workdir) / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _is_installed(workdir: str, tool: str) -> bool:
    """Whether the project has its own copy; ``npx --no-install`` fails without one."""
    return any((Path(workdir) / "node_modules" / ".bin" / (tool + ending)).exists() for ending in ("", ".cmd"))


def _uses_eslint(workdir: str) -> bool:
    return "eslintConfig" in _package(workdir) or any(next(Path(workdir).glob(name), None) for name in _ESLINT_CONFIGS)


def _parse_eslint_json(output: str) -> List[Dict[str, Any]]:
    try:
        files = json.loads(output[output.index("[") : output.rindex("]") + 1])
    except ValueError:
        return []
    return [
        {"file": item.get("filePath"), "line": message.get("line"), "col": message.get("column"),
         "severity": "error" if message.get("severity") == 2 else "warning", "message": message.get("message")}
        for item in files if isinstance(item, dict) for message in item.get("messages") or []
    ]


def run_eslint(workdir: str, paths: Optional[List[str]] = None) -> Dict[str, Any]:
    """Run ESLint on JS/TypeScript files, in a project that uses it.

    ESLint that cannot start says nothing about the code, so it is no failure (FA26-61).
    """
    vt = _vt()
    if not _uses_eslint(workdir):
        return {"status": "skipped", "reason": "the project has no ESLint configuration"}
    if _is_installed(workdir, "eslint") and vt.shutil.which("npx"):
        runner = ["npx", "--no-install", "eslint"]
    elif vt.shutil.which("eslint"):
        runner = ["eslint"]
    else:
        return {"status": "skipped", "reason": "eslint not found"}
    try:
        for style, parse in (("compact", _parse_eslint_compact), ("json", _parse_eslint_json)):
            cmd = runner + [f"--format={style}", "--"] + (paths or ["."])
            proc = vt._run_subprocess(
                cmd, cwd=workdir, capture_output=True, text=True, check=False, timeout=60
            )
            stdout = proc.stdout + proc.stderr
            errors = parse(stdout)
            # ESLint 9 has no "compact" any more.
            if proc.returncode != 2 or not re.search(r"formatter", stdout, re.IGNORECASE):
                break
        if proc.returncode == 2:  # 1: problems in the code; 2: ESLint itself failed
            return {"status": "skipped", "reason": "eslint could not run", "unchecked": True, "summary": stdout[-1000:]}
        if proc.returncode not in (0, 1):
            return {"status": "error", "error": f"eslint ended with exit code {proc.returncode}", "summary": stdout[-1000:]}
        error_count = sum(1 for e in errors if e.get("severity") == "error")
        warning_count = sum(1 for e in errors if e.get("severity") == "warning")
        return {
            "status": "ok" if proc.returncode == 0 else "fail",
            "command": " ".join(cmd),
            "returncode": proc.returncode,
            "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
            "error_count": error_count,
            "warning_count": warning_count,
            "errors": errors,
            "summary": stdout[-1000:],
        }
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "eslint timed out after 60 seconds"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def format_file(path: str) -> Dict[str, Any]:
    """Auto-format a file using the appropriate formatter for its language."""
    vt = _vt()
    p = Path(path)
    if not p.exists():
        return {"status": "skipped", "reason": "file does not exist"}

    suffix = p.suffix.lower()
    formatter = None
    cmd = None

    if suffix == ".py":
        if vt.shutil.which("ruff"):
            formatter = "ruff"
            cmd = ["ruff", "format", "--quiet", str(p)]
        elif vt.shutil.which("black"):
            formatter = "black"
            cmd = ["black", "--quiet", str(p)]
    elif suffix in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"):
        if vt.shutil.which("prettier"):
            formatter = "prettier"
            cmd = ["prettier", "--write", "--log-level", "error", str(p)]
    elif suffix == ".go":
        if vt.shutil.which("gofmt"):
            formatter = "gofmt"
            cmd = ["gofmt", "-w", str(p)]
    elif suffix == ".rs":
        if vt.shutil.which("rustfmt"):
            formatter = "rustfmt"
            cmd = ["rustfmt", "--edition", "2021", str(p)]

    if cmd is None:
        return {
            "status": "skipped",
            "reason": f"no formatter available for {suffix or 'unknown'}",
        }

    try:
        result = vt._run_subprocess(
            cmd,
            cwd=p.parent,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return {
                "status": "error",
                "formatter": formatter,
                "path": path,
                "error": (
                    result.stderr or result.stdout or "formatter exited non-zero"
                ).strip()[:500],
            }
        return {"status": "ok", "formatter": formatter, "path": path}
    except subprocess.TimeoutExpired:
        return {
            "status": "error",
            "formatter": formatter,
            "path": path,
            "error": "formatter timed out",
        }
    except Exception as exc:
        return {
            "status": "error",
            "formatter": formatter,
            "path": path,
            "error": str(exc),
        }


def _load_config() -> Dict[str, Any]:
    """Load formatters.yaml; return built-in fallback on error."""
    vt = _vt()
    if vt._yaml is None:
        return {}
    try:
        if vt._FORMATTER_CONFIG_PATH.exists():
            return vt._yaml.safe_load(vt._FORMATTER_CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        pass
    return {
        ".py": {"cmd": ["black", "--quiet", "{file}"]},
        ".go": {"cmd": ["gofmt", "-w", "{file}"]},
        ".rs": {"cmd": ["rustfmt", "{file}"]},
    }


def _get_config() -> Dict[str, Any]:
    vt = _vt()
    if vt._FORMATTER_CONFIG is None:
        vt._FORMATTER_CONFIG = _load_config()
    return vt._FORMATTER_CONFIG


def _get_cmd(ext: str, file_path: str) -> Optional[List[str]]:
    """Return the configured formatter command for *ext*, or None if unavailable."""
    vt = _vt()
    if ext in vt._CMD_CACHE:
        cached = vt._CMD_CACHE[ext]
        if cached is None:
            return None
        return [part.replace("{file}", file_path) for part in cached]

    cfg = _get_config()
    entry = cfg.get(ext)
    if not entry:
        vt._CMD_CACHE[ext] = None
        return None

    template: List[str] = entry.get("cmd", [])
    if not template:
        vt._CMD_CACHE[ext] = None
        return None

    binary = template[0]
    if not vt.shutil.which(binary):
        _logger.debug("formatter: %s not found on PATH — skipping for %s", binary, ext)
        vt._CMD_CACHE[ext] = None
        return None

    vt._CMD_CACHE[ext] = template
    return [part.replace("{file}", file_path) for part in template]


def run_formatter(file_path: str, timeout: float = 15.0) -> bool:
    """Run the configured auto-formatter for *file_path* (merged from formatter.py)."""
    from src.tools.project_formatter import KNOWN, format_after_edit

    ext = Path(file_path).suffix.lower()
    if ext in KNOWN:  # only what the project uses (FA26-76)
        try:
            return bool(format_after_edit(file_path, "")["status"] == "ok")
        except Exception as exc:
            _logger.debug("formatter: %s was not formatted: %s", file_path, exc)
            return False
    cmd = _get_cmd(ext, str(Path(file_path).resolve()))
    if cmd is None:
        return False

    try:
        from src.tools.sandbox import run_sandboxed

        result = run_sandboxed(
            cmd,
            cwd=Path(file_path).resolve().parent,
            capture_output=True,
            text=True,
            timeout=timeout,
            network=False,
        )
        if result.returncode != 0:
            _logger.debug(
                "formatter: %s exited %d for %s: %s",
                cmd[0],
                result.returncode,
                file_path,
                result.stderr.strip()[:200],
            )
            return False
        _logger.debug("formatter: %s ran successfully on %s", cmd[0], file_path)
        return True
    except subprocess.TimeoutExpired:
        _logger.debug("formatter: %s timed out for %s", cmd[0], file_path)
        return False
    except Exception as exc:
        _logger.debug("formatter: unexpected error running %s: %s", cmd[0], exc)
        return False


def _resolve_pytest_command_and_env(
    workdir: str,
) -> tuple[Optional[List[str]], Dict[str, str]]:
    """Build pytest base command and scrubbed env with workdir on PYTHONPATH.

    FA26-2 (audit 2026-12-26): prefer the WORKSPACE's own virtualenv
    interpreter (trusted workspaces only, both layouts) so project tests run
    against the project's site-packages instead of CodingAgent's -- a
    ``src/``-layout workspace would otherwise have its installed copy tested
    instead of the edit, and scratch tests could crash inside CA's own
    dependencies (faceoff 440).  A trusted workspace venv without pytest
    yields ``None``: callers report ``skipped`` -- never a silent fallback
    to the host pytest.  Without a workspace venv the historical behaviour
    holds: ``sys.executable -m pytest`` (cwd always on ``sys.path[0]``,
    critical in fresh workdirs without ``conftest.py`` / ``pyproject.toml``,
    especially on Windows) with a bare ``pytest`` script as last resort.
    """
    import importlib.util as _ilu
    import shutil as _shutil
    import sys as _sys

    from src.core.context.workspace_interpreter import resolve_test_interpreter

    interp, source = resolve_test_interpreter(workdir)
    base_pytest_cmd: Optional[List[str]]
    if source == "workspace_venv" and interp is not None:
        base_pytest_cmd = [interp, "-m", "pytest"]
    elif source == "venv_without_pytest":
        base_pytest_cmd = None
    elif _ilu.find_spec("pytest") is not None:
        base_pytest_cmd = [_sys.executable, "-m", "pytest"]
    else:
        pytest_bin = _shutil.which("pytest")
        base_pytest_cmd = [pytest_bin] if pytest_bin else None

    from src.tools.sandbox import _scrub_sandbox_env

    existing_pypath = os.environ.get("PYTHONPATH", "")
    test_env = _scrub_sandbox_env(os.environ)
    if existing_pypath:
        parts = existing_pypath.split(os.pathsep)
        if workdir not in parts:
            test_env["PYTHONPATH"] = f"{workdir}{os.pathsep}{existing_pypath}"
        else:
            test_env["PYTHONPATH"] = existing_pypath
    else:
        test_env["PYTHONPATH"] = workdir
    return base_pytest_cmd, test_env

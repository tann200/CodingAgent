from typing import Dict, Any, List, Optional, Union
from pathlib import Path
import logging
import subprocess
import shutil
import shlex
import os
import re
import sys  # noqa: F401
import time

try:
    import yaml as _yaml
except ImportError:
    _yaml = None  # type: ignore[assignment]

from src.tools.hidden_program import program_not_visible
from src.tools._verification_formatters import (  # noqa: F401
    _get_cmd,
    _get_config,
    _load_config,
    _parse_eslint_compact,
    _parse_tsc_output,
    _resolve_pytest_command_and_env,
    format_file,
    run_eslint,
    run_formatter,
    run_js_tests,
    run_ts_check,
)

_logger = logging.getLogger(__name__)
_FORMATTER_CONFIG_PATH = Path(__file__).parents[1] / "config" / "formatters.yaml"
_CMD_CACHE: Dict[str, Optional[List[str]]] = {}
_FORMATTER_CONFIG: Optional[Dict[str, Any]] = None


def _safe_resolve_workdir(workdir: str) -> str:
    """Resolve workdir to a real absolute path, rejecting path-traversal attempts.

    Raises ValueError when the resolved path escapes the workspace or lands in a
    sensitive OS directory.  Uses the same resolve-and-bound-check pattern as
    ``_path_utils.safe_resolve``.
    """
    try:
        p = Path(workdir)
        if not p.is_absolute():
            raise ValueError(f"workdir must be an absolute path, got: {workdir!r}")
        try:
            resolved = p.resolve(strict=True)
        except FileNotFoundError:
            resolved = p.resolve()
        real_path = os.path.realpath(resolved)

        # Reject root-level system directories that the agent must never
        # execute in.  Uses os.path.realpath so /etc → /private/etc on macOS.
        _BLOCKED_BASES = ("/etc", "/usr", "/bin", "/sbin", "/boot", "/proc", "/sys")
        for base in _BLOCKED_BASES:
            blocked_real = os.path.realpath(base)
            if real_path == blocked_real or real_path.startswith(blocked_real + os.sep):
                raise ValueError(
                    f"workdir {workdir!r} resolves to {real_path!r} which is "
                    f"a blocked system directory"
                )

        return str(resolved)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Invalid workdir: {workdir!r}") from exc


def _run_subprocess(cmd: list[str], cwd: Union[str, Path], **kwargs) -> subprocess.CompletedProcess:
    from src.tools.sandbox import run_sandboxed

    return run_sandboxed(
        cmd,
        cwd=Path(cwd),
        network=False,
        **kwargs,
    )


def run_tests(
    workdir: str,
    test_files: Optional[List[str]] = None,
    use_last_failed: bool = False,
    changed_files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run pytest with STRUCTURED output.

    Returns normalized dict with:
    - status: ok | fail | error | skipped
    - passed: number of passed tests
    - failed: number of failed tests
    - failed_tests: list of failed test names
    - errors: list of error details
    - tracebacks: full error traces for debugging

    Args:
        workdir: Working directory for tests
        test_files: Specific test files to run (optional)
        use_last_failed: If True, run only the test files named by the previous
            run's lastfailed cache, with the pytest cache provider disabled
            (FA26-11); never collect the whole repository.
        changed_files: If provided, run tests that are in or depend on these files
    """
    # P2-5: Reject path-traversal attempts
    try:
        workdir = _safe_resolve_workdir(workdir)
    except ValueError as e:
        return {"status": "error", "error": str(e)}
    try:
        base_pytest_cmd, test_env = _resolve_pytest_command_and_env(workdir)
        if base_pytest_cmd is None:
            # FA26-2: a trusted workspace venv without pytest must never
            # silently fall back to the host pytest -- say which one.
            from src.core.context.workspace_interpreter import (
                find_workspace_venv_python,
            )

            venv_rel = find_workspace_venv_python(workdir)
            if venv_rel is not None:
                return {
                    "status": "skipped",
                    "reason": f"workspace venv ({venv_rel}) lacks pytest",
                }
            return {"status": "skipped", "reason": "pytest not installed"}

        cmd = [*base_pytest_cmd, "-v", "--tb=short"]

        if use_last_failed:
            # FA26-11: run only the test files pytest's own cache names.  The
            # old --lf --co pass collected the WHOLE repository (any
            # unimportable test file errored the run and rolled back good
            # work) and rewrote the tracked lastfailed cache (tripping
            # workspace_changed).  -p no:cacheprovider leaves it untouched.
            from src.tools._last_failed import last_failed_test_files

            lf_files = last_failed_test_files(workdir)
            if not lf_files:
                return {
                    "status": "skipped",
                    "reason": "last-failed cache names no existing test files",
                }
            cmd = [
                *base_pytest_cmd,
                "-v",
                "--tb=short",
                "-p",
                "no:cacheprovider",
                "--",
                *lf_files,
            ]
        elif changed_files:
            test_ids = _get_tests_for_files(workdir, changed_files)
            if test_ids:
                cmd.extend(test_ids)
                cmd.append("--co")
                proc = _run_subprocess(
                    cmd,
                    cwd=workdir,
                    env=test_env,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=30,
                )
                if proc.returncode not in (0, 5):
                    changed_ids = _extract_collected_test_ids(proc.stdout)
                    if changed_ids:
                        cmd = [*base_pytest_cmd, "-v", "--tb=short"]
                        cmd.extend(changed_ids)
                    else:
                        cmd = [*base_pytest_cmd, "-v", "--tb=short", workdir]
                else:
                    cmd = [*base_pytest_cmd, "-v", "--tb=short"]
                    cmd.extend(test_ids)
            else:
                cmd.append(workdir)
        elif test_files:
            cmd.append("--")
            cmd.extend(test_files)
        else:
            cmd.append(workdir)

        proc = _run_subprocess(
            cmd,
            cwd=workdir,
            env=test_env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

        stdout = proc.stdout
        # stderr reserved for future use

        # Parse pytest output for structured data
        passed, failed = _parse_pytest_summary(stdout)
        failed_tests = _extract_failed_tests(stdout)
        errors = _extract_test_errors(stdout)
        tracebacks = _extract_tracebacks(stdout)

        status = "ok" if proc.returncode == 0 else ("skipped" if proc.returncode == 5 else "fail")
        return {
            "status": status,
            "returncode": proc.returncode,
            "command": shlex.join(cmd),
            "interpreter": cmd[0],
            "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
            "passed": passed,
            "failed": failed,
            "failed_tests": failed_tests,
            "errors": errors,
            "tracebacks": tracebacks,
            "summary": stdout[-1000:] if stdout else "",  # Last 1000 chars
        }
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "Tests timed out after 120 seconds"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def _extract_collected_test_ids(output: str) -> List[str]:
    """Extract test IDs from pytest --collect-only output."""
    test_ids = []
    for line in output.split("\n"):
        match = re.search(r"<Function\s+(\S+)>|<Module\s+(\S+)>|<Class\s+(\S+)>", line)
        if match:
            test_ids.append(match.group(1) or match.group(2) or match.group(3))
    return test_ids


def _get_tests_for_files(workdir: str, changed_files: List[str]) -> List[str]:
    """Find tests that are in or depend on the changed files."""
    test_files = set()
    for f in changed_files:
        if f.endswith("_test.py") or f.startswith("test_") or "/tests/" in f:
            test_files.add(f)
        else:
            base = f.replace(".py", "")
            test_candidates = [
                f"test_{base}.py",
                f"{base}_test.py",
                f"tests/test_{base}.py",
                f"tests/{base}_test.py",
            ]
            for tc in test_candidates:
                if os.path.exists(os.path.join(workdir, tc)):
                    test_files.add(tc)
    return sorted(test_files)


def _parse_pytest_summary(output: str) -> tuple:
    """Parse pytest output for pass/fail counts."""
    passed = 0
    failed = 0

    # Look for patterns like "5 passed" or "3 failed, 2 passed"
    passed_match = re.search(r"(\d+) passed", output)
    failed_match = re.search(r"(\d+) failed", output)

    if passed_match:
        passed = int(passed_match.group(1))
    if failed_match:
        failed = int(failed_match.group(1))

    return passed, failed


def _extract_failed_tests(output: str) -> List[str]:
    """Extract list of failed test names from pytest -v output.

    Handles:
    - path/test_file.py::test_func FAILED
    - path/test_file.py::TestClass::test_method FAILED
    - path/test_file.py::test_func[param-id] FAILED  (parametrized)
    """
    failed = []
    for line in output.split("\n"):
        if "FAILED" not in line:
            continue
        # Match full pytest node id: file.py::anything FAILED
        # The node id can contain :: separators and [param] brackets
        match = re.search(r"(\S+\.py(?:::\S+?)+(?:\[.*?\])?)\s+FAILED", line)
        if match:
            failed.append(match.group(1))
        elif "::" in line:
            # Fallback: grab everything before " FAILED"
            parts = line.split(" FAILED")[0].strip().split()
            if parts:
                failed.append(parts[-1])
    return failed


def _extract_test_errors(output: str) -> List[Dict[str, str]]:
    """Extract test error details."""
    errors = []

    # Look for ERROR lines
    for line in output.split("\n"):
        if "ERROR" in line:
            errors.append({"type": "error", "message": line.strip()})

    return errors


def _extract_tracebacks(output: str) -> List[str]:
    """Extract full tracebacks for failed tests."""
    tracebacks = []
    current_tb = []
    in_traceback = False

    for line in output.split("\n"):
        if "FAILED" in line or "ERROR" in line:
            in_traceback = True
            current_tb = [line]
        elif in_traceback:
            if line.strip() and not line.startswith("="):
                current_tb.append(line)
            elif line.startswith("="):
                if current_tb:
                    tracebacks.append("\n".join(current_tb))
                in_traceback = False
                current_tb = []

    if current_tb:
        tracebacks.append("\n".join(current_tb))

    return tracebacks


def run_linter(
    workdir: str, fix: bool = False, paths: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Run language-appropriate linters with STRUCTURED output.

    Dispatches to ruff (Python), eslint (JS/JSX), tsc (TS/TSX),
    cargo clippy (Rust), go vet (Go) based on detected file extensions.

    Returns unified result shape:
    - status: ok | fail | error | skipped
    - languages_checked: list of language names
    - total_errors: number of errors
    - total_warnings: number of warnings
    - errors: list of {file, line, message, severity, language} dicts

    Subprocess calls are dispatched to helpers that each enforce timeout=60 or
    timeout=120 so a hung linter can never block verification_node indefinitely.
    """
    try:
        # Collect files to lint
        file_exts: Dict[str, List[str]] = {}
        if paths:
            for p in paths:
                ext = Path(p).suffix.lower()
                file_exts.setdefault(ext, []).append(p)
        else:
            ext_priority = {
                ".py": "python",
                ".js": "javascript",
                ".mjs": "javascript",
                ".cjs": "javascript",
                ".jsx": "javascript",
                ".ts": "typescript",
                ".tsx": "typescript",
                ".rs": "rust",
                ".go": "go",
            }
            for root, dirs, fnames in os.walk(workdir):
                dirs[:] = [
                    d
                    for d in dirs
                    if not d.startswith(
                        (".git", "node_modules", "target", "__pycache__")
                    )
                ]
                for fn in fnames:
                    ext = Path(fn).suffix.lower()
                    if ext in ext_priority:
                        file_exts.setdefault(ext, []).append(str(Path(root) / fn))

        all_errors: List[Dict[str, Any]] = []
        languages_checked: List[str] = []
        commands: List[Dict[str, Any]] = []
        py_files = file_exts.get(".py", [])
        js_files = (
            file_exts.get(".js", [])
            + file_exts.get(".mjs", [])
            + file_exts.get(".cjs", [])
            + file_exts.get(".jsx", [])
        )
        ts_files = file_exts.get(".ts", []) + file_exts.get(".tsx", [])
        rs_files = file_exts.get(".rs", [])
        go_files = file_exts.get(".go", [])

        if py_files:
            languages_checked.append("python")
            result = _run_ruff(workdir, fix)
            commands.append({k: result[k] for k in ("command", "returncode", "sandbox_enforced") if k in result})
            for e in result.get("errors", []):
                e["language"] = "python"
                all_errors.append(e)

        if js_files:
            languages_checked.append("javascript")
            result = _run_eslint_internal(workdir)
            commands.append({k: result[k] for k in ("command", "returncode", "sandbox_enforced") if k in result})
            for e in result.get("errors", []):
                e["language"] = "javascript"
                all_errors.append(e)

        if ts_files:
            languages_checked.append("typescript")
            result = _run_tsc_internal(workdir)
            commands.append({k: result[k] for k in ("command", "returncode", "sandbox_enforced") if k in result})
            for e in result.get("errors", []):
                e["language"] = "typescript"
                all_errors.append(e)

        if rs_files and shutil.which("cargo"):
            languages_checked.append("rust")
            result = _run_clippy(workdir)
            commands.append({k: result[k] for k in ("command", "returncode", "sandbox_enforced") if k in result})
            for e in result.get("errors", []):
                e["language"] = "rust"
                all_errors.append(e)

        if go_files and shutil.which("go"):
            languages_checked.append("go")
            result = _run_go_vet(workdir)
            commands.append({k: result[k] for k in ("command", "returncode", "sandbox_enforced") if k in result})
            for e in result.get("errors", []):
                e["language"] = "go"
                all_errors.append(e)

        error_count = sum(1 for e in all_errors if e.get("severity") == "error")
        warning_count = sum(1 for e in all_errors if e.get("severity") == "warning")
        command = commands[0]["command"] if len(commands) == 1 and commands[0].get("command") else None
        sandbox_enforced = (
            all(bool(c.get("sandbox_enforced")) for c in commands) if commands else False
        )
        out: Dict[str, Any] = {
            "status": "ok" if error_count == 0 else "fail",
            "languages_checked": languages_checked,
            "total_errors": error_count,
            "total_warnings": warning_count,
            "errors": all_errors,
            "commands": commands,
            "sandbox_enforced": sandbox_enforced,
        }
        if command:
            out["command"] = command
        return out
    except Exception as e:
        return {"status": "error", "error": str(e)}


def _run_ruff(workdir: str, fix: bool = False) -> Dict[str, Any]:
    """Internal ruff runner."""
    if not shutil.which("ruff"):
        return {"status": "skipped", "errors": []}
    cmd = ["ruff", "check", workdir]
    if fix:
        cmd.append("--fix")
    proc = _run_subprocess(
        cmd, cwd=workdir, capture_output=True, text=True, check=False, timeout=60
    )
    if program_not_visible(proc):
        return {"status": "skipped", "errors": []}
    errors = _parse_ruff_output(proc.stdout)
    return {
        "status": "ok" if proc.returncode == 0 else "fail",
        "command": shlex.join(cmd),
        "returncode": proc.returncode,
        "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
        "errors": errors,
    }


def _run_eslint_internal(workdir: str) -> Dict[str, Any]:
    """Internal eslint runner."""
    runner = None
    if shutil.which("eslint"):
        runner = ["eslint"]
    elif shutil.which("npx"):
        runner = ["npx", "--no-install", "eslint"]
    else:
        return {"status": "skipped", "errors": []}
    cmd = runner + ["--format=compact", "."]
    proc = _run_subprocess(
        cmd, cwd=workdir, capture_output=True, text=True, check=False, timeout=60
    )
    if program_not_visible(proc):
        return {"status": "skipped", "errors": []}
    errors = _parse_eslint_compact(proc.stdout + proc.stderr)
    return {
        "status": "ok" if proc.returncode == 0 else "fail",
        "command": shlex.join(cmd),
        "returncode": proc.returncode,
        "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
        "errors": errors,
    }


def _run_tsc_internal(workdir: str) -> Dict[str, Any]:
    """Internal tsc runner."""
    if not shutil.which("tsc") and not shutil.which("npx"):
        return {"status": "skipped", "errors": []}
    cmd = (
        ["npx", "--no-install", "tsc", "--noEmit"]
        if shutil.which("npx")
        else ["tsc", "--noEmit"]
    )
    proc = _run_subprocess(
        cmd, cwd=workdir, capture_output=True, text=True, check=False, timeout=120
    )
    if program_not_visible(proc):
        return {"status": "skipped", "errors": []}
    errors = _parse_tsc_output(proc.stdout + proc.stderr)
    return {
        "status": "ok" if proc.returncode == 0 else "fail",
        "command": shlex.join(cmd),
        "returncode": proc.returncode,
        "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
        "errors": errors,
    }


def _run_clippy(workdir: str) -> Dict[str, Any]:
    """Internal cargo clippy runner."""
    proc = _run_subprocess(
        ["cargo", "clippy", "--message-format=json", "--", "-D", "warnings"],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    errors = []
    for line in proc.stdout.splitlines():
        try:
            import json as _json

            msg = _json.loads(line)
            if msg.get("reason") == "compiler-message" and msg.get("message"):
                diag = msg["message"]
                spans = diag.get("spans", [])
                span = spans[0] if spans else {}
                errors.append(
                    {
                        "file": span.get("file_name", ""),
                        "line": span.get("line_start", 0),
                        "severity": "error"
                        if diag.get("level") == "error"
                        else "warning",
                        "message": diag.get("message", ""),
                        "code": diag.get("code", {}).get("code", ""),
                    }
                )
        except Exception:
            continue
    return {
        "status": "ok" if proc.returncode == 0 else "fail",
        "command": "cargo clippy --message-format=json",
        "returncode": proc.returncode,
        "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
        "errors": errors,
    }


def _run_go_vet(workdir: str) -> Dict[str, Any]:
    """Internal go vet runner."""
    proc = _run_subprocess(
        ["go", "vet", "./..."],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    errors = []
    for line in proc.stderr.splitlines():
        if ":" in line:
            parts = line.split(":", 3)
            try:
                ln = int(parts[1])
                errors.append(
                    {
                        "file": parts[0],
                        "line": ln,
                        "severity": "error",
                        "message": parts[3].strip(),
                    }
                )
            except (ValueError, IndexError):
                errors.append(
                    {
                        "file": "",
                        "line": 0,
                        "severity": "error",
                        "message": line.strip(),
                    }
                )
    return {
        "status": "ok" if proc.returncode == 0 else "fail",
        "command": shlex.join(["go", "vet", "./..."]),
        "returncode": proc.returncode,
        "sandbox_enforced": getattr(proc, "sandbox_enforced", False) is True,
        "errors": errors,
    }


def _parse_ruff_output(output: str) -> List[Dict[str, Any]]:
    """Parse ruff output into structured errors."""
    errors = []

    # Pattern: "file.py:10:5: E401 ... (message)"
    pattern = r"(.+?):(\d+):(\d+): (\w+) (.+)"

    for line in output.split("\n"):
        match = re.match(pattern, line)
        if match:
            file_path, line_num, col, code, message = match.groups()
            severity = "error" if code.startswith("E") else "warning"
            errors.append(
                {
                    "file": file_path,
                    "line": int(line_num),
                    "column": int(col),
                    "code": code,
                    "message": message,
                    "severity": severity,
                }
            )

    return errors


def syntax_check(workdir: str, timeout_secs: float = 30.0) -> Dict[str, Any]:
    """Multi-language syntax check.

    Checks Python (py_compile), JS (node --check), Go (go build -o /dev/null),
    Rust (rustc --emit=metadata).

    Returns:
    - status: ok | fail | error | partial
    - checked_files: number of files checked
    - syntax_errors: list of {file, line, error, language} dicts
    - languages_checked: list of languages checked
    """
    import py_compile

    out: Dict[str, Any] = {
        "checked_files": 0,
        "syntax_errors": [],
        "languages_checked": [],
    }
    deadline = time.monotonic() + timeout_secs
    try:
        workdir = _safe_resolve_workdir(workdir)
        for root, dirs, files in os.walk(workdir):
            if time.monotonic() > deadline:
                out["status"] = "partial"
                out["error_count"] = len(out["syntax_errors"])
                out["warning"] = f"syntax_check timed out after {timeout_secs}s"
                return out

            dirs[:] = [
                d
                for d in dirs
                if d
                not in [
                    ".git",
                    "__pycache__",
                    "node_modules",
                    ".venv",
                    "venv",
                    "target",
                    "dist",
                    "build",
                ]
            ]

            for f in files:
                if time.monotonic() > deadline:
                    break
                path = os.path.join(root, f)
                if Path(path).is_symlink():
                    continue
                ext = Path(f).suffix.lower()

                if ext == ".py":
                    try:
                        py_compile.compile(path, doraise=True)
                        out["checked_files"] += 1
                        if "python" not in out["languages_checked"]:
                            out["languages_checked"].append("python")
                    except Exception as e:
                        line_match = re.search(r"line (\d+)", str(e))
                        line_num = int(line_match.group(1)) if line_match else None
                        out["syntax_errors"].append(
                            {
                                "file": path,
                                "line": line_num,
                                "error": str(e),
                                "language": "python",
                            }
                        )

                elif ext in (".js", ".mjs", ".cjs", ".jsx"):
                    try:
                        result = _run_subprocess(
                            ["node", "--check", "--", path],
                            cwd=Path(path).parent,
                            capture_output=True,
                            text=True,
                            timeout=10,
                        )
                        if result.returncode != 0:
                            out["syntax_errors"].append(
                                {
                                    "file": path,
                                    "line": None,
                                    "error": result.stderr.strip(),
                                    "language": "javascript",
                                }
                            )
                        out["checked_files"] += 1
                        if "javascript" not in out["languages_checked"]:
                            out["languages_checked"].append("javascript")
                    except FileNotFoundError:
                        pass
                    except Exception:
                        pass

                elif ext == ".go":
                    try:
                        result = _run_subprocess(
                            ["go", "build", "-o", os.devnull, path],
                            capture_output=True,
                            text=True,
                            timeout=15,
                            cwd=workdir,
                        )
                        if result.returncode != 0:
                            for line in result.stderr.splitlines():
                                if ":" in line:
                                    out["syntax_errors"].append(
                                        {
                                            "file": path,
                                            "line": None,
                                            "error": line.strip(),
                                            "language": "go",
                                        }
                                    )
                        out["checked_files"] += 1
                        if "go" not in out["languages_checked"]:
                            out["languages_checked"].append("go")
                    except FileNotFoundError:
                        pass
                    except Exception:
                        pass

                elif ext == ".rs" and not f.startswith("@"):
                    try:
                        result = _run_subprocess(
                            ["rustc", "--edition=2021", "--emit=metadata", "--", path, "-o", os.devnull],
                            cwd=Path(path).parent,
                            capture_output=True,
                            text=True,
                            timeout=15,
                        )
                        if result.returncode != 0:
                            for line in result.stderr.splitlines():
                                if "error" in line.lower():
                                    out["syntax_errors"].append(
                                        {
                                            "file": path,
                                            "line": None,
                                            "error": line.strip(),
                                            "language": "rust",
                                        }
                                    )
                        out["checked_files"] += 1
                        if "rust" not in out["languages_checked"]:
                            out["languages_checked"].append("rust")
                    except FileNotFoundError:
                        pass
                    except Exception:
                        pass

        out["status"] = "ok" if not out["syntax_errors"] else "fail"
        out["error_count"] = len(out["syntax_errors"])
        return out
    except Exception as e:
        return {"status": "error", "error": str(e)}

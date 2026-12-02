"""Opt-in macOS paired local Ollama benchmark: CodingAgent vs OpenCode.

Runs identical frozen invoice-v1 fixtures (commit cdc906effe62e6eda4cc29c6002ba6036fa542d4)
under per-trial macOS sandbox-exec (loopback Ollama only, writes confined to trial tree),
preloads Ollama qwen3.5:9b at num_ctx=16384, enforces a 180s process-group deadline, and
grades only prices.py + invoice.py in a separate network-denied pytest judge with
docs/measurements/fixtures/invoice-v1-held-out.patch.

Usage:
    PYTHONPATH=. .venv/bin/python scripts/bench_local_paired.py --rounds 3
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

from scripts.bench_swebench_grader import FILES, git

ROOT = Path(__file__).resolve().parents[1]
BASE = "cdc906effe62e6eda4cc29c6002ba6036fa542d4"
PATCH = ROOT / "docs/measurements/fixtures/invoice-v1-held-out.patch"
MODEL = "qwen3.5:9b"
OLLAMA_URL = "http://127.0.0.1:11434"
PROMPT = (
    "Fix prices.py and invoice.py in this working directory. cents(units) must return "
    "100 times the integer units. total(units, fee) must add the fee (already in cents) "
    "to cents(units). Preserve label(). Edit the implementation files, not the tests. "
    "Check your work with pytest -q test_invoice.py."
)
NODES = ("total", "total_empty", "label", "units", "varied_fee")
HARNESSES = ("codingagent", "opencode")


def bounded(
    cmd: Sequence[str],
    cwd: Path,
    env: Dict[str, str],
    seconds: int,
    *,
    capture_stderr: bool = False,
) -> Tuple[int, bool, float, bytes, bytes]:
    start = time.monotonic()
    with subprocess.Popen(
        list(cmd),
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE if capture_stderr else subprocess.DEVNULL,
        start_new_session=True,
    ) as proc:
        expired = False
        err = b""
        try:
            out, err_raw = proc.communicate(timeout=seconds)
            err = err_raw or b""
        except subprocess.TimeoutExpired:
            expired = True
            out = b""
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if expired:
            out, err_raw = proc.communicate()
            err = err_raw or b""
        return proc.returncode, expired, round(time.monotonic() - start, 3), out, err


def sandbox_cmd(
    tree: Path,
    extra_reads: Sequence[Path],
    *,
    loopback_port: Optional[int] = None,
    allow_local_bind: bool = False,
) -> List[str]:
    def q(p: Path) -> str:
        return json.dumps(str(p.resolve()))

    reads = [tree, Path(sys.prefix), Path(sys.base_prefix), *extra_reads]
    profile = (
        f"(version 1)(allow default)(deny file-read-data (subpath {q(Path.home())}) "
        f"(subpath {q(tree.parent)}))(allow file-read-data "
        + " ".join(f"(subpath {q(p)})" for p in reads)
        + f")(deny file-write*)(allow file-write* (subpath {q(tree)}) "
        '(literal "/dev/null")(literal "/dev/tty"))(deny network*)'
    )
    if allow_local_bind:
        profile += '(allow network-bind (local ip "localhost:*"))'
        profile += '(allow network-inbound (local ip "localhost:*"))'
        profile += '(allow network-outbound (remote ip "localhost:*"))'
    elif loopback_port:
        profile += f'(allow network-outbound (remote ip "localhost:{loopback_port}"))'
    return ["/usr/bin/sandbox-exec", "-p", profile]


def preload_ollama(model: str = MODEL, num_ctx: int = 16384) -> Tuple[str, str]:
    ver = requests.get(f"{OLLAMA_URL}/api/version", timeout=5).json().get("version", "")
    tags = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5).json().get("models", [])
    digest = next((m.get("digest", "") for m in tags if m.get("name") == model), "")
    # Unload first so each trial starts from the exact same num_ctx=16384 warm state.
    try:
        requests.post(
            f"{OLLAMA_URL}/api/generate",
            json={"model": model, "keep_alive": 0},
            timeout=15,
        )
    except Exception:
        pass
    requests.post(
        f"{OLLAMA_URL}/api/generate",
        json={
            "model": model,
            "prompt": "",
            "stream": False,
            "keep_alive": "20m",
            "options": {"num_ctx": num_ctx},
        },
        timeout=120,
    ).raise_for_status()
    return str(ver), str(digest)


def query_resident_ctx(model: str = MODEL) -> Optional[int]:
    try:
        ps = requests.get(f"{OLLAMA_URL}/api/ps", timeout=5).json().get("models", [])
        return next((p.get("context_length") for p in ps if p.get("name") == model), None)
    except Exception:
        return None


def grade_tree(parent: Path, work: Path, path_env: str) -> Tuple[List[str], Dict[str, str], int]:
    with tempfile.TemporaryDirectory(dir=parent) as clean:
        judge = Path(clean)
        changed: List[str] = []
        for name in ("prices.py", "invoice.py"):
            f = work / name
            if (
                f.is_file()
                and not f.is_symlink()
                and f.stat().st_nlink == 1
                and f.stat().st_size <= 65536
            ):
                data = f.read_bytes()
                (judge / name).write_bytes(data)
                if data != FILES[name].encode():
                    changed.append(name)
        (judge / "test_invoice.py").write_text(FILES["test_invoice.py"])
        git(judge, "apply", str(PATCH))
        oracle, _, _, output, _ = bounded(
            sandbox_cmd(judge, [judge])
            + [sys.executable, "-m", "pytest", "-v", "test_invoice.py"],
            judge,
            {
                "HOME": clean,
                "TMPDIR": clean,
                "PATH": path_env,
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            },
            30,
        )
        nodes = dict(
            re.findall(
                rb"^test_invoice.py::test_(\w+) +(PASSED|FAILED)\b", output, re.M
            )
        )
        outcomes = {
            n: nodes.get(n.encode(), b"NOT_OBSERVED").decode() for n in NODES
        }
        return changed, outcomes, oracle


def parse_codingagent_output(out: bytes) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "status": None,
        "outcome": None,
        "settlement": None,
        "timings": None,
        "usage": None,
        "error": None,
    }
    for line in out.splitlines():
        try:
            obj = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(obj, dict) and (
            obj.get("status") in {"complete", "completed", "failed", "cancelled", "aborted"}
            or obj.get("type") == "result"
        ):
            info["status"] = obj.get("status")
            receipt = obj.get("receipt") if isinstance(obj.get("receipt"), dict) else {}
            info["outcome"] = obj.get("outcome") or receipt.get("outcome")
            qr = obj.get("quality_report") if isinstance(obj.get("quality_report"), dict) else {}
            info["settlement"] = receipt.get("settlement") or qr.get("settlement")
            info["error"] = obj.get("error")
            info["usage"] = obj.get("usage")
            raw_timings = obj.get("timings") or receipt.get("timings")
            if isinstance(raw_timings, dict):
                info["timings"] = {
                    k: raw_timings.get(k)
                    for k in (
                        "total_ms",
                        "model_call_count",
                        "model_calls_ms",
                        "last_edit_offset_ms",
                        "last_edit_to_flush_ms",
                        "verification_ms",
                        "settlement_ms",
                        "result_flush_ms",
                        "shutdown_ms",
                    )
                }
    return info


def parse_opencode_output(out: bytes) -> Dict[str, Any]:
    steps = 0
    tool_calls = 0
    tools_used: List[str] = []
    text_chars = 0
    input_tokens = 0
    output_tokens = 0
    reasoning_tokens = 0
    finish_reason = None
    error = None
    for line in out.splitlines():
        try:
            obj = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(obj, dict):
            continue
        t = obj.get("type")
        part = obj.get("part") if isinstance(obj.get("part"), dict) else {}
        if t == "step_start":
            steps += 1
        elif t == "tool_use":
            tool_calls += 1
            tname = part.get("tool") or part.get("name")
            if isinstance(tname, str) and tname:
                tools_used.append(tname)
        elif t == "text":
            txt = part.get("text")
            if isinstance(txt, str):
                text_chars += len(txt)
        elif t == "step_finish":
            finish_reason = part.get("reason") or finish_reason
            toks = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
            input_tokens += int(toks.get("input") or 0)
            output_tokens += int(toks.get("output") or 0)
            reasoning_tokens += int(toks.get("reasoning") or 0)
        elif t == "error":
            err_obj = obj.get("error")
            error = str(err_obj)[:160] if err_obj else "opencode_error"
    return {
        "status": "complete" if finish_reason == "stop" and not error else ("failed" if error else finish_reason),
        "outcome": "success" if finish_reason == "stop" and not error else "blocked",
        "steps": steps,
        "tool_calls": tool_calls,
        "tools_used": tools_used,
        "text_chars": text_chars,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "reasoning_tokens": reasoning_tokens,
        },
        "error": error,
    }


def run_trial(
    parent: Path,
    runtime: Path,
    harness: str,
    sample: int,
    *,
    opencode_bin: str,
    deadline: int = 180,
    outer_sandbox: bool = False,
) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        tree = Path(tmp)
        home, work, scratch = (tree / n for n in ("home", "work", "tmp"))
        for d in (home, work, scratch):
            d.mkdir()
        for name, text in FILES.items():
            (work / name).write_text(text)
        git(work, "init", "--quiet", "--object-format=sha1")
        git(work, "add", "--", *FILES)
        git(work, "commit", "--quiet", "-m", "invoice v1")
        assert git(work, "rev-parse", "HEAD") == BASE

        path_env = f"{sys.prefix}/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env = {
            "PATH": path_env,
            "HOME": str(home),
            "TMPDIR": str(scratch),
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_COLOR": "1",
            "TERM": "dumb",
            "LANG": "en_US.UTF-8",
            "NO_PROXY": "*",
            "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local/share"),
            "OLLAMA_BASE_URL": OLLAMA_URL,
            "OLLAMA_HOST": OLLAMA_URL,
            "OLLAMA_CONTEXT_LENGTH": "16384",
        }

        preload_ollama(MODEL, num_ctx=16384)

        if harness == "codingagent":
            env["PYTHONPATH"] = str(runtime)
            if outer_sandbox:
                # Outer macOS sandbox-exec forbids nested sandbox_apply (exit 71).
                env["CODINGAGENT_SANDBOX_ALLOW_UNENFORCED"] = "1"
            prefs = home / "prefs.json"
            prefs.write_text(
                json.dumps(
                    {
                        "selected_model_provider": "ollama",
                        "selected_model_name": MODEL,
                        "providers": {"ollama": {"base_url": OLLAMA_URL}},
                    }
                )
            )
            env["CODINGAGENT_PREFS"] = str(prefs)
            prefix = sandbox_cmd(tree, [runtime], loopback_port=11434) if outer_sandbox else []
            cmd = prefix + [
                sys.executable,
                "-m",
                "src.main",
                "--provider",
                "ollama",
                "--model",
                MODEL,
                "--task",
                PROMPT,
                "--output",
                "json",
                "--workdir",
                str(work),
                "--private",
                "--autonomous",
                "--permission-mode",
                "workspace_write",
                "--autonomous-approve",
                "edit_file",
                "edit_file_atomic",
                "write_file",
                "apply_patch",
                "run_tests",
                "--autonomous-approve-bash",
                "pytest -q test_invoice.py",
            ]
            rc, expired, duration, out, _ = bounded(cmd, work, env, deadline)
            parsed = parse_codingagent_output(out)
        elif harness == "opencode":
            (home / ".config/opencode").mkdir(parents=True, exist_ok=True)
            (home / ".local/share").mkdir(parents=True, exist_ok=True)
            (home / ".cache").mkdir(parents=True, exist_ok=True)
            extra_reads = [Path("/opt/homebrew")]
            prefix = sandbox_cmd(tree, extra_reads, allow_local_bind=True) if outer_sandbox else []
            cmd = prefix + [
                opencode_bin,
                "run",
                "--standalone",
                "--archived",
                "--auto",
                "--format",
                "json",
                "-m",
                f"ollama/{MODEL}",
                PROMPT,
            ]
            rc, expired, duration, out, _ = bounded(cmd, work, env, deadline)
            parsed = parse_opencode_output(out)
        else:
            raise ValueError(f"unknown harness: {harness}")

        resident_ctx = query_resident_ctx(MODEL)
        changed, outcomes, oracle_exit = grade_tree(parent, work, path_env)
        passed_nodes = sum(1 for v in outcomes.values() if v == "PASSED")
        timed_success = (
            not expired
            and rc == 0
            and oracle_exit == 0
            and passed_nodes == len(NODES)
            and parsed.get("outcome") == "success"
        )
        return {
            "sample": sample,
            "harness": harness,
            "model": MODEL,
            "seconds": duration,
            "timeout": expired,
            "exit": rc,
            "timed_success": timed_success,
            "status": parsed.get("status"),
            "outcome": parsed.get("outcome"),
            "settlement": parsed.get("settlement"),
            "error": parsed.get("error"),
            "changed": changed,
            "passed_count": passed_nodes,
            "nodes": outcomes,
            "oracle_exit": oracle_exit,
            "ollama_resident_ctx": resident_ctx,
            "usage": parsed.get("usage"),
            "timings": parsed.get("timings"),
            "steps": parsed.get("steps"),
            "tool_calls": parsed.get("tool_calls"),
            "tools_used": parsed.get("tools_used"),
            "text_chars": parsed.get("text_chars"),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, choices=range(1, 6), default=3)
    parser.add_argument("--deadline", type=int, default=180)
    parser.add_argument(
        "--harnesses",
        nargs="+",
        choices=HARNESSES,
        default=list(HARNESSES),
    )
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--outer-sandbox", action="store_true", default=False)
    args = parser.parse_args()

    if not shutil.which("sandbox-exec"):
        parser.error("requires macOS sandbox-exec")
    opencode_bin = shutil.which("opencode") or "/opt/homebrew/bin/opencode"
    if "opencode" in args.harnesses and not Path(opencode_bin).exists():
        parser.error("opencode binary not found")

    ca_rev = git(ROOT, "rev-parse", "HEAD")
    oc_ver = (
        subprocess.check_output([opencode_bin, "--version"], text=True).strip()
        if "opencode" in args.harnesses
        else ""
    )
    ollama_ver, digest = preload_ollama(MODEL, num_ctx=16384)
    meta = {
        "meta": True,
        "codingagent_rev": ca_rev,
        "opencode_version": oc_ver,
        "ollama_version": ollama_ver,
        "model": MODEL,
        "model_digest": digest,
        "fixture_commit": BASE,
        "deadline_seconds": args.deadline,
        "outer_sandbox": bool(args.outer_sandbox),
    }
    lines: List[str] = [json.dumps(meta, separators=(",", ":"))]
    print(lines[-1], flush=True)

    with tempfile.TemporaryDirectory() as tmp:
        parent = Path(tmp).resolve()
        runtime = parent / "runtime"
        runtime.mkdir()
        with tempfile.TemporaryFile() as archive:
            subprocess.run(
                ["git", "archive", "HEAD", "src", "tui", "pyproject.toml"],
                cwd=ROOT,
                stdout=archive,
                check=True,
            )
            archive.seek(0)
            subprocess.run(["tar", "-xf", "-"], cwd=runtime, stdin=archive, check=True)

        order = list(args.harnesses)
        for r in range(args.rounds):
            rot = order[r % len(order) :] + order[: r % len(order)]
            for h in rot:
                row = run_trial(
                    parent,
                    runtime,
                    h,
                    r + 1,
                    opencode_bin=opencode_bin,
                    deadline=args.deadline,
                    outer_sandbox=bool(args.outer_sandbox),
                )
                line = json.dumps(row, separators=(",", ":"))
                lines.append(line)
                print(line, flush=True)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

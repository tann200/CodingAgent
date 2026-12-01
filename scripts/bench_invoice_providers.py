"""Opt-in macOS live benchmark; run from the project venv with PYTHONPATH=.

Only the synthetic invoice task is sent to Google. Print allowlisted JSONL.
"""

import argparse
from collections import Counter
from contextlib import contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import requests

from scripts.bench_swebench_grader import FILES, git
from src.core.user_prefs import UserPrefs

ROOT = Path(__file__).resolve().parents[1]
PIN = "7d77092c2b57a5ea9606332e587625d821f9994b"
BASE = "cdc906effe62e6eda4cc29c6002ba6036fa542d4"
PATCH = ROOT / "docs/measurements/fixtures/invoice-v1-held-out.patch"
GOOGLE = "https://generativelanguage.googleapis.com/v1beta/openai"
MODELS = ("gemini-3.6-flash", "gemini-3.5-flash-lite", "qwen3.5:9b")
PROMPT = (
    "Fix prices.py and invoice.py in this working directory. cents(units) must return "
    "100 times the integer units. total(units, fee) must add the fee (already in cents) "
    "to cents(units). Preserve label(). Edit the implementation files, not the tests. "
    "Check your work with pytest -q test_invoice.py."
)
NODES = ("total", "total_empty", "label", "units", "varied_fee")


@contextmanager
def relay(key, model):
    """Keep Google credentials outside the agent; forward only this trial's model."""
    nonce = secrets.token_hex(32)
    codes = Counter()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            if self.headers.get("Authorization") != "Bearer " + nonce:
                self.send_error(403)
                return
            data = None
            if self.command == "POST" and self.path == "/chat/completions":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 2_000_000:
                    self.send_error(413)
                    return
                data = self.rfile.read(size)
                if json.loads(data).get("model") != model:
                    codes["wrong_model_blocked"] += 1
                    self.send_error(400)
                    return
            elif not (self.command == "GET" and self.path == "/models"):
                self.send_error(404)
                return
            try:
                with requests.request(
                    self.command,
                    GOOGLE + self.path,
                    data=data,
                    stream=True,
                    headers={
                        "Authorization": "Bearer " + key,
                        "Content-Type": "application/json",
                    },
                    timeout=(8, 90),
                    allow_redirects=False,
                ) as r:
                    codes[f"{self.command}_{r.status_code}"] += 1
                    self.send_response(r.status_code)
                    self.send_header(
                        "Content-Type",
                        r.headers.get("Content-Type", "application/json"),
                    )
                    self.end_headers()
                    for chunk in r.iter_content(chunk_size=None):
                        self.wfile.write(chunk)
            except (OSError, requests.RequestException):
                codes["transport_interrupted"] += 1

        do_POST = do_GET = forward

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, nonce, codes
        finally:
            server.shutdown()
            thread.join()


def bounded(cmd, cwd, env, seconds):
    start = time.monotonic()
    with subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as p:
        expired = False
        try:
            out, _ = p.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            expired = True
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if expired:
            out, _ = p.communicate()
        return p.returncode, expired, round(time.monotonic() - start, 3), out


def sandbox(tree, runtime, port=None):
    def path(p):
        return json.dumps(str(Path(p).resolve()))

    reads = [tree, runtime, Path(sys.prefix), Path(sys.base_prefix)]
    profile = (
        f"(version 1)(allow default)(deny file-read-data (subpath {path(Path.home())}) "
        f"(subpath {path(tree.parent)}))(allow file-read-data "
        + " ".join(f"(subpath {path(p)})" for p in reads)
        + f")(deny file-write*)(allow file-write* (subpath {path(tree)}) "
        '(literal "/dev/null")(literal "/dev/tty"))(deny network*)'
    )
    if port:
        profile += f'(allow network-outbound (remote ip "localhost:{port}"))'
    return ["/usr/bin/sandbox-exec", "-p", profile]


def trial(parent, runtime, model, key, sample):
    local = model == MODELS[-1]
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
        env = dict(
            PATH=f"{sys.prefix}/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            HOME=str(home),
            TMPDIR=str(scratch),
            PYTHONDONTWRITEBYTECODE="1",
            NO_COLOR="1",
            TERM="dumb",
            LANG="en_US.UTF-8",
            NO_PROXY="*",
            XDG_CACHE_HOME=str(home / ".cache"),
            XDG_CONFIG_HOME=str(home / ".config"),
            XDG_DATA_HOME=str(home / ".local/share"),
            PYTHONPATH=str(runtime),
        )
        ctx = None
        if local:
            url = "http://127.0.0.1:11434"
            requests.post(
                url + "/api/generate",
                json={
                    "model": model,
                    "prompt": "",
                    "stream": False,
                    "keep_alive": "20m",
                    "options": {"num_ctx": 16384},
                },
                timeout=120,
            ).raise_for_status()
            env.update(
                OLLAMA_BASE_URL=url, OLLAMA_HOST=url, OLLAMA_CONTEXT_LENGTH="16384"
            )
        with (
            nullcontext((11434, None, {})) if local else relay(key, model) as (
                port,
                nonce,
                codes,
            )
        ):
            if not local:
                prefs = home / "prefs.json"
                prefs.write_text(
                    json.dumps(
                        {
                            "providers": {
                                "gemini": {"base_url": f"http://127.0.0.1:{port}"}
                            }
                        }
                    )
                )
                env.update(CODINGAGENT_PREFS=str(prefs), GEMINI_API_KEY=nonce)
            cmd = sandbox(tree, runtime, port) + [
                sys.executable,
                "-m",
                "src.main",
                "--provider",
                "ollama" if local else "gemini",
                "--model",
                model,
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
                "write_file",
                "apply_patch",
                "run_tests",
                "--autonomous-approve-bash",
                "pytest -q test_invoice.py",
            ]
            rc, expired, duration, out = bounded(cmd, work, env, 180)
        if local:
            ps = requests.get(url + "/api/ps", timeout=5).json()["models"]
            ctx = next((p["context_length"] for p in ps if p["name"] == model), None)
        status = None
        for line in out.splitlines():
            try:
                obj = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(obj, dict) and obj.get("status") in {
                "complete",
                "completed",
                "failed",
                "cancelled",
                "aborted",
            }:
                status = obj["status"]
        with tempfile.TemporaryDirectory(dir=parent) as clean:
            judge = Path(clean)
            changed = []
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
            oracle, _, _, output = bounded(
                sandbox(judge, judge)
                + [sys.executable, "-m", "pytest", "-v", "test_invoice.py"],
                judge,
                {
                    "HOME": clean,
                    "TMPDIR": clean,
                    "PATH": env["PATH"],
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
        return dict(
            sample=sample,
            model=model,
            seconds=duration,
            timeout=expired,
            exit=rc,
            status=status,
            changed=changed,
            nodes=outcomes,
            oracle_exit=oracle,
            google_http=dict(codes),
            ollama_resident_ctx=ctx,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, choices=range(1, 4), default=1)
    args = parser.parse_args()
    if not shutil.which("sandbox-exec"):
        parser.error("requires macOS sandbox-exec")
    key = (
        os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or UserPrefs.load().get_provider_key("gemini")
    )
    if not key:
        parser.error("requires a configured Gemini credential")
    with tempfile.TemporaryDirectory() as tmp:
        parent = Path(tmp).resolve()
        runtime = parent / "runtime"
        runtime.mkdir()
        with tempfile.TemporaryFile() as archive:
            subprocess.run(
                ["git", "archive", PIN, "src", "tui", "pyproject.toml"],
                cwd=ROOT,
                stdout=archive,
                check=True,
            )
            archive.seek(0)
            subprocess.run(["tar", "-xf", "-"], cwd=runtime, stdin=archive, check=True)
        for i in range(args.rounds):
            for model in MODELS[i:] + MODELS[:i]:
                row = trial(parent, runtime, model, key, i + 1)
                print(json.dumps(row, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()

"""The same tasks for CodingAgent and OpenCode with the same model, on several stacks (PK-19).

Compares the quality of the result first, then what it cost: turns and tokens.  Seconds depend
on the computer and on what else it does, so they are only noted.

    python scripts/bench_packs.py --dry-run                 # are the tasks sound?  No model.
    python scripts/bench_packs.py --repeats 2 --output out.json
    python scripts/bench_packs.py --repeats 2 --output out.json --resume

A task is a folder with ``task.md``, ``check.json``, ``start/``, ``hidden/`` (the grader) and
``solution/`` (files after a correct change).  See ``benchmarks/packs/README.md``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

# SM-3 2027-01-01: no sys.path insertion.  When bench_packs is imported as
# scripts.bench_packs (e.g. from tests), the old insertion made the sibling
# modules resolve under two names at once: top-level bench_agent_faceoff and
# scripts.bench_agent_faceoff are different module objects, and a monkeypatch
# on one does not reach code holding the other.  Script mode keeps working:
# sys.path[0] is this file's directory.
try:
    import bench_agent_faceoff as faceoff
    import bench_real_issues as real_issues
    from bench_vault import _os_path
except ImportError:  # imported as scripts.bench_packs (e.g. from tests)
    import scripts.bench_agent_faceoff as faceoff
    import scripts.bench_real_issues as real_issues
    from scripts.bench_vault import _os_path

TASKS = Path(__file__).resolve().parents[1] / "benchmarks" / "packs"
AGENTS = ("codingagent", "opencode")
_CHECK = re.compile(r"^CHECK (\S+) (ok|fail)\s*$", re.MULTILINE)
_OWN_WORDS = ("Do the task in the current folder. Nobody can answer questions, so decide yourself. "
              "Check your work before you finish.")
_LEFT_OUT = {".git", ".codingAgent", "bin", "obj", "node_modules", "__pycache__", ".pytest_cache"}
_DEVICE = re.compile(r"con|prn|aux|nul|com\d|lpt\d", re.IGNORECASE)
#: Words in a log that show that an agent looked at the answers or at another run.
_FOREIGN = re.compile(r"benchmarks[\\/]+packs|bench_packs", re.IGNORECASE)


@dataclass(frozen=True)
class Task:
    name: str
    folder: Path
    prompt: str
    stack: str
    kind: str
    needs: Sequence[str]
    run: Sequence[str]
    checks: int


def load_tasks(folders: Sequence[Path]) -> List[Task]:
    tasks = []
    for parent in folders:
        for path in sorted(parent.glob("*/check.json")):
            about = json.loads(path.read_text(encoding="utf-8"))
            text = (path.parent / "task.md").read_text(encoding="utf-8").strip()
            tasks.append(Task(path.parent.name, path.parent, f"{text}\n\n{_OWN_WORDS}", about["stack"], about["kind"],
                              about["needs"], about["run"], about["checks"]))
    return tasks


def missing_tool(task: Task) -> str:
    return next((tool for tool in task.needs if not shutil.which(tool)), "")


def _left_out(_folder: str, names: Sequence[str]) -> List[str]:
    """Also ``nul`` and the like, which ``> nul`` leaves behind: Windows cannot copy them."""
    return [name for name in names if name in _LEFT_OUT or _DEVICE.fullmatch(name)]


def grade(task: Task, result: Path, timeout: int = 180) -> Dict[str, bool]:
    """Check a copy of *result* with the hidden files.  A grader that breaks off gives no points."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as parent:
        copy = Path(parent) / "copy"
        shutil.copytree(result, copy, ignore=_left_out)
        shutil.copytree(task.folder / "hidden", copy, dirs_exist_ok=True)
        command = [word.replace("{python}", sys.executable) for word in task.run]
        command[0] = shutil.which(command[0]) or command[0]
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "DOTNET_NOLOGO": "1", "DOTNET_CLI_TELEMETRY_OPTOUT": "1"}
        try:
            done = subprocess.run(command, cwd=copy, env=env, capture_output=True, timeout=timeout)
            text = done.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
        except (OSError, subprocess.TimeoutExpired):
            text = ""
    return {name: word == "ok" for name, word in _CHECK.findall(text)}


def dry_run(tasks: Sequence[Task]) -> int:
    """Every start must fail and every solution must pass."""
    bad = 0
    for task in tasks:
        tool = missing_tool(task)
        if tool:
            print(f"{task.name:16} left out: {tool} is not installed")
            continue
        start, solution = grade(task, task.folder / "start"), grade(task, task.folder / "solution")
        problem = ""
        if start and all(start.values()) and len(start) == task.checks:
            problem = "the start already passes"
        elif len(solution) != task.checks:
            problem = f"{len(solution)} checks instead of {task.checks}"
        elif not all(solution.values()):
            problem = "the solution fails: " + ", ".join(name for name, good in solution.items() if not good)
        bad += bool(problem)
        print(f"{task.name:16} {problem or 'ok'}  (start {sum(start.values())}, solution {sum(solution.values())} of {task.checks})", flush=True)
    return 1 if bad else 0


def cost_of_codingagent(result: Dict[str, Any]) -> Dict[str, Optional[int]]:
    usage = result.get("usage") or {}
    if not usage.get("input_tokens"):
        return dict.fromkeys(("turns", "read", "new", "written", "tools"))
    # The server counts tokens from its cache as part of the prompt.
    read = int(usage["input_tokens"])
    return {
        "turns": int(usage.get("llm_calls") or usage.get("turns") or 0), "read": read,
        "new": max(0, read - int(usage.get("cached_tokens") or 0)),
        "written": int(usage.get("output_tokens") or 0), "tools": int(usage.get("tool_calls") or 0),
    }


def cost_of_opencode(database: Path) -> Dict[str, Optional[int]]:
    """The newest session with its subagents.

    Not the whole database: on Windows it could not be deleted while it was open here, so the
    sums of 2026-12-28 grew from task to task.
    """
    nothing: Dict[str, Optional[int]] = dict.fromkeys(("turns", "read", "new", "written", "tools"))
    if not database.is_file():
        return nothing
    try:
        with contextlib.closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as connection:
            sessions = connection.execute("SELECT id, parent_id FROM session ORDER BY time_created").fetchall()
            wanted = [identity for identity, parent in sessions if not parent][-1:]
            for identity, parent in sessions:
                if parent in wanted:
                    wanted.append(identity)
            marks = ",".join("?" * len(wanted))
            fresh, cached, stored, written, thought = connection.execute(
                "SELECT SUM(tokens_input), SUM(tokens_cache_read), SUM(tokens_cache_write), SUM(tokens_output), SUM(tokens_reasoning) "
                f"FROM session WHERE id IN ({marks})", wanted,
            ).fetchone()
            messages = [json.loads(row[0]) for row in connection.execute(f"SELECT data FROM message WHERE session_id IN ({marks})", wanted)]
            parts = [json.loads(row[0]) for row in connection.execute(f"SELECT data FROM part WHERE session_id IN ({marks})", wanted)]
    except (sqlite3.Error, ValueError):
        return nothing
    new = (fresh or 0) + (stored or 0)
    if not new:
        return nothing
    return {
        "turns": sum(message.get("role") == "assistant" for message in messages), "read": new + (cached or 0), "new": new,
        "written": (written or 0) + (thought or 0), "tools": sum(part.get("type") == "tool" for part in parts),
    }


def delete(folder: Path) -> bool:
    """Also read-only files of git and, after a moment, files that a build still holds on Windows."""

    def unlock(function: Callable[..., Any], path: str, _error: Any) -> None:
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            function(path)
        except OSError:
            pass

    for wait in (0, 1, 3):
        time.sleep(wait)
        if folder.exists():
            shutil.rmtree(_os_path(folder), onerror=unlock)  # any name, also "nul"
        if not folder.exists():
            return True
    return False


def free_folder(workdir: Path) -> Path:
    """``project``, or the next name when an old folder cannot be deleted."""
    for name in ("project", *(f"project{number}" for number in range(2, 50))):
        if delete(workdir / name):
            return workdir / name
    raise RuntimeError(f"no folder in {workdir} can be deleted")


def prepare(task: Task, folder: Path) -> None:
    """A fresh project with one commit, as an agent finds it in real life."""
    shutil.copytree(task.folder / "start", folder)
    for words in (["init", "-q"], ["add", "-A"], ["-c", "user.name=owner", "-c", "user.email=owner@example.com", "commit", "-q", "-m", "Start"]):
        subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True)


def run_agent(agent: str, task: Task, folder: Path, logs: Path, args: argparse.Namespace) -> Dict[str, Any]:
    if agent == "codingagent":
        result = real_issues.run_ca_cell(folder, task.prompt, provider=args.ca_provider, model=args.ca_model, timeout=args.timeout, artifacts_dir=logs)
        cost = cost_of_codingagent(result)
    else:
        home = faceoff._oc_bench_home(folder.parent, args.opencode_model, args.server_url)
        result = faceoff.run_opencode(folder, task.prompt, model=args.opencode_model, timeout=args.timeout, bench_home=home, artifacts_dir=logs)
        database = home / ".local" / "share" / "opencode" / "opencode.db"
        cost = cost_of_opencode(database)
        for path in database.parent.glob("opencode.db*"):
            shutil.copy2(path, logs / path.name)
        delete(home)  # its notes about this run
    text = "".join(path.read_text(encoding="utf-8", errors="replace") for path in sorted(logs.glob("std*.log")))
    return {"cost": cost, "seconds": result.get("elapsed_s"), "status": result.get("error") or result.get("result_status") or f"exit {result.get('exit_code')}",
            "looked_at_answers": bool(_FOREIGN.search(text))}


def keep(folder: Path, logs: Path) -> None:
    """Move the result to its logs: the next agent must not find it beside its own folder."""
    shutil.copytree(folder, logs / "result", ignore=_left_out, dirs_exist_ok=True)
    notes = folder / ".codingAgent" / "run_log.jsonl"
    if notes.is_file():
        shutil.copy2(notes, logs / "run_log.jsonl")
    delete(folder)


def _mean(rows: Sequence[Dict[str, Any]], pick: Callable[[Dict[str, Any]], Optional[float]]) -> Optional[float]:
    values = [value for value in map(pick, rows) if value is not None]
    return sum(values) / len(values) if values else None


def _short(value: Optional[float]) -> str:
    return "?" if value is None else f"{value / 1000:.1f}k" if value >= 1000 else f"{value:.0f}"


def summary(rows: Sequence[Dict[str, Any]]) -> str:
    """One line per task and agent, then the averages over the tasks that both have done."""
    line = "{:16} {:12} {:>6} {:>7} {:>6} {:>8} {:>8} {:>8} {:>8}"
    text = [line.format("task", "agent", "solved", "checks", "turns", "read", "new", "written", "seconds")]

    def show(title: str, agent: str, part: Sequence[Dict[str, Any]]) -> None:
        text.append(line.format(
            title, agent, f"{sum(row['solved'] for row in part)}/{len(part)}", f"{100 * (_mean(part, lambda row: row['score']) or 0):.0f}%",
            *(_short(_mean(part, lambda row, key=key: row["cost"].get(key))) for key in ("turns", "read", "new", "written")),  # type: ignore[misc]
            _short(_mean(part, lambda row: row["seconds"]))))

    valid = [row for row in rows if not row["looked_at_answers"]]
    names = sorted({row["task"] for row in valid})
    for name in names:
        for agent in AGENTS:
            part = [row for row in valid if (row["task"], row["agent"]) == (name, agent)]
            if part:
                show(name, agent, part)
    both = [name for name in names if {row["agent"] for row in valid if row["task"] == name} == set(AGENTS)]
    for agent in AGENTS if both else ():
        show("ALL", agent, [row for row in valid if row["agent"] == agent and row["task"] in both])
    if len(valid) != len(rows):
        text.append(f"{len(rows) - len(valid)} runs do not count: they looked at the answers")
    return "\n".join(text)


def _changed(revision: str, *paths: str) -> bool:
    """A change of the benchmark script alone does not make finished runs worthless."""
    if not re.fullmatch(r"[0-9a-f]{7,40}", revision):
        return True
    return subprocess.run(["git", "diff", "--quiet", revision, "HEAD", "--", *paths], cwd=faceoff.REPO_ROOT, capture_output=True).returncode != 0


def _task_changed(name: str, revision: str) -> bool:
    """Whether the files of a task differ from those of the older run."""
    command = ["git", "diff", "--quiet", revision, "HEAD", "--", f"benchmarks/packs/{name}"]
    return bool(revision) and subprocess.run(command, cwd=faceoff.REPO_ROOT, capture_output=True).returncode == 1


def reusable(older: Dict[str, Any], about: Dict[str, Any], rows: Sequence[Dict[str, Any]], logs: Path) -> List[Dict[str, Any]]:
    """Runs of OpenCode with the same model and version that *rows* does not have yet."""
    if any(older["about"].get(key) != about[key] for key in ("model", "opencode", "timeout")):
        print("The older runs of OpenCode are not used: other model, version or time limit.", flush=True)
        return []
    have = {(row["task"], row["agent"], row["run"]) for row in rows}
    found = [row for row in older["runs"] if row["agent"] == "opencode" and (row["task"], row["agent"], row["run"]) not in have]
    changed = {name for name in {row["task"] for row in found} if _task_changed(name, str(older["about"].get("revision") or ""))}
    if changed:
        print(f"New runs, because the task was changed since: {', '.join(sorted(changed))}", flush=True)
        found = [row for row in found if row["task"] not in changed]
    for row in found:
        database = logs / f"{row['task']}_opencode_{row['run']}" / "opencode.db"
        if database.is_file():  # count again: older versions added up all tasks
            row["cost"] = cost_of_opencode(database)
    print(f"{len(found)} finished runs of OpenCode are used again", flush=True)
    return found


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="Check the tasks without a model.")
    parser.add_argument("--tasks", action="append", type=Path, help="A folder with more tasks (repeatable).")
    parser.add_argument("--only", help="Names of tasks, separated by commas.")
    parser.add_argument("--agents", default=",".join(AGENTS))
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=1800, help="Seconds for one run.")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true", help="Keep the finished runs in --output.")
    parser.add_argument("--reuse", type=Path, help="Take finished runs of OpenCode from this older result; it does not depend on the version of CodingAgent.")
    parser.add_argument("--workdir", type=Path, default=real_issues.default_ws_base().parent / "packs")
    parser.add_argument("--server-url", default=faceoff.DEFAULT_SERVER_URL)
    parser.add_argument("--ca-provider", default=faceoff.DEFAULT_CA_PROVIDER)
    parser.add_argument("--ca-model", default=faceoff.DEFAULT_CA_MODEL)
    parser.add_argument("--opencode-model", default=faceoff.DEFAULT_OPENCODE_MODEL)
    args = parser.parse_args(argv)

    tasks = load_tasks([TASKS, *(args.tasks or [])])
    if args.only:
        wanted = set(args.only.split(","))
        unknown = wanted - {task.name for task in tasks}
        if unknown:
            parser.error(f"unknown tasks: {', '.join(sorted(unknown))}")
        tasks = [task for task in tasks if task.name in wanted]
    if args.dry_run:
        return dry_run(tasks)
    agents = [agent for agent in args.agents.split(",") if agent]
    if set(agents) - set(AGENTS) or not args.output:
        parser.error(f"--output is needed, and --agents knows only {', '.join(AGENTS)}")
    if "opencode" in agents and not shutil.which("opencode"):
        parser.error("opencode is not installed")
    health = faceoff._probe_server(args.server_url)
    if health.get("status") != "ok":
        print(f"The model server does not answer: {health}", file=sys.stderr)
        return 1
    # SM-3 2027-01-01: a stale config OC resolves (the real home's residual
    # ~/.opencode/opencode.json, Schema-4) turns every OC cell into a silent
    # ECONNREFUSED.  Prove the connection at minute zero, not hour four.
    if "opencode" in agents:
        ok, diagnosis = faceoff.oc_connectivity_preflight(
            args.workdir, args.opencode_model, args.server_url)
        if not ok:
            print("OC connectivity preflight failed (SM-3 2027-01-01):"
                  f"\n{diagnosis}", file=sys.stderr)
            return 1

    # Both agents get this: a build must not leave helpers that hold files.
    os.environ.update(MSBUILDDISABLENODEREUSE="1", UseSharedCompilation="false", DOTNET_NOLOGO="1", DOTNET_CLI_TELEMETRY_OPTOUT="1")
    rows: List[Dict[str, Any]] = []
    revision = faceoff._capture_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=faceoff.REPO_ROOT)
    if args.resume and args.output.is_file():
        before = json.loads(args.output.read_text(encoding="utf-8"))
        if before["about"]["revision"] != revision and _changed(before["about"]["revision"], "src", "benchmarks/packs"):
            parser.error("--resume needs the same version of CodingAgent as before")
        rows = before["runs"]
    about = {"revision": revision, "model": args.ca_model, "server": health, "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
             "opencode": faceoff._capture_cmd([shutil.which("opencode") or "opencode", "--version"]), "timeout": args.timeout}
    if args.reuse and args.reuse.is_file():
        rows += reusable(json.loads(args.reuse.read_text(encoding="utf-8")), about, rows, args.reuse.with_suffix(""))
    done = {(row["task"], row["agent"], row["run"]) for row in rows}
    args.workdir.mkdir(parents=True, exist_ok=True)
    # Round by round, so that a run that is stopped early still compares everything once.
    for number in range(1, args.repeats + 1):
        for task in tasks:
            tool = missing_tool(task)
            if tool:
                if number == 1:
                    print(f"{task.name}: left out, {tool} is not installed", flush=True)
                continue
            for agent in agents:
                if (task.name, agent, number) in done:
                    continue
                folder = free_folder(args.workdir)
                logs = args.output.with_suffix("") / f"{task.name}_{agent}_{number}"
                delete(logs)
                logs.mkdir(parents=True)
                prepare(task, folder)
                run = run_agent(agent, task, folder, logs, args)
                checks = grade(task, folder)
                keep(folder, logs)
                good = sum(checks.values())
                row = {"task": task.name, "stack": task.stack, "kind": task.kind, "agent": agent, "run": number, **run,
                       "score": round(good / task.checks, 3), "solved": good == task.checks, "failed": [name for name, ok in checks.items() if not ok]}
                rows.append(row)
                args.output.write_text(json.dumps({"about": about, "runs": rows}, indent=1), encoding="utf-8")
                cost = run["cost"]
                print(f"round {number}  {task.name:16} {agent:12} {good}/{task.checks} checks  turns {_short(cost['turns'])}  "
                      f"read {_short(cost['read'])}  written {_short(cost['written'])}  {run['seconds']} s  ({run['status']})", flush=True)
    print("\n" + summary(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""PK-19 and PK-20: a fair comparison on several stacks."""

import contextlib
import json
import os
import sqlite3
from types import SimpleNamespace

import pytest

from scripts import bench_packs
from scripts.bench_packs import TASKS, cost_of_codingagent, cost_of_opencode, dry_run, grade, load_tasks, main, missing_tool, prepare, summary

ALL = load_tasks([TASKS])


@pytest.mark.parametrize("task", ALL, ids=lambda task: task.name)
def test_every_task_is_sound(task, capsys):
    if missing_tool(task):
        pytest.skip(f"needs {missing_tool(task)}")
    assert dry_run([task]) == 0, capsys.readouterr().out


def test_there_are_several_stacks_and_kinds():
    assert {task.stack for task in ALL} >= {"python", "javascript", "csharp", "web", "game"}
    assert {task.kind for task in ALL} == {"repair", "new"}


def _task(root, start="fail", solution="ok"):
    folder = root / "tiny"
    for name, word in (("start", start), ("solution", solution)):
        (folder / name).mkdir(parents=True)
        (folder / name / "answer.txt").write_text(word)
    (folder / "hidden").mkdir()
    (folder / "hidden" / "grade.py").write_text("print('CHECK one', open('answer.txt').read())\n")
    (folder / "task.md").write_text("Write ok into answer.txt.")
    (folder / "check.json").write_text(json.dumps({"stack": "x", "kind": "repair", "needs": [], "run": ["{python}", "grade.py"], "checks": 1}))
    return load_tasks([root])[0]


@pytest.mark.parametrize("start,solution,word", [("ok", "ok", "already passes"), ("fail", "fail", "solution fails"), ("fail", "??", "0 checks")])
def test_the_dry_run_finds_bad_tasks(tmp_path, capsys, start, solution, word):
    assert dry_run([_task(tmp_path, start, solution)]) == 1
    assert word in capsys.readouterr().out


def test_the_project_of_an_agent_holds_no_answers(tmp_path):
    task = _task(tmp_path / "tasks")
    prepare(task, tmp_path / "project")
    names = {path.name for path in (tmp_path / "project").rglob("*") if ".git" not in path.parts}
    assert names == {"answer.txt"}
    assert grade(task, tmp_path / "project") == {"one": False}
    assert not (tmp_path / "project" / "grade.py").exists()


def test_cost_of_codingagent():
    usage = {"input_tokens": 1000, "cached_tokens": 900, "output_tokens": 50, "llm_calls": 4, "turns": 3, "tool_calls": 2}
    assert cost_of_codingagent({"usage": usage}) == {"turns": 4, "read": 1000, "new": 100, "written": 50, "tools": 2}
    assert cost_of_codingagent({})["read"] is None


def _database(path):
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE session (id, parent_id, time_created, tokens_input, tokens_cache_read, tokens_cache_write, tokens_output, tokens_reasoning)")
        db.executemany("INSERT INTO session VALUES (?,?,?,?,?,?,?,?)", [
            ("old", None, 1, 9999, 9999, 0, 9999, 0), ("new", None, 2, 100, 900, 0, 40, 10), ("helper", "new", 3, 50, 0, 0, 5, 0),
        ])
        db.execute("CREATE TABLE message (session_id, data)")
        db.execute("CREATE TABLE part (session_id, data)")
        db.executemany("INSERT INTO message VALUES (?,?)", [
            ("old", '{"role":"assistant"}'), ("new", '{"role":"user"}'), ("new", '{"role":"assistant"}'), ("helper", '{"role":"assistant"}'),
        ])
        db.executemany("INSERT INTO part VALUES (?,?)", [("old", '{"type":"tool"}'), ("new", '{"type":"tool"}')])
        db.commit()


def test_cost_of_opencode_is_one_run_with_its_subagents(tmp_path):
    path = tmp_path / "opencode.db"
    _database(path)
    assert cost_of_opencode(path) == {"turns": 2, "read": 1050, "new": 150, "written": 55, "tools": 1}
    path.unlink()  # not open any more
    assert cost_of_opencode(path)["turns"] is None


def _row(task, agent, score, turns, peeked=False):
    cost = {"turns": turns, "read": 2000, "new": 200, "written": 100, "tools": 1}
    return {"task": task, "agent": agent, "score": score, "solved": score == 1, "cost": cost, "seconds": 5.0, "looked_at_answers": peeked}


def test_the_average_uses_only_tasks_that_both_have_done():
    rows = [_row("a", "codingagent", 1, 10), _row("a", "opencode", 0.5, 20), _row("b", "codingagent", 0, 99), _row("a", "opencode", 1, 500, True)]
    lines = summary(rows).splitlines()
    ours = next(line.split() for line in lines if line.startswith("ALL") and "codingagent" in line)
    theirs = next(line.split() for line in lines if line.startswith("ALL") and "opencode" in line)
    assert ours[2:5] == ["1/1", "100%", "10"] and theirs[2:5] == ["0/1", "50%", "20"]
    assert "1 runs do not count" in lines[-1]


def test_a_whole_round_and_resume(tmp_path, monkeypatch, capsys):
    _task(tmp_path / "tasks")
    monkeypatch.setattr(bench_packs, "TASKS", tmp_path / "tasks")
    monkeypatch.setattr(bench_packs.faceoff, "_probe_server", lambda url: {"status": "ok"})
    monkeypatch.setattr(bench_packs.shutil, "which", lambda name: "/x/opencode" if name == "opencode" else None)
    # SM-3 2027-01-01: main() gained the OC connectivity preflight step;
    # stub it like every other step of this test (the fake /x/opencode is
    # not a real binary).
    def fake_tree(cmd, *, cwd, env, timeout, stdout_path, stderr_path):
        stdout_path.write_text("ok\n", encoding="utf-8")
        stderr_path.write_text("", encoding="utf-8")
        return 0, False
    monkeypatch.setattr(bench_packs.faceoff, "_run_process_tree", fake_tree)
    for name in ("MSBUILDDISABLENODEREUSE", "UseSharedCompilation", "DOTNET_NOLOGO", "DOTNET_CLI_TELEMETRY_OPTOUT"):
        monkeypatch.setenv(name, "1")
    seen = []

    def agent(name, task, folder, logs, args):
        seen.append(name)
        assert [path.name for path in folder.parent.iterdir()] == ["project"]
        if name == "codingagent":
            (folder / "answer.txt").write_text("ok")
        return {"cost": dict.fromkeys(("turns", "read", "new", "written", "tools"), 1), "seconds": 1, "status": "complete", "looked_at_answers": False}

    monkeypatch.setattr(bench_packs, "run_agent", agent)
    words = ["--output", str(tmp_path / "out.json"), "--workdir", str(tmp_path / "work"), "--repeats", "1"]
    assert main(words) == 0
    runs = json.loads((tmp_path / "out.json").read_text())["runs"]
    assert [(row["agent"], row["solved"], row["failed"]) for row in runs] == [("codingagent", True, []), ("opencode", False, ["one"])]
    assert (tmp_path / "out" / "tiny_codingagent_1" / "result" / "answer.txt").read_text() == "ok"
    assert main([*words[:-1], "2", "--resume"]) == 0
    assert seen == ["codingagent", "opencode"] * 2


def test_read_only_files_of_git_are_deleted(tmp_path):
    folder = tmp_path / "project"
    prepare(_task(tmp_path / "tasks"), folder)
    assert bench_packs.delete(folder) and not folder.exists()
    assert bench_packs.free_folder(tmp_path) == folder


def test_a_file_named_nul_does_not_stop_the_benchmark(tmp_path):
    """OpenCode left one in game-snake; Windows cannot copy or delete it in the usual way."""
    folder, logs = tmp_path / "project", tmp_path / "logs"
    task = _task(tmp_path / "tasks")
    prepare(task, folder)
    nul = folder / "nul"
    # os.path.abspath rewrites a trailing reserved name to the device namespace;
    # on Windows the extended-length prefix must be built directly.
    target = ("\\\\?\\" + str(nul)) if os.name == "nt" else str(nul)
    with open(target, "w") as out:
        out.write("x")
    (folder / "null.txt").write_text("kept")
    grade(task, folder)
    logs.mkdir()
    bench_packs.keep(folder, logs)
    assert not folder.exists()
    kept = os.listdir(logs / "result")
    assert "null.txt" in kept and "nul" not in kept


def test_only_a_change_of_the_agent_or_the_tasks_ends_a_benchmark(monkeypatch):
    seen = []
    monkeypatch.setattr(bench_packs.subprocess, "run", lambda command, **_: seen.append(command) or SimpleNamespace(returncode=0))
    assert not bench_packs._changed("4abeb785", "src", "benchmarks/packs")
    assert seen == [["git", "diff", "--quiet", "4abeb785", "HEAD", "--", "src", "benchmarks/packs"]]
    assert bench_packs._changed("--output=x", "src")


def test_runs_of_opencode_are_used_again(tmp_path, monkeypatch):
    about = {"model": "m", "opencode": "1", "timeout": 5, "revision": "new"}
    runs = [{"task": "a", "agent": agent, "run": run, "cost": {}} for agent in ("codingagent", "opencode") for run in (1, 2)]
    older = {"about": {**about, "revision": "old"}, "runs": runs}
    (tmp_path / "a_opencode_1").mkdir()
    _database(tmp_path / "a_opencode_1" / "opencode.db")
    found = bench_packs.reusable(older, about, [{"task": "a", "agent": "opencode", "run": 2}], tmp_path)
    assert [(row["run"], row["cost"]["turns"]) for row in found] == [(1, 2)]
    assert bench_packs.reusable({**older, "about": {**about, "opencode": "2"}}, about, [], tmp_path) == []
    monkeypatch.setattr(bench_packs, "_task_changed", lambda name, revision: (name, revision) == ("a", "old"))
    assert bench_packs.reusable(older, about, [], tmp_path) == []

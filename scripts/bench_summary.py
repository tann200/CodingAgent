#!/usr/bin/env python3
"""Fair counting for bench results (ticket D1, SM-1).

    python scripts/bench_summary.py FILE [FILE ...] [--json] [--pack FILE]

Reads the result files that ``scripts/bench_real_issues.py`` and
``scripts/bench_packs.py`` write (plus the older face-off form of
``docs/measurements/2026-12-22-agent-faceoff-results.json``) and prints one
honest table per model: both agents side by side with solved of the counted
runs, claimed-but-wrong, the median seconds of the solved runs, the median
output tokens per run, timeouts, and left-out (contaminated) runs.  Below it
one line per task -- ``3/3 : 2/3`` -- with a tie called a tie and no winner
named.  ``--pack FILE`` names the instance ``split`` (dev / holdout), and
then the tables are separate for each split.

The rules of the ticket, kept here so the numbers cannot drift:

* Every run becomes one record; a value the file does not have is ``None``,
  never 0.  A left-out run is in no number except "left out".  A timeout
  counts as not solved and stays in the total.
* ``claimed`` is a different measure per agent: CodingAgent ``result_outcome
  == "success"``; OpenCode has no such field, so exit code 0 without a
  timeout.  The table says so under itself.  ``false_success`` is claimed
  and not solved, and ``None`` when the claim is not known.
* The same run in two files is counted once -- ``(task, agent, model,
  run)`` is the key; when two files disagree about one key the script stops
  with one sentence.
* Model names differ between the agents (``basalt/qwen...`` vs ``qwen...``):
  the part after the last ``/`` in small letters is compared.
* Unknown result forms are refused with one sentence, never read half.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

DASH = "\u2014"  # the median of no runs is a dash, never 0


class BenchSummaryError(Exception):
    """One sentence, printed on stderr; never a traceback."""


# --- records -----------------------------------------------------------------


def _norm_model(name: Any) -> Optional[str]:
    """The part after the last "/" in small letters, or None."""
    if not isinstance(name, str) or not name.strip():
        return None
    return name.strip().rsplit("/", 1)[-1].lower()


def median(values: Sequence[Any]) -> Optional[float]:
    """Median of the values that are not None; None when there are none."""
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    if len(vals) % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2


def _blank(task: str, agent: str, model: Optional[str], run: Any) -> Dict[str, Any]:
    return {
        "task": task,
        "agent": agent,
        "model": model,
        "run": run,
        "solved": None,
        "claimed": None,
        "false_success": None,
        "seconds": None,
        "output_tokens": None,
        "model_calls": None,
        "timed_out": None,
        "left_out": None,
    }


def _claim_from_exit_code(exit_code: Any, timed_out: bool) -> Optional[bool]:
    """OpenCode's only claim: exit code 0 without a timeout."""
    if exit_code is None:
        return None
    return exit_code == 0 and not timed_out


def _record_from_real_issues(
    cell: Dict[str, Any], run: Dict[str, Any], models: Dict[str, Any]
) -> Dict[str, Any]:
    """One run of a bench_real_issues cell."""
    task = str(cell.get("instance", ""))
    agent = str(cell.get("harness", ""))
    model = _norm_model(models.get(agent))
    record = _blank(task, agent, model, run.get("run"))

    harness = run.get("harness")
    harness = harness if isinstance(harness, dict) else {}
    usage = harness.get("usage")
    usage = usage if isinstance(usage, dict) else {}

    resolved = run.get("resolved")
    record["solved"] = bool(resolved) if resolved is not None else None
    record["seconds"] = harness.get("elapsed_s")
    record["output_tokens"] = usage.get("output_tokens")
    record["model_calls"] = usage.get("llm_calls")
    timed_out = run.get("timed_out")
    record["timed_out"] = bool(timed_out) if timed_out is not None else None
    contaminated = run.get("contaminated")
    record["left_out"] = bool(contaminated) if contaminated is not None else False

    result_outcome = run.get("result_outcome")
    if result_outcome is not None:
        # CodingAgent's own claim.
        record["claimed"] = result_outcome == "success"
    elif agent == "opencode":
        record["claimed"] = _claim_from_exit_code(
            harness.get("exit_code"), record["timed_out"] is True
        )
    return record


def _record_from_packs(run: Dict[str, Any], about: Dict[str, Any]) -> Dict[str, Any]:
    """One run of a bench_packs file."""
    record = _blank(
        str(run.get("task", "")),
        str(run.get("agent", "")),
        _norm_model(about.get("model")),
        run.get("run"),
    )
    solved = run.get("solved")
    record["solved"] = bool(solved) if solved is not None else None
    record["seconds"] = run.get("seconds")
    cost = run.get("cost")
    cost = cost if isinstance(cost, dict) else {}
    record["output_tokens"] = cost.get("written")
    record["model_calls"] = cost.get("turns")
    status = run.get("status")
    timed_out = status == "timeout" if isinstance(status, str) else None
    record["timed_out"] = timed_out
    record["left_out"] = run.get("looked_at_answers")
    # Pack runs carry no result_outcome: the CodingAgent claim is not known
    # from this form (see the report); OpenCode's status is the exit code.
    if isinstance(status, str) and record["agent"] == "opencode":
        record["claimed"] = status == "exit 0" and not timed_out
    return record


def _record_from_faceoff(
    task: str, agent: str, entry: Dict[str, Any], model: Optional[str], run: int
) -> Dict[str, Any]:
    """One run of the old face-off form (one run per task and agent)."""
    record = _blank(task, agent, model, run)
    score = entry.get("score")
    checks = entry.get("checks")
    if isinstance(checks, dict) and checks:
        record["solved"] = all(bool(v) for v in checks.values())
    elif isinstance(score, (int, float)):
        # a score that is not a number is not there: None, never a guess
        record["solved"] = float(score) >= 1.0
    record["seconds"] = entry.get("elapsed_s")
    if agent == "opencode":
        record["claimed"] = _claim_from_exit_code(entry.get("exit_code"), False)
    return record


# --- file reading -------------------------------------------------------------


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BenchSummaryError(
            f"refused {path.name}: not readable JSON ({exc})"
        ) from exc
    except RecursionError as exc:
        # too deep or too large for the parser: refused, never read half
        raise BenchSummaryError(
            f"refused {path.name}: result form too deep or too large to "
            "read; not read half"
        ) from exc


def _form(data: Any) -> str:
    """Which of the three known result forms this is; "unknown" otherwise."""
    if isinstance(data, dict):
        if "cells" in data:
            return "real_issues"
        if "runs" in data:
            return "packs"
        if "benchmark" in data:
            return "faceoff"
    return "unknown"


def _records_of_one_form(path: Path) -> List[Dict[str, Any]]:
    data = _read_json(path)
    form = _form(data)
    if form == "unknown":
        raise BenchSummaryError(
            f"refused {path.name}: unknown result form (expected a "
            '"cells", "runs" or "benchmark" key); not read half'
        )
    if form == "real_issues":
        metadata = data.get("metadata") or {}
        if not isinstance(metadata, dict) or not isinstance(metadata.get("models") or {}, dict):
            raise BenchSummaryError(f"refused {path.name}: its metadata is not in the known form")
        models = metadata.get("models") or {}
        out: List[Dict[str, Any]] = []
        for cell in data.get("cells") or []:
            for run in cell.get("runs") or []:
                out.append(_record_from_real_issues(cell, run, models))
        return out
    if form == "packs":
        about = data.get("about") or {}
        return [_record_from_packs(run, about) for run in data.get("runs") or []]
    model = data.get("model")
    if isinstance(model, dict):
        model = model.get("weights")
    model = _norm_model(model)
    out = []
    for task_name, task in (data.get("tasks") or {}).items():
        harnesses = task.get("harnesses") or {}
        for run_idx, (agent, entry) in enumerate(sorted(harnesses.items()), 1):
            out.append(
                _record_from_faceoff(str(task_name), str(agent), entry, model, run_idx)
            )
    return out


def load_split_map(pack: Path) -> Dict[str, str]:
    """instance id -> split, from the pack file given with --pack."""
    data = _read_json(pack)
    instances = data.get("instances") if isinstance(data, dict) else data
    if not isinstance(instances, list):
        raise BenchSummaryError(
            f"refused {pack.name}: a pack names its instances under " '"instances"'
        )
    out: Dict[str, str] = {}
    for inst in instances:
        if isinstance(inst, dict) and isinstance(inst.get("id"), str):
            split = inst.get("split")
            if isinstance(split, str) and split.strip():
                out[inst["id"]] = split.strip()
    return out


def _settle(record: Dict[str, Any]) -> Dict[str, Any]:
    """A timeout is not solved, whatever is on disk; then the false success."""
    if record["timed_out"]:
        record["solved"] = False
    if record["claimed"] is not None and record["solved"] is not None:
        record["false_success"] = record["claimed"] and not record["solved"]
    return record


def collect_records(paths: Sequence[Any]) -> List[Dict[str, Any]]:
    """All runs of all files, once each; stops with one sentence on a
    conflict.  Splitting happens after collection, in ``build_summary``."""
    seen: Dict[Any, Dict[str, Any]] = {}
    for path in (Path(p) for p in paths):
        for record in map(_settle, _records_of_one_form(path)):
            key = (record["task"], record["agent"], record["model"], record["run"])
            old = seen.get(key)
            if old is not None and old != record:
                raise BenchSummaryError(
                    f"conflicting duplicate run: {record['task']} / "
                    f"{record['agent']} / {record['model']} run "
                    f"{record['run']} differs between the given files "
                    "(the same run twice, not the same result)"
                )
            seen[key] = record
    return list(seen.values())


# --- summary ------------------------------------------------------------------


def _count(records: List[Dict[str, Any]], key: str) -> Optional[int]:
    """How many runs have *key*; None when no run of the files says so."""
    known = [r[key] for r in records if r[key] is not None]
    return sum(1 for value in known if value) if known else None


def _agent_stats(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    counted = [r for r in records if not r["left_out"]]
    return {
        "counted": len(counted),
        "solved": sum(1 for r in counted if r["solved"] is True),
        "claimed_wrong": _count(counted, "false_success"),
        "median_seconds_solved": median(
            [r["seconds"] for r in counted if r["solved"] is True]
        ),
        "median_tokens": median([r["output_tokens"] for r in counted]),
        "timeouts": _count(counted, "timed_out"),
        "left_out": sum(1 for r in records if r["left_out"] is True),
    }


def _models_table(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One table per model: both agents side by side, then a line per task.
    Every table counts the runs of its own model only, so each model is
    honest on its own when one file holds more than one model."""
    by_model: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        by_model.setdefault(record["model"] or "(no model)", []).append(record)
    tables: Dict[str, Dict[str, Any]] = {}
    for model_name, model_records in by_model.items():
        agents: Dict[str, List[Dict[str, Any]]] = {}
        for record in model_records:
            agents.setdefault(record["agent"], []).append(record)
        stats = {agent: _agent_stats(group) for agent, group in agents.items()}
        tasks: Dict[str, Dict[str, List[int]]] = {}
        for record in model_records:
            if record["left_out"]:
                continue  # a left-out run is in no number but "left out"
            task = tasks.setdefault(record["task"], {})
            cell = task.setdefault(record["agent"], [0, 0])
            cell[1] += 1
            if record["solved"] is True:
                cell[0] += 1
        model_tasks: Dict[str, Any] = {}
        for task_name, per_agent in sorted(tasks.items()):
            entry: Dict[str, Any] = {}
            for agent in sorted(per_agent):
                solved_count, total = per_agent[agent]
                entry[agent] = f"{solved_count}/{total}"
            fractions = [entry[a] for a in sorted(per_agent)]
            entry["tie"] = len(fractions) >= 2 and len(set(fractions)) == 1
            model_tasks[task_name] = entry
        tables[model_name] = {"agents": stats, "tasks": model_tasks}
    return tables


def build_summary(
    records: List[Dict[str, Any]],
    split_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """The whole summary as JSON-ready data."""
    split_map = split_map or {}
    summary: Dict[str, Any] = {"runs": list(records)}
    if any(split_map.get(r["task"]) for r in records):
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for record in records:
            label = split_map.get(record["task"]) or "(no split)"
            groups.setdefault(label, []).append(record)
        summary["groups"] = {
            label: _models_table(group) for label, group in sorted(groups.items())
        }
    else:
        summary["models"] = _models_table(records)
    return summary


# --- rendering -----------------------------------------------------------------


def _fmt(value: Any, decimals: int) -> str:
    if value is None:
        return DASH
    return f"{value:.{decimals}f}"


def _render_models(models: Dict[str, Any], lines: List[str]) -> None:
    header = (
        f"  {'agent':<14}{'solved':>8}{'claimed-wrong':>15}"
        f"{'median-s':>10}{'median-tokens':>16}"
        f"{'timeouts':>10}{'left-out':>10}"
    )
    for model in sorted(models):
        table = models[model]
        lines.append(f"model {model}")
        lines.append(header)
        for agent in sorted(table["agents"]):
            stats = table["agents"][agent]
            solved_cell = f"{stats['solved']}/{stats['counted']}"
            lines.append(
                "  {:<14}{:>8}{:>15}{:>10}{:>16}{:>10}{:>10}".format(
                    agent,
                    solved_cell,
                    _fmt(stats["claimed_wrong"], 0),
                    _fmt(stats["median_seconds_solved"], 1),
                    _fmt(stats["median_tokens"], 0),
                    _fmt(stats["timeouts"], 0),
                    stats["left_out"],
                )
            )
        lines.append(
            '  "claimed" is a different measure per agent: CodingAgent '
            'result_outcome == "success"; OpenCode: exit code 0 without '
            "a timeout.  false_success = claimed and not solved."
        )
        lines.append("  tasks (codingagent : opencode), counted runs:")
        for task, entry in table["tasks"].items():
            parts = [entry[agent] for agent in sorted(entry) if agent != "tie"]
            mark = "  (tie)" if entry.get("tie") else ""
            lines.append(f"  {task:<12} {' : '.join(parts)}{mark}")


def render_text(summary: Dict[str, Any]) -> str:
    """The table as text: fractions, medians, and a tie called a tie."""
    lines: List[str] = [f"runs: {len(summary['runs'])}"]
    if "groups" in summary:
        for label, models in summary["groups"].items():
            lines.append(f"split: {label}")
            _render_models(models, lines)
            lines.append("")
    else:
        _render_models(summary.get("models") or {}, lines)
    if not summary["runs"]:
        lines.append("no runs found in the given files")
    return "\n".join(lines)


# --- entry point ----------------------------------------------------------------


def main(argv: Optional[Sequence[str]] = None) -> int:
    # Windows consoles: the dash and the quotes must survive (as bench_packs).
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError, ValueError):
            pass
    parser = argparse.ArgumentParser(
        description="Fair counting for bench result files (ticket D1)."
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        help="result files of bench_real_issues or " "bench_packs",
    )
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    parser.add_argument(
        "--pack",
        type=Path,
        default=None,
        help="a pack file naming the instance split, so the "
        "development and the held-out tasks are apart",
    )
    args = parser.parse_args(argv)
    try:
        records = collect_records(args.files)
        split_map = load_split_map(args.pack) if args.pack else {}
        summary = build_summary(records, split_map)
    except BenchSummaryError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, indent=1, ensure_ascii=False))
    else:
        print(render_text(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

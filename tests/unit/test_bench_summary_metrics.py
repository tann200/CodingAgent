"""Ticket D1 (SM-1): fair counting for bench results.

``scripts/bench_summary.py`` turns the result files of ``bench_real_issues``
and ``bench_packs`` (plus the older face-off form) into one honest table per
model: solved of the counted runs, claimed-but-wrong, median seconds of the
solved runs, median output tokens per run, timeouts, left-out (contami-
nated) runs.  A run that was left out is in no number except "left out"; a
timeout counts as not solved and stays in the total; a missing value is None,
never 0; the same run in two files is counted once.

Every fixture here is an invented file -- no model runs, no network.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import scripts.bench_summary as bs

# --- invented-file builders -------------------------------------------------


def _ca_run(
    *,
    run: int,
    resolved: bool,
    seconds: float,
    tokens: int,
    calls: int,
    outcome: str = "success",
    contaminated: bool = False,
    timed_out: bool = False,
    exit_code: int = 0,
) -> dict[str, Any]:
    """One CodingAgent run in bench_real_issues form (raw result in "harness")."""
    return {
        "run": run,
        "score": 1.0 if resolved else 0.0,
        "resolved": resolved,
        "checks": {},
        "outcome": "resolved" if resolved else "completed_unresolved",
        "timed_out": timed_out,
        "turns": calls,
        "result_status": "ok",
        "result_outcome": outcome,
        "contaminated": contaminated,
        "harness": {
            "exit_code": -2 if timed_out else exit_code,
            "elapsed_s": seconds,
            "usage": {"output_tokens": tokens, "llm_calls": calls},
        },
    }


def _oc_run(
    *,
    run: int,
    resolved: bool,
    seconds: float,
    tokens: int,
    calls: int,
    exit_code: int = 0,
    with_harness: bool = True,
) -> dict[str, Any]:
    """One OpenCode run in bench_real_issues form.  OpenCode has no
    ``result_outcome``: claimed is exit code 0 without a timeout."""
    record: dict[str, Any] = {
        "run": run,
        "score": 1.0 if resolved else 0.0,
        "resolved": resolved,
        "checks": {},
        "outcome": "resolved" if resolved else "completed_unresolved",
        "timed_out": False,
        "turns": calls,
        "contaminated": False,
    }
    if with_harness:
        record["harness"] = {
            "exit_code": exit_code,
            "elapsed_s": seconds,
            "usage": {"output_tokens": tokens, "llm_calls": calls},
        }
    return record


def _real_issues_file(tmp_path: Path, name: str = "real.json") -> Path:
    """Invented bench_real_issues result: four tasks, two agents, twelve runs.

    The model names differ between the agents (``basalt/Qwen-X-30B`` vs
    ``qwen-x-30b``); the summary compares the part after the last "/" in
    small letters, so both are one model.
    """
    data = {
        "metadata": {
            "models": {"codingagent": "basalt/Qwen-X-30B", "opencode": "qwen-x-30b"},
        },
        "cells": [
            {
                "instance": "alpha",
                "harness": "codingagent",
                "runs": [
                    _ca_run(run=1, resolved=True, seconds=40.0, tokens=1000, calls=5),
                    _ca_run(run=2, resolved=True, seconds=60.0, tokens=2500, calls=7),
                    # claims success but not solved, and left out (contaminated)
                    _ca_run(
                        run=3,
                        resolved=False,
                        seconds=70.0,
                        tokens=2000,
                        calls=8,
                        outcome="success",
                        contaminated=True,
                    ),
                ],
            },
            {
                "instance": "alpha",
                "harness": "opencode",
                "runs": [
                    _oc_run(run=1, resolved=True, seconds=50.0, tokens=1500, calls=6),
                    _oc_run(run=2, resolved=True, seconds=60.0, tokens=2500, calls=7),
                    # exit 0 without a timeout: claimed, but not solved
                    _oc_run(run=3, resolved=False, seconds=80.0, tokens=3000, calls=9),
                ],
            },
            {
                "instance": "beta",
                "harness": "codingagent",
                "runs": [
                    # claims success, not solved: a false success
                    _ca_run(run=1, resolved=False, seconds=55.0, tokens=500, calls=3),
                    # a timeout: not solved, stays in the total
                    _ca_run(
                        run=2,
                        resolved=False,
                        seconds=900.0,
                        tokens=100,
                        calls=2,
                        outcome="timeout",
                        timed_out=True,
                        exit_code=-2,
                    ),
                ],
            },
            {
                "instance": "beta",
                "harness": "opencode",
                "runs": [
                    _oc_run(run=1, resolved=True, seconds=65.0, tokens=700, calls=4),
                    # a build error: no harness result at all -> None, never 0
                    _oc_run(
                        run=2,
                        resolved=False,
                        seconds=0.0,
                        tokens=0,
                        calls=0,
                        with_harness=False,
                    ),
                ],
            },
            {
                "instance": "delta",
                "harness": "codingagent",
                "runs": [
                    _ca_run(run=1, resolved=True, seconds=45.0, tokens=2000, calls=6),
                ],
            },
            {
                "instance": "delta",
                "harness": "opencode",
                "runs": [
                    # exit 1: not claimed, not solved
                    _oc_run(
                        run=1,
                        resolved=False,
                        seconds=70.0,
                        tokens=1200,
                        calls=5,
                        exit_code=1,
                    ),
                ],
            },
        ],
    }
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _packs_file(tmp_path: Path, name: str = "packs.json") -> Path:
    """Invented bench_packs result: one task, two agents, missing tokens."""
    data = {
        "about": {"model": "qwen-x-30b"},
        "runs": [
            {
                "task": "gamma",
                "stack": "py",
                "kind": "fix",
                "agent": "codingagent",
                "run": 1,
                "seconds": 30.0,
                "status": "complete",
                "score": 1.0,
                "solved": True,
                "cost": {"turns": 4, "read": 5000, "new": 800, "written": 900},
            },
            {
                "task": "gamma",
                "stack": "py",
                "kind": "fix",
                "agent": "opencode",
                "run": 1,
                "seconds": 45.0,
                "status": "exit 0",
                "score": 0.0,
                "solved": False,
                # the cost file does not have the tokens for this run
                "cost": {"turns": 6, "read": 6000, "new": 900, "written": None},
            },
        ],
    }
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --- the record contract -----------------------------------------------------


def test_records_carry_missing_values_as_none(tmp_path: Path) -> None:
    path = _real_issues_file(tmp_path)
    records = bs.collect_records([path])
    assert len(records) == 12

    by_key = {(r["task"], r["agent"], r["run"]): r for r in records}
    broken = by_key[("beta", "opencode", 2)]
    # a build error has no raw result: every value is None, never 0
    assert broken["seconds"] is None
    assert broken["output_tokens"] is None
    assert broken["model_calls"] is None
    assert broken["claimed"] is None
    assert broken["false_success"] is None
    assert broken["solved"] is False
    assert broken["timed_out"] is False
    assert broken["left_out"] is False

    good = by_key[("alpha", "codingagent", 1)]
    assert good["model"] == "qwen-x-30b"  # part after the last "/", small
    assert good["solved"] is True
    assert good["claimed"] is True  # result_outcome == "success"
    assert good["false_success"] is False
    assert good["seconds"] == 40.0
    assert good["output_tokens"] == 1000
    assert good["model_calls"] == 5


def test_claimed_is_a_different_measure_per_agent(tmp_path: Path) -> None:
    path = _real_issues_file(tmp_path)
    records = bs.collect_records([path])
    by_key = {(r["task"], r["agent"], r["run"]): r for r in records}

    # OpenCode: exit code 0 without a timeout is its only claim.
    assert by_key[("alpha", "opencode", 1)]["claimed"] is True
    # no harness result: the claim is not known
    assert by_key[("beta", "opencode", 2)]["claimed"] is None

    # A CodingAgent run that exits 0 but did not claim success is not claimed.
    ca = _ca_run(
        run=1, resolved=False, seconds=10.0, tokens=5, calls=1, outcome="failure"
    )
    cell_path = tmp_path / "cell.json"
    cell_path.write_text(
        json.dumps(
            {
                "metadata": {"models": {"codingagent": "p/m", "opencode": "m"}},
                "cells": [{"instance": "t", "harness": "codingagent", "runs": [ca]}],
            }
        ),
        encoding="utf-8",
    )
    only = bs.collect_records([cell_path])[0]
    assert only["claimed"] is False
    # the claim is known: not claimed, so not a false success either
    assert only["false_success"] is False


def test_false_success_is_claimed_and_not_solved(tmp_path: Path) -> None:
    path = _real_issues_file(tmp_path)
    records = bs.collect_records([path])
    # the table counts the false successes of the counted runs only:
    # alpha/oc run 3 (exit 0, not solved) and beta/ca run 1 (claim, not
    # solved); the claimed alpha/ca run 3 is left out and in no number.
    wrong = [r for r in records if r["false_success"] is True and not r["left_out"]]
    assert sorted((r["task"], r["agent"]) for r in wrong) == [
        ("alpha", "opencode"),
        ("beta", "codingagent"),
    ]


# --- the table ---------------------------------------------------------------


def test_twelve_invented_runs_hand_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """The Done-when of D1: one invented file, counted by hand.

    Hand count (12 runs, one left out, so 11 counted):
      codingagent 5 counted, solved alpha/1 + alpha/2 + delta/1 = 3 -> 3/5;
        claimed-but-wrong: beta/1 (alpha/3 claimed but is left out) = 1;
        median seconds of the solved runs: median(40, 45, 60) = 45.0;
        median tokens of the counted runs:
          median(100, 500, 1000, 2000, 2500) = 1000.0;
        timeouts: 1;  left out: 1.
      opencode 6 counted, solved 3 -> 3/6;  claimed-but-wrong: alpha/3 = 1
        (delta/1 exited 1: not claimed);
        median seconds of the solved runs: median(50, 60, 65) = 60.0;
        median tokens: median(700, 1200, 1500, 2500, 3000) = 1500.0;
        timeouts: 0;  left out: 0.
      tasks (counted runs, left out excluded):
        alpha 2/2 : 2/3;  beta 0/2 : 1/2;  delta 1/1 : 0/1.
    """
    path = _real_issues_file(tmp_path)
    code = bs.main([str(path), "--json"])
    out = capsys.readouterr().out
    assert code == 0
    summary = json.loads(out)

    model = summary["models"]["qwen-x-30b"]
    ca = model["agents"]["codingagent"]
    assert (ca["counted"], ca["solved"]) == (5, 3)
    assert ca["claimed_wrong"] == 1
    assert ca["median_seconds_solved"] == 45.0
    assert ca["median_tokens"] == 1000.0
    assert ca["timeouts"] == 1
    assert ca["left_out"] == 1

    oc = model["agents"]["opencode"]
    assert (oc["counted"], oc["solved"]) == (6, 3)
    assert oc["claimed_wrong"] == 1
    assert oc["median_seconds_solved"] == 60.0
    assert oc["median_tokens"] == 1500.0
    assert oc["timeouts"] == 0
    assert oc["left_out"] == 0

    tasks = model["tasks"]
    assert tasks["alpha"]["codingagent"] == "2/2"
    assert tasks["alpha"]["opencode"] == "2/3"
    assert tasks["alpha"]["tie"] is False
    assert tasks["beta"]["codingagent"] == "0/2"
    assert tasks["beta"]["opencode"] == "1/2"
    assert tasks["beta"]["tie"] is False
    assert tasks["delta"]["codingagent"] == "1/1"
    assert tasks["delta"]["opencode"] == "0/1"

    text = bs.render_text(summary)
    assert "3/5" in text and "3/6" in text
    assert "1000" in text and "1500" in text
    assert "2/2 : 2/3" in text
    assert "0/2 : 1/2" in text
    assert "1/1 : 0/1" in text
    # the table says under itself that the claim is a different measure
    assert "different measure" in text
    # no percentage is shown (no percentages from fewer than ten runs)
    assert "%" not in text
    # no winner is ever named
    assert "wins" not in text


def test_all_runs_timed_out_median_is_a_dash(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    data = {
        "metadata": {"models": {"codingagent": "p/m", "opencode": "m"}},
        "cells": [
            {
                "instance": "t",
                "harness": "codingagent",
                "runs": [
                    _ca_run(
                        run=i,
                        resolved=False,
                        seconds=900.0,
                        tokens=10,
                        calls=1,
                        outcome="timeout",
                        timed_out=True,
                        exit_code=-2,
                    )
                    for i in (1, 2, 3)
                ],
            }
        ],
    }
    path = tmp_path / "to.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert bs.main([str(path), "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    # "p/m" normalizes to the part after the last "/": "m"
    ca = summary["models"]["m"]["agents"]["codingagent"]
    assert (ca["counted"], ca["solved"], ca["timeouts"]) == (3, 0, 3)
    # a timeout counts as not solved and stays in the total
    text = bs.render_text(summary)
    assert "0/3" in text
    assert "\u2014" in text  # the median of no solved runs is a dash


def test_left_out_run_is_in_no_number_but_left_out(tmp_path: Path) -> None:
    path = _real_issues_file(tmp_path)
    records = bs.collect_records([path])
    alpha_ca = [
        r for r in records if r["task"] == "alpha" and r["agent"] == "codingagent"
    ]
    left = next(r for r in alpha_ca if r["left_out"])
    assert left["solved"] is False and left["seconds"] == 70.0
    counted = [r for r in alpha_ca if not r["left_out"]]
    # the contaminated run is gone from every other number: the median of
    # the solved runs is median(40, 60), not median(40, 60, 70)
    assert bs.median([r["seconds"] for r in counted if r["solved"]]) == 50.0


def test_tie_is_a_tie_and_no_winner_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    data = {
        "metadata": {"models": {"codingagent": "p/m", "opencode": "m"}},
        "cells": [
            {
                "instance": "t",
                "harness": "codingagent",
                "runs": [
                    _ca_run(run=1, resolved=True, seconds=10.0, tokens=10, calls=1)
                ],
            },
            {
                "instance": "t",
                "harness": "opencode",
                "runs": [
                    _oc_run(run=1, resolved=True, seconds=10.0, tokens=10, calls=1)
                ],
            },
        ],
    }
    path = tmp_path / "tie.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert bs.main([str(path), "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    task = summary["models"]["m"]["tasks"]["t"]
    assert task["codingagent"] == "1/1" == task["opencode"]
    assert task["tie"] is True
    text = bs.render_text(summary)
    assert "(tie)" in text
    assert "wins" not in text


def test_tokens_missing_for_one_agent_are_not_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """A pack file whose OpenCode cost has no tokens: None, not 0.

    The median of the tokens comes only from the runs that have them; with
    none at all the median is a dash, never 0.
    """
    path = _packs_file(tmp_path)
    records = bs.collect_records([path])
    by_key = {(r["task"], r["agent"]): r for r in records}
    assert by_key[("gamma", "opencode")]["output_tokens"] is None
    assert by_key[("gamma", "codingagent")]["output_tokens"] == 900

    assert bs.main([str(path)]) == 0
    text = capsys.readouterr().out
    assert "900" in text
    assert "\u2014" in text


def test_same_run_in_two_files_counts_once(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    first = _real_issues_file(tmp_path, "one.json")
    second = _real_issues_file(tmp_path, "two.json")
    assert bs.main([str(first), str(second), "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert len(summary["runs"]) == 12  # not 24: (task, agent, model, run) is the key
    model = summary["models"]["qwen-x-30b"]
    assert model["agents"]["codingagent"]["counted"] == 5


def test_conflicting_duplicate_run_stops_with_one_sentence(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    first = _real_issues_file(tmp_path, "one.json")
    other = _real_issues_file(tmp_path, "two.json")
    data = json.loads(other.read_text(encoding="utf-8"))
    # the same run, a different result
    data["cells"][0]["runs"][0]["resolved"] = False
    other.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(bs.BenchSummaryError) as excinfo:
        bs.collect_records([first, other])
    message = excinfo.value.args[0]
    assert len(message.strip().splitlines()) == 1
    assert bs.main([str(first), str(other)]) == 2
    err = capsys.readouterr().err
    assert err.strip()  # one sentence on stderr, not a traceback


def test_unknown_form_is_refused_with_one_sentence(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    path = tmp_path / "odd.json"
    path.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
    with pytest.raises(bs.BenchSummaryError):
        bs.collect_records([path])
    assert bs.main([str(path)]) == 2
    err = capsys.readouterr().err
    assert err.strip()
    assert "Traceback" not in err


def test_old_faceoff_form_is_read(tmp_path: Path) -> None:
    """The third form of docs/measurements/2026-12-22-agent-faceoff-results.json."""
    data = {
        "benchmark": "face-off",
        "model": {"weights": "Qwen-X-30B"},
        "tasks": {
            "creation": {
                "title": "create",
                "harnesses": {
                    "codingagent": {
                        "exit_code": 0,
                        "elapsed_s": 51.4,
                        "score": 1.0,
                        "checks": {"a": True, "b": True},
                    },
                    "opencode": {
                        "exit_code": 0,
                        "elapsed_s": 44.0,
                        "score": 0.0,
                        "checks": {"a": False, "b": False},
                    },
                },
            },
        },
    }
    path = tmp_path / "old.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    records = bs.collect_records([path])
    assert len(records) == 2
    by_agent = {r["agent"]: r for r in records}
    assert by_agent["codingagent"]["solved"] is True
    assert by_agent["codingagent"]["model"] == "qwen-x-30b"
    assert by_agent["codingagent"]["claimed"] is None  # no result_outcome here
    assert by_agent["opencode"]["solved"] is False
    assert by_agent["opencode"]["claimed"] is True  # exit 0 without a timeout
    assert by_agent["codingagent"]["output_tokens"] is None


# --- development / held-out split --------------------------------------------


def test_pack_split_separates_the_tables(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    real = _real_issues_file(tmp_path)
    pack = tmp_path / "pack.json"
    pack.write_text(
        json.dumps(
            {
                "instances": [
                    {"id": "alpha", "split": "dev"},
                    {"id": "beta", "split": "holdout"},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert bs.main([str(real), "--pack", str(pack)]) == 0
    text = capsys.readouterr().out
    dev = text.index("dev")
    hold = text.index("holdout")
    assert dev < hold
    # the alpha row is only under dev, the beta row only under holdout
    assert text.index("alpha") < hold and text.index("beta") > hold


def test_pack_without_splits_gives_one_table(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    real = _real_issues_file(tmp_path)
    pack = tmp_path / "pack.json"
    pack.write_text(json.dumps({"instances": [{"id": "alpha"}]}), encoding="utf-8")
    assert bs.main([str(real), "--pack", str(pack)]) == 0
    text = capsys.readouterr().out
    assert "dev" not in text and "holdout" not in text
    assert "alpha" in text and "beta" in text


# --- review follow-ups ---------------------------------------------------------


def test_two_models_each_count_only_their_own_runs(tmp_path: Path) -> None:
    """One file whose two agents ran different models: two tables, each
    honest on its own -- every task line counts that model's runs only."""
    data = {
        "metadata": {"models": {"codingagent": "model-a/x", "opencode": "model-b/y"}},
        "cells": [
            {
                "instance": "t",
                "harness": "codingagent",
                "runs": [
                    _ca_run(run=1, resolved=True, seconds=10.0, tokens=10, calls=1)
                ],
            },
            {
                "instance": "t",
                "harness": "opencode",
                "runs": [
                    _oc_run(run=1, resolved=True, seconds=20.0, tokens=20, calls=2)
                ],
            },
        ],
    }
    path = tmp_path / "two.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    summary = bs.build_summary(bs.collect_records([path]))

    a = summary["models"]["x"]
    assert a["agents"]["codingagent"]["counted"] == 1
    assert a["tasks"]["t"] == {"codingagent": "1/1", "tie": False}
    b = summary["models"]["y"]
    assert b["agents"]["opencode"]["counted"] == 1
    assert b["tasks"]["t"] == {"opencode": "1/1", "tie": False}


def test_faceoff_entry_without_a_usable_score_is_not_solved(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """No checks and no score: the value is not there, so it is None --
    and a score that is not a number is not a traceback either."""
    data = {
        "benchmark": "face-off",
        "tasks": {
            "t": {
                "harnesses": {
                    "codingagent": {"elapsed_s": 5.0, "checks": {}},
                    "opencode": {"elapsed_s": 6.0, "score": "unknown"},
                }
            }
        },
    }
    path = tmp_path / "degenerate.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    records = bs.collect_records([path])
    by_agent = {r["agent"]: r for r in records}
    assert by_agent["codingagent"]["solved"] is None
    assert by_agent["opencode"]["solved"] is None
    assert bs.main([str(path)]) == 0  # counted, not solved; no traceback
    capsys.readouterr()


def test_file_beyond_the_fit_is_refused_but_a_large_flat_file_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Too large for the fit it has: nesting beyond the JSON parser's
    recursion is refused with one sentence, never a traceback -- and a
    large but flat file still counts every run."""
    deep = "[" * 5000 + "]" * 5000
    path = tmp_path / "deep.json"
    path.write_text('{"metadata": ' + deep + ', "cells": []}', encoding="utf-8")
    with pytest.raises(bs.BenchSummaryError):
        bs.collect_records([path])
    assert bs.main([str(path)]) == 2
    err = capsys.readouterr().err
    assert err.strip()
    assert "Traceback" not in err

    big = {
        "metadata": {"models": {"codingagent": "m/a", "opencode": "m/b"}},
        "cells": [
            {
                "instance": "t",
                "harness": "codingagent",
                "runs": [
                    _ca_run(run=i, resolved=True, seconds=10.0, tokens=1, calls=1)
                    for i in range(1, 2001)
                ],
            }
        ],
    }
    big_path = tmp_path / "big.json"
    big_path.write_text(json.dumps(big), encoding="utf-8")
    assert len(bs.collect_records([big_path])) == 2000


def test_foreign_names_with_dot_dot_never_become_a_path(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """A name from the file is data, never a path: an instance named
    "../../escape" with a "../.." split stays one table row, and a result
    file reached through ".." in its own path is read as usual."""
    data = {
        "metadata": {"models": {"codingagent": "m/a", "opencode": "m/b"}},
        "cells": [
            {
                "instance": "../../escape",
                "harness": "codingagent",
                "runs": [
                    _ca_run(run=1, resolved=True, seconds=10.0, tokens=1, calls=1)
                ],
            }
        ],
    }
    folder = tmp_path / "sub"
    folder.mkdir()
    result = folder / ".." / "result.json"
    result.write_text(json.dumps(data), encoding="utf-8")
    records = bs.collect_records([result])
    assert records[0]["task"] == "../../escape"

    pack = tmp_path / "pack.json"
    pack.write_text(
        json.dumps(
            {
                "instances": [
                    {"id": "../../escape", "split": "../holdout"},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert bs.main([str(result), "--pack", str(pack)]) == 0
    text = capsys.readouterr().out
    assert "split: ../holdout" in text
    assert "../../escape" in text


def test_median_tokens_is_usage_data_only(tmp_path: Path) -> None:
    """The open review question on scripts/bench_summary.py (median_tokens):
    the "tokens" of this change are the model's output-token counts from the
    result file -- there is no sign-in, no session and no credential in the
    script.  A run without a token count contributes nothing (None, never 0)
    and the median comes from the runs that have one."""
    path = _packs_file(tmp_path)  # one run with 900 written, one with null
    records = bs.collect_records([path])
    by_agent = {r["agent"]: r for r in records}
    stats = bs._agent_stats(records)
    assert stats["median_tokens"] == 900.0  # the null run is not a 0 in the set
    assert by_agent["opencode"]["output_tokens"] is None
    # no secret, credential or session key travels in a record: the whole
    # record is the ticket's fields plus the run index
    assert set(by_agent["opencode"]) == {
        "task",
        "agent",
        "model",
        "run",
        "solved",
        "claimed",
        "false_success",
        "seconds",
        "output_tokens",
        "model_calls",
        "timed_out",
        "left_out",
    }


# --- found by the review of D1 -------------------------------------------------


def test_a_run_that_timed_out_is_not_solved_even_when_its_change_passes(tmp_path):
    """The files on disk can pass the tests although the agent never ended: that is a timeout, not a solved run."""
    path = tmp_path / "late.json"
    late = {"run": 1, "resolved": True, "timed_out": True, "contaminated": False, "harness": {"elapsed_s": 900}}
    path.write_text(
        json.dumps(
            {
                "metadata": {"models": {"codingagent": "m"}},
                "cells": [{"instance": "t", "harness": "codingagent", "runs": [late]}],
            }
        ),
        encoding="utf-8",
    )
    stats = bs.build_summary(bs.collect_records([path]))["models"]["m"]["agents"]["codingagent"]
    assert (stats["solved"], stats["counted"], stats["timeouts"]) == (0, 1, 1)
    assert stats["median_seconds_solved"] is None


def test_what_a_file_does_not_say_is_a_dash_and_not_zero(tmp_path):
    path = tmp_path / "pack.json"
    row = {"task": "t", "agent": "codingagent", "run": 1, "solved": False, "seconds": 5, "status": "complete"}
    path.write_text(json.dumps({"about": {"model": "m"}, "runs": [row]}), encoding="utf-8")
    summary = bs.build_summary(bs.collect_records([path]))
    assert summary["models"]["m"]["agents"]["codingagent"]["claimed_wrong"] is None
    line = next(x for x in bs.render_text(summary).splitlines() if x.strip().startswith("codingagent"))
    assert line.split()[1:3] == ["0/1", bs.DASH]

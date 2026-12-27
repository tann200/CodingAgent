#!/usr/bin/env python3
"""Try the reviewer and the second opinion on small known cases, in minutes instead of hours.

    python scripts/eval_review.py --repeats 5

Uses the prompts of CodingAgent and the model of a local server.  ``benchmarks/review/cases.json``
holds the cases; some come from benchmark runs in which a review helped or did harm.
Changes nothing.  Do not run it while a benchmark runs: both use the same server.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core.inference.thinking_utils import strip_thinking  # noqa: E402
from src.core.orchestration.graph.reviewer import build_review_prompt, check_quotes, parse_review  # noqa: E402
from src.core.orchestration.graph.second_opinion import build_opinion_prompt, parse_verdict  # noqa: E402
from src.core.orchestration.graph.untried_conditions import find_conditions  # noqa: E402

CASES = ROOT / "benchmarks/review/cases.json"


def prompt_of(case: Dict[str, Any]) -> str:
    before, after = case["before"], case["after"]
    marks = ("1", "2") if case["kind"] == "opinion" else ("a", "b")
    lines = difflib.unified_diff(
        before.splitlines(), after.splitlines(), f"{marks[0]}/{case['file']}", f"{marks[1]}/{case['file']}", lineterm="", n=1_000
    )
    difference = "\n".join(lines)
    if case["kind"] == "opinion":
        return build_opinion_prompt(case["task"], difference)
    return build_review_prompt(case["task"], difference, [c.describe() for c in find_conditions(case["file"], before, after)])


def judge(case: Dict[str, Any], answer: str) -> bool:
    """Whether *answer* is what the case wants."""
    if case["kind"] == "opinion":
        return ("go back" if parse_verdict(answer, case["task"])[0] else "keep") == case["want"]
    review = parse_review(answer)
    if review is None:
        return False
    problems = check_quotes(review, case["task"]).problems
    if case["want"] == "nothing":
        return not problems
    return any(re.search(case["about"], problem, re.IGNORECASE) for problem in problems)


def ask(args: argparse.Namespace, prompt: str) -> str:
    reply = httpx.post(
        f"{args.server_url.rstrip('/')}/chat/completions",
        json={"model": args.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": args.max_tokens},
        timeout=args.timeout,
    )
    reply.raise_for_status()
    return strip_thinking(str(reply.json()["choices"][0]["message"].get("content") or ""))


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--model", default="qwen4-35b-a3b")
    parser.add_argument("--server-url", default="http://127.0.0.1:8080/v1")
    parser.add_argument("--max-tokens", type=int, default=24_000)
    parser.add_argument("--timeout", type=float, default=900.0)
    parser.add_argument("--only", help="part of a case name")
    parser.add_argument("--output", help="write all answers to this file")
    args = parser.parse_args(argv)
    rows = []
    for case in json.loads(CASES.read_text(encoding="utf-8")):
        if args.only and args.only not in case["name"]:
            continue
        answers, started = [], time.perf_counter()
        for _ in range(args.repeats):
            try:
                answers.append(ask(args, prompt_of(case)))
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                print(f"no answer: {type(exc).__name__}: {exc}", file=sys.stderr)
                return 2
        good = sum(judge(case, answer) for answer in answers)
        seconds = (time.perf_counter() - started) / max(1, args.repeats)
        print(f"{case['kind']:8} {case['name']:18} wants {case['want']:8} {good}/{args.repeats}  {seconds:5.1f} s", flush=True)
        rows.append({"case": case["name"], "kind": case["kind"], "want": case["want"], "good": good, "answers": answers})
    for kind, want, text in (
        ("opinion", "go back", "spoiled work noticed"), ("opinion", "keep", "good repairs kept"),
        ("review", "nothing", "right code left alone"), ("review", "problem", "mistakes found"),
    ):
        part = [row for row in rows if row["kind"] == kind and row["want"] == want]
        if part:
            print(f"{text}: {sum(row['good'] for row in part)}/{len(part) * args.repeats}")
    if args.output:
        Path(args.output).write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

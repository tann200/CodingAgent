"""Command-line runner for the evaluation framework (audit PHASE-3 item 3.2).

Usage::

    python -m src.core.evaluation list
    python -m src.core.evaluation run --agent pkg.mod:factory [--samples 3]
    python -m src.core.evaluation run --baseline baseline.json --output report.json
    python -m src.core.evaluation baseline-save --output baseline.json
    python -m src.core.evaluation protocol-check --manifest protocol.json --results trials.json

``--agent`` is a dotted ``module:attribute`` path to a callable returning a
fresh agent-like object for each scenario attempt.  Supported agent surfaces
(matched by :func:`scenario_evaluator._run_agent_for_scenario`): ``run(...)``,
``run_agent_once(...)``, or plain ``__call__``.

Exit codes: 0 success; 1 quality regression detected (when ``--baseline`` is
given); 2 usage/configuration error.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib
import inspect
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, cast

from src.core.evaluation import regression
from src.core.evaluation.scenario_evaluator import (
    Scenario,
    ScenarioEvaluator,
    get_default_scenarios,
    run_pass_at_k,
)


def _default_eval_workdir() -> str:
    """Resolve the working directory for eval runs without an explicit --workdir.

    ``EVAL_WORKDIR`` (if set, ``~``-expanded) wins; otherwise fall back to a
    dedicated temp directory.  Falling back to the process CWD would let eval
    scenarios write artifacts into the user's project tree, so the temp dir
    keeps evaluation side effects contained.
    """
    env = os.environ.get("EVAL_WORKDIR")
    if env:
        return str(Path(env).expanduser())
    return str(Path(tempfile.gettempdir()) / "codingagent-eval")


def default_agent_factory(
    *, seed: Optional[int] = None, deterministic: bool = False
) -> Any:
    """Return a fresh ``Orchestrator`` for a live evaluation run."""
    from src.core.orchestration.orchestrator import Orchestrator

    return Orchestrator(
        working_dir=_default_eval_workdir(),
        dry_run=False,
        seed=seed,
        deterministic=deterministic,
    )


def _resolve_agent_factory(
    spec: str,
    *,
    seed: Optional[int] = None,
    deterministic: bool = False,
) -> Callable[[], Any]:
    """Resolve a ``module:attribute`` factory spec (default if empty).

    Seed/determinism are forwarded only to factories that accept them; legacy
    zero-argument factories keep working unchanged.
    """
    if not spec or spec == "default":
        factory: Callable[..., Any] = default_agent_factory
    else:
        if ":" not in spec:
            raise argparse.ArgumentTypeError(
                f"--agent must be 'module:callable', got {spec!r}"
            )
        module_name, attr = spec.split(":", 1)
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            raise argparse.ArgumentTypeError(
                f"cannot import agent module {module_name!r}: {exc}"
            ) from exc
        candidate = getattr(module, attr, None)
        if candidate is None or not callable(candidate):
            raise argparse.ArgumentTypeError(
                f"{module_name}:{attr} is not callable (imported via {module_name!r})"
            )
        factory = cast(Callable[..., Any], candidate)

    if seed is None and not deterministic:
        return factory
    try:
        parameters = inspect.signature(factory).parameters
    except (TypeError, ValueError):
        return factory
    accepts_kwargs = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()
    )
    supports_seed = accepts_kwargs or "seed" in parameters
    supports_deterministic = accepts_kwargs or "deterministic" in parameters
    if not supports_seed and not supports_deterministic:
        return factory

    def wrapped() -> Any:
        kwargs: Dict[str, Any] = {}
        if supports_seed:
            kwargs["seed"] = seed
        if supports_deterministic:
            kwargs["deterministic"] = deterministic
        return factory(**kwargs)

    return wrapped


def _eval_kwargs(args: argparse.Namespace) -> Dict[str, Any]:
    """Build shared seed/determinism kwargs from parsed CLI arguments."""
    return {
        "seed": getattr(args, "seed", None),
        "deterministic": bool(getattr(args, "deterministic", False)),
    }


def _select_scenarios(
    scenarios: Optional[List[Scenario]] = None,
    names: Optional[List[str]] = None,
    category: Optional[str] = None,
    difficulty: Optional[str] = None,
) -> List[Scenario]:
    """Filter the default scenario set by name/category/difficulty."""
    scenarios = list(scenarios if scenarios is not None else get_default_scenarios())
    if names:
        wanted = set(names)
        scenarios = [s for s in scenarios if s.name in wanted]
    if category:
        scenarios = [s for s in scenarios if s.category == category]
    if difficulty:
        scenarios = [s for s in scenarios if s.difficulty == difficulty]
    return scenarios


def _run_scenario_best(
    scenario: Scenario,
    agent_factory: Callable[[], Any],
    samples: int,
    workdir: Optional[str],
    **eval_kwargs: Any,
) -> tuple:
    """Run *scenario* ``samples`` times, returning best + pass@k summary."""
    if samples <= 1:
        evaluator = ScenarioEvaluator(workdir=workdir, **eval_kwargs)
        result = evaluator.run_scenario(scenario, agent_factory)
        evaluator.cleanup()
        return result, None
    out = run_pass_at_k(
        scenario,
        agent_factory,
        n=samples,
        k=1,
        workdir=workdir,
        **eval_kwargs,
    )
    # Best-of-n candidate result for regression comparison: pass if any pass.
    # Build a *clean* aggregate via dataclasses.replace instead of mutating
    # ``results[0]`` in place — in-place mutation corrupts the per-sample
    # records carried in the pass@k output (their own status fields would no
    # longer describe what actually happened in that sample).
    results = out["results"]
    any_pass = any(r.status == "pass" for r in results)
    first_error = next((r for r in results if r.status == "error"), None)
    best_status = "pass" if any_pass else (first_error.status if first_error else "fail")
    best_result = dataclasses.replace(results[0], status=best_status)
    return best_result, out


def _run(
    *,
    agent_factory: Callable[[], Any],
    scenarios: List[Scenario],
    samples: int,
    workdir: Optional[str],
    **eval_kwargs: Any,
) -> Dict[str, Any]:
    """Execute the selected scenarios and return report data."""
    best_results = []
    passatk = []
    evaluator = ScenarioEvaluator(workdir=workdir, **eval_kwargs)
    for scenario in scenarios:
        best, stats = _run_scenario_best(
            scenario, agent_factory, samples=samples, workdir=workdir, **eval_kwargs
        )
        best_results.append(best)
        passatk.append(stats)
    evaluator.cleanup()
    summary = evaluator.get_summary(best_results)
    return {
        "best_results": best_results,
        "passatk": passatk,
        "summary": summary,
    }


def _print_report(report: Dict[str, Any], samples: int) -> None:
    summary = report["summary"]
    print(f"\nResults ({samples} sample(s) per scenario):")
    print(f"  total   : {summary['total']}")
    print(f"  passed  : {summary['passed']}")
    print(f"  failed  : {summary['failed']}")
    print(f"  errors  : {summary['errors']}")
    print(f"  pass rate: {summary['pass_rate']:.1%}")
    print(
        f"  metrics : edit_accuracy={summary.get('edit_accuracy', 0):.1%}, "
        f"malformed_tool_rate={summary.get('malformed_tool_call_rate', 0):.1%}, "
        f"verify_pass_rate={summary.get('verification_pass_rate', 0):.1%}, "
        f"tokens=({summary.get('total_prompt_tokens', 0)}p/{summary.get('total_completion_tokens', 0)}c), "
        f"avg_prefill_ms={summary.get('avg_prefill_latency_ms', 0):.1f}"
    )
    if samples > 1:
        print("  pass@k  :")
        for entry in report["passatk"]:
            if entry:
                print(
                    f"    {entry['scenario']:<32s} pass@k={entry['pass_at_k']:.2f} "
                    f"({entry['c']}/{entry['n']})"
                )


def _add_eval_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--seed",
        type=int,
        default=os.getenv("CODINGAGENT_EVAL_SEED") or None,
        help="Deterministic evaluation seed (or CODINGAGENT_EVAL_SEED)",
    )
    parser.add_argument(
        "--deterministic",
        action="store_true",
        help="Use a fixed hash seed and request deterministic agent behavior",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.core.evaluation",
        description="CodingAgent scenario evaluation framework.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_p = sub.add_parser("list", help="List available scenarios")
    list_p.add_argument("--category", default=None)
    list_p.add_argument("--difficulty", default=None)

    run_p = sub.add_parser("run", help="Run scenarios and report results")
    run_p.add_argument("--agent", default="default", help="module:callable factory")
    run_p.add_argument(
        "--scenarios", nargs="*", default=None, help="Scenario names to run"
    )
    run_p.add_argument("--category", default=None)
    run_p.add_argument("--difficulty", default=None)
    run_p.add_argument("--samples", type=int, default=1, help="Attempts per scenario")
    run_p.add_argument("--workdir", default=None, help="Working directory for runs")
    run_p.add_argument("--output", default=None, help="Write JSON report here")
    run_p.add_argument(
        "--baseline", default=None, help="Baseline JSON; exit 1 on regression"
    )
    _add_eval_flags(run_p)

    save_p = sub.add_parser("baseline-save", help="Run and save a golden baseline")
    save_p.add_argument("--agent", default="default", help="module:callable factory")
    save_p.add_argument(
        "--scenarios", nargs="*", default=None, help="Scenario names to run"
    )
    save_p.add_argument("--category", default=None)
    save_p.add_argument("--difficulty", default=None)
    save_p.add_argument("--samples", type=int, default=1)
    save_p.add_argument("--workdir", default=None)
    save_p.add_argument("--output", required=True, help="Baseline JSON path")
    save_p.add_argument("--metadata", nargs="*", default=[], help="k=v run metadata")
    _add_eval_flags(save_p)

    sw = sub.add_parser("swebench", help="Run SWE-bench style instances")
    sw.add_argument("--source", required=True, help="Instances JSON/JSONL/dir")
    sw.add_argument("--agent", default="default", help="module:callable factory")
    sw.add_argument("--limit", type=int, default=None, help="Run first N instances")
    sw.add_argument("--workdir", default=None)
    sw.add_argument("--output", default=None, help="Write JSON report here")
    sw.add_argument(
        "--baseline", default=None, help="Baseline JSON; exit 1 on regression"
    )
    _add_eval_flags(sw)

    cp = sub.add_parser("compare", help="Compare multiple models on the same suite")
    cp.add_argument(
        "--model",
        action="append",
        required=True,
        metavar="LABEL=FACTORY",
        help="label=module:callable factory (repeatable)",
    )
    cp.add_argument("--scenarios", nargs="*", default=None)
    cp.add_argument("--category", default=None)
    cp.add_argument("--difficulty", default=None)
    cp.add_argument("--samples", type=int, default=1)
    cp.add_argument("--workdir", default=None)
    cp.add_argument("--output", default=None, help="Write JSON comparison report here")
    _add_eval_flags(cp)

    pc = sub.add_parser(
        "protocol-check",
        help="Check a SWE-bench comparison manifest, false-success gate and speed eligibility",
    )
    pc.add_argument("--manifest", required=True, help="Frozen protocol manifest JSON")
    pc.add_argument("--results", required=True, help="Redacted trial report JSON")
    pc.add_argument("--json", action="store_true", help="Print verdict as JSON")

    bd = sub.add_parser(
        "bench-diff",
        help="Compare a baseline and candidate run (exit 0 improved, 1 regressed, 2 noise, 3 error)",
    )
    bd.add_argument("baseline", help="Baseline JSON file or directory containing one")
    bd.add_argument("candidate", help="Candidate JSON file or directory containing one")
    bd.add_argument(
        "--threshold",
        type=float,
        default=0.02,
        help="Minimum pass-rate delta to classify as improved/regressed (default: 0.02)",
    )
    bd.add_argument("--json", action="store_true", help="Print verdict as JSON")
    return parser


def _cmd_list(args: argparse.Namespace) -> int:
    scenarios = _select_scenarios(
        category=args.category, difficulty=args.difficulty
    )
    for s in scenarios:
        print(
            f"{s.name:<30s} [{s.category:<20s} {s.difficulty:<8s}] {s.task[:60]}"
        )
    print(f"\n{len(scenarios)} scenarios.")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    eval_kwargs = _eval_kwargs(args)
    factory = _resolve_agent_factory(args.agent, **eval_kwargs)
    scenarios = _select_scenarios(
        names=args.scenarios, category=args.category, difficulty=args.difficulty
    )
    if not scenarios:
        print("No scenarios matched.", file=sys.stderr)
        return 2
    report = _run(
        agent_factory=factory,
        scenarios=scenarios,
        samples=args.samples,
        workdir=args.workdir,
        **eval_kwargs,
    )
    _print_report(report, args.samples)
    if args.output:
        _write_report(args.output, report, args)
    if args.baseline:
        baseline = regression.load_baseline(args.baseline)
        if baseline is None:
            print(f"Baseline not found or corrupt: {args.baseline}", file=sys.stderr)
            return 2
        comparison = regression.compare_baseline(
            baseline, report["best_results"]
        )
        print("\nBaseline comparison:")
        print(f"  regressed: {comparison['regressed'] or 'none'}")
        print(f"  missing  : {comparison.get('missing') or 'none'}")
        print(f"  improved : {comparison['improved'] or 'none'}")
        if comparison["got_regressions"]:
            print("  -> REGRESSION DETECTED (exit 1)")
            return 1
    return 0


def _write_report(path: str, report: Dict[str, Any], args: argparse.Namespace) -> None:
    from datetime import datetime

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "created_at": datetime.now().isoformat(),
        "request": {
            "agent": args.agent,
            "samples": args.samples,
            "seed": getattr(args, "seed", None),
            "deterministic": bool(getattr(args, "deterministic", False)),
            "scenarios": [r.scenario_name for r in report["best_results"]],
        },
        "summary": report["summary"],
        "results": [
            {
                "scenario_name": r.scenario_name,
                "status": r.status,
                "duration_seconds": r.duration_seconds,
                "error": r.error,
                "verification_output": r.verification_output,
            }
            for r in report["best_results"]
        ],
    }
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Report written to {out}")


def _cmd_baseline_save(args: argparse.Namespace) -> int:
    eval_kwargs = _eval_kwargs(args)
    factory = _resolve_agent_factory(args.agent, **eval_kwargs)
    scenarios = _select_scenarios(
        names=args.scenarios, category=args.category, difficulty=args.difficulty
    )
    if not scenarios:
        print("No scenarios matched.", file=sys.stderr)
        return 2
    report = _run(
        agent_factory=factory,
        scenarios=scenarios,
        samples=args.samples,
        workdir=args.workdir,
        **eval_kwargs,
    )
    _print_report(report, args.samples)
    metadata: Dict[str, Any] = {
        "seed": eval_kwargs["seed"],
        "deterministic": eval_kwargs["deterministic"],
    }
    for kv in args.metadata:
        if "=" in kv:
            k, _, v = kv.partition("=")
            metadata[k.strip()] = v.strip()
    path = regression.save_baseline(
        args.output,
        report["best_results"],
        summary=report["summary"],
        metadata=metadata,
    )
    print(f"Baseline saved to {path}")
    return 0


def _cmd_swebench(args: argparse.Namespace) -> int:
    from src.core.evaluation.swebench import SWEBenchRunner, load_instances

    eval_kwargs = _eval_kwargs(args)
    factory = _resolve_agent_factory(args.agent, **eval_kwargs)
    instances = load_instances(args.source)
    if args.limit is not None:
        instances = instances[: args.limit]
    if not instances:
        print("No SWE-bench instances to run.", file=sys.stderr)
        return 2

    runner = SWEBenchRunner(workdir=args.workdir, **eval_kwargs)
    results = []
    try:
        for instance in instances:
            result = runner.run_instance(instance, factory)
            results.append(result)
            print(
                f"  {result['scenario_name']:<40s} {result['status']:<6s}"
            )
    finally:
        runner.cleanup()
    summary = SWEBenchRunner.summarize(results)
    print(
        f"\nSummary: {summary['passed']}/{summary['total']} passed "
        f"({summary['pass_rate']:.1%}); {summary['errors']} errors"
    )

    if args.output:
        from datetime import datetime

        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "created_at": datetime.now().isoformat(),
            "kind": "swebench",
            "request": eval_kwargs,
            "summary": summary,
            "results": results,
        }
        out.write_text(
            json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"Report written to {out}")

    if args.baseline:
        baseline = regression.load_baseline(args.baseline)
        if baseline is None:
            print(f"Baseline not found or corrupt: {args.baseline}", file=sys.stderr)
            return 2
        comparison = regression.compare_baseline(baseline, results)
        print("\nBaseline comparison:")
        print(f"  regressed: {comparison['regressed'] or 'none'}")
        print(f"  missing  : {comparison.get('missing') or 'none'}")
        print(f"  improved : {comparison['improved'] or 'none'}")
        if comparison["got_regressions"]:
            print("  -> REGRESSION DETECTED (exit 1)")
            return 1
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    eval_kwargs = _eval_kwargs(args)
    from src.core.evaluation.compare import (
        _print_comparison,
        compare_models,
        run_models,
        save_comparison,
    )

    factories: Dict[str, Any] = {}
    for entry in args.model:
        label, sep, spec = entry.partition("=")
        if not sep or not label:
            label, spec = spec or entry, entry
        factories[label] = _resolve_agent_factory(spec, **eval_kwargs)

    scenarios = _select_scenarios(
        names=args.scenarios, category=args.category, difficulty=args.difficulty
    )
    runs = run_models(
        factories, scenarios, samples=args.samples, workdir=args.workdir, **eval_kwargs
    )
    comparison = compare_models(runs)
    _print_comparison(comparison, runs)
    if args.output:
        path = save_comparison(args.output, runs, comparison, metadata=eval_kwargs)
        print(f"Comparison report written to {path}")
    return 0


def _cmd_protocol_check(args: argparse.Namespace) -> int:
    from src.core.evaluation.comparison_protocol import validate_protocol_report

    def _load(path: str, label: str) -> Dict[str, Any] | None:
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Cannot read {label} {path}: {exc}", file=sys.stderr)
            return None
        if not isinstance(doc, dict):
            print(f"{label} must contain a JSON object: {path}", file=sys.stderr)
            return None
        return doc

    manifest = _load(args.manifest, "protocol manifest")
    report = _load(args.results, "trial report")
    if manifest is None or report is None:
        return 2

    verdict = validate_protocol_report(manifest, report)
    if getattr(args, "json", False):
        print(json.dumps(verdict.to_dict(), indent=2, ensure_ascii=False))
    else:
        state = "ELIGIBLE" if verdict.speed_eligible else "BLOCKED"
        print(f"Comparison protocol gate: {state}")
        for name, passed in sorted(verdict.checks.items()):
            print(f"  {name}: {'ok' if passed else 'FAIL'}")
        print(
            f"  false_successes={verdict.false_successes} "
            f"unbacked_successes={verdict.unbacked_successes} "
            f"fault_trials={verdict.fault_trials} model_trials={verdict.model_trials}"
        )
        for issue in verdict.issues[:5]:
            print(f"  issue: {issue}")
    return 0 if verdict.speed_eligible else 1


def _cmd_bench_diff(args: argparse.Namespace) -> int:
    base_doc = regression.load_run_doc(args.baseline)
    if base_doc is None:
        print(f"Baseline not found or malformed: {args.baseline}", file=sys.stderr)
        return regression.EXIT_ERROR
    cand_doc = regression.load_run_doc(args.candidate)
    if cand_doc is None:
        print(f"Candidate not found or malformed: {args.candidate}", file=sys.stderr)
        return regression.EXIT_ERROR

    verdict = regression.diff_runs(
        base_doc, cand_doc, threshold=float(args.threshold)
    )
    if getattr(args, "json", False):
        print(json.dumps(verdict.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(
            f"\nBenchmark Diff Verdict: {verdict.verdict.upper()} (exit {verdict.exit_code})"
        )
        print(
            f"  Baseline  : {verdict.baseline_passed}/{verdict.baseline_total} "
            f"({verdict.baseline_pass_rate:.1%})"
        )
        print(
            f"  Candidate : {verdict.candidate_passed}/{verdict.candidate_total} "
            f"({verdict.candidate_pass_rate:.1%})"
        )
        print(
            f"  Delta     : {verdict.pass_rate_delta:+.1%} (threshold ±{verdict.threshold:.1%})"
        )
        if verdict.hard_regressions:
            print(f"  Regressed : {', '.join(verdict.hard_regressions)}")
        if verdict.improvements:
            print(f"  Improved  : {', '.join(verdict.improvements)}")
        if verdict.missing_scenarios:
            print(f"  Missing   : {', '.join(verdict.missing_scenarios)}")
        if verdict.duration_delta_seconds is not None:
            print(f"  Duration  : {verdict.duration_delta_seconds:+.2f}s")
        if verdict.tokens_delta is not None:
            print(f"  Tokens    : {verdict.tokens_delta:+,d}")
        if verdict.tool_calls_delta is not None:
            print(f"  Tool calls: {verdict.tool_calls_delta:+,d}")
    return verdict.exit_code


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "list":
        return _cmd_list(args)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "baseline-save":
        return _cmd_baseline_save(args)
    if args.command == "swebench":
        return _cmd_swebench(args)
    if args.command == "compare":
        return _cmd_compare(args)
    if args.command == "protocol-check":
        return _cmd_protocol_check(args)
    if args.command == "bench-diff":
        return _cmd_bench_diff(args)
    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":
    sys.exit(main())

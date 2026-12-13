# CodingAgent active tasklist

The [consolidated development plan](plan/2026-12-12-consolidated-development-plan.md)
is the single active backlog, including the disposition of earlier audit IDs.
`docs/SPEC.md` defines mandatory invariants. Completion needs current source and
tests; historical “DONE” rows are not release evidence.

| Order | Task | State |
| --- | --- | --- |
| 0 | DP-0: documentation/test freshness, release validation, pushed CI | Complete — commit `5552360`, [CI 49000143408](https://github.com/tann200/CodingAgent/actions/runs/49000143408) green |
| 1 | DP-1: config callback ownership and shutdown deregistration | Complete — commit `0530f25`, [CI 49011849558](https://github.com/tann200/CodingAgent/actions/runs/49011849558) green |
| 2 | DP-2: session/run-scoped pending-gate cancellation | Complete — commit `0530f25`, [CI 49011849558](https://github.com/tann200/CodingAgent/actions/runs/49011849558) green |
| 3 | DP-3: bounded async bridge/orchestrator teardown | Complete — CI run 49013073613 green |
| 4 | DP-4: explicit development fallback and visible production startup failure | Complete — CI run 49045999975 |
| 5 | DP-5: polyglot verifier alignment and interpretable live results | Open |
| 6 | DP-6: durable revision/evidence-bound task recovery in SQLite | Open |
| 7 | DP-7: revision-aware revert/conflicts and explicit journal scope | Open |
| 8 | DP-8: repository-context freshness and valid retrieval measurements | Open |
| 9 | DP-9: cohesive TUI controllers and measured runtime cost | Open |
| 10 | DP-10: inherited-finding revalidation, classifier/log/global-state cleanup | Open |
| 11 | DP-11: Windows/WSL2/Linux policy/parity assurance (previous B1) | Deferred / host-blocked |
| 12 | DP-12: broader providers, external channels, peer trials and usability study | Prerequisite/authorization-blocked |

The [December 12 audit](audit/2026-12-12-full-stack-and-tui-audit.md) records
current scoped findings. The [December 10 audit](audit/2026-12-10-full-engineering-audit.md)
remains frozen. [Historical task history](archive/TASKLIST-through-2026-12-12.md)
is retained for traceability, not used as a current status dashboard.

## Validation commands

```bash
python -m pytest tests/unit tests/integration tests/integration_real \
  tests/acceptance tests/e2e tests/benchmarks \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
python -m ruff check src tests tui --select=E,F,W --ignore=E501
python -m ruff check src tests tui --isolated --select=F821 --no-cache
python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent \
  --disable-error-code=import-untyped --no-error-summary
```

See [shared exercises](../tests/exercises/README.md) for the separately opted-in
live CLI/TUI matrix. No platform, provider, performance or production-readiness
claim follows from offline passes alone.

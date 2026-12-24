# Context-retrieval overhead on a real workspace (DP-8 freshness slice)

**2026-12-17, Windows host, repo `CodingAgent` as the measured workspace.**
Same procedure as the [DP-8a measurement](2026-12-16-context-overhead-real-workspace.md):
`scripts/measure_context_overhead.py --workspace .` copies the workspace into a
temporary directory (excluding `.git`, `.venv`, `node_modules`, caches and the
agent context dir), cold-builds the index there, and queries retrieval with
names derived from the built index. The source repository is never written to.

Run after the DP-8 freshness slice (LSP pull-query stale-document re-sync,
external-delete document close, deterministic single-`stat` workspace revision
hash). It confirms the added per-query `stat()` guards and the revision-hash
change introduce no measurable retrieval overhead on this host.

Raw output: [2026-12-17-context-overhead-real-workspace-dp8.json](2026-12-17-context-overhead-real-workspace-dp8.json)

| Class | Samples | p95 (sweep, ms) | Recall |
|---|---:|---:|---:|
| cold_index_build (972 files) | 3 | 6754.2 | n/a |
| symbol_lookup (25 real symbols) | 3 | 795.5 | 1.0 |
| references (25 real symbols) | 3 | 21738.5 | 1.0 |
| test_selection (5 real modules) | 3 | 223.2 | 1.0 |

Comparable to the 2026-12-16 DP-8a run on the same host (6877.8 / 847.5 /
20917.4 / 303.2 ms); differences are within run-to-run noise. Observations for
this host only; not SLAs. The run exits non-zero if a class has zero successes
or symbol recall < 1.0; this run exited 0.

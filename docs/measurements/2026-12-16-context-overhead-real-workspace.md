# Context-retrieval overhead on a real workspace (DP-8a)

**2026-12-16, Windows host, repo `CodingAgent` as the measured workspace.**
`scripts/measure_context_overhead.py --workspace .` copies the workspace into a
temporary directory (excluding `.git`, `.venv`, `node_modules`, caches and the
agent context dir), cold-builds the index there, and queries retrieval with
names derived from the built index. The source repository is never written to.

Raw output: [2026-12-16-context-overhead-real-workspace.json](2026-12-16-context-overhead-real-workspace.json)

| Class | Samples | p95 (sweep, ms) | Recall |
|---|---:|---:|---:|
| cold_index_build (966 files) | 3 | 6877.8 | n/a |
| symbol_lookup (25 real symbols) | 3 | 847.5 | 1.0 |
| references (25 real symbols) | 3 | 20917.4 | 1.0 |
| test_selection (5 real modules) | 3 | 303.2 | 1.0 |

Observations for this host only; not SLAs. The references sweep is the most
expensive class because `find_references` scans file contents per query. Error
samples are counted but excluded from latency; the run exits non-zero if a class
has zero successes or symbol recall < 1.0.

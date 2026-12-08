"""Single source of truth for routing thresholds (audit item 2.7).

All routing modules import their caps/limits here instead of inlining magic
numbers, so each threshold is defined exactly once.  Keep this module free of
runtime side effects — it only declares constants used by the routers.
"""

# ── planning budget ──
MAX_ROUNDS_PLANNING = 15  # force-end after this many planning rounds

# ── outer graph-loop budget (WR-2) ──
MAX_GRAPH_ROUNDS = 20  # default bound on consecutive graph rounds per turn (max_graph_rounds config)

#!/usr/bin/env python3
"""CI budget gate: enforce xfail/xpass and skip budgets on a pytest run.

Reads the captured stdout of a pytest execution (the CI unit-tests job tees
it to ``unit_pytest_output.txt``) and fails when the number of xfail/xpassed
or skipped results exceeds the budgets pinned below.  The budgets are
ratchets: ``tests/unit/test_quality_gate_pins.py`` pins the exact values, so
changing a budget here requires a deliberate two-file edit in the same commit
that justifies it.

Usage:
    python scripts/check_test_budget.py <pytest_output_file>

Exit codes: 0 = within budget, 1 = budget exceeded or file unreadable,
2 = usage error.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# Pinned by tests/unit/test_quality_gate_pins.py -- change both together.
_MAX_XFAIL = 10  # xfail + xpass combined (IMPL-Q2)
# Skip budget (DP-14): baseline 51 skipped on the Windows unit suite
# (2026-12-23) plus a 5-skip platform margin for ubuntu CI (Windows-only
# skipif tests add skips there; symlink support differences move the other
# way).  Tighten to the ubuntu-confirmed number after the first green run.
_MAX_SKIP = 56

_COUNT_PATTERNS = {
    "xfailed": re.compile(r"(\d+)\s+xfailed\b"),
    "xpassed": re.compile(r"(\d+)\s+xpassed\b"),
    "skipped": re.compile(r"(\d+)\s+skipped\b"),
}


def parse_counts(text: str) -> dict[str, int]:
    """Return the last-occurrence count for each budgeted result category.

    pytest prints the final summary line last, so the last match is the run
    summary even when earlier test output mentions these words.
    """
    counts: dict[str, int] = {}
    for name, pattern in _COUNT_PATTERNS.items():
        matches = pattern.findall(text)
        counts[name] = int(matches[-1]) if matches else 0
    return counts


def check_budgets(text: str) -> tuple[bool, str]:
    """Compare parsed counts against the pinned budgets; return (ok, report)."""
    counts = parse_counts(text)
    xfail_total = counts["xfailed"] + counts["xpassed"]
    lines = [
        f"xfail: {counts['xfailed']}, xpass: {counts['xpassed']}, "
        f"total: {xfail_total} (budget: {_MAX_XFAIL})",
        f"skipped: {counts['skipped']} (budget: {_MAX_SKIP})",
    ]
    ok = True
    if xfail_total > _MAX_XFAIL:
        ok = False
        lines.append(
            f"ERROR: xfail+xpass count ({xfail_total}) exceeds budget "
            f"({_MAX_XFAIL}). Resolve stale xfails before merging."
        )
    if counts["skipped"] > _MAX_SKIP:
        ok = False
        lines.append(
            f"ERROR: skip count ({counts['skipped']}) exceeds budget "
            f"({_MAX_SKIP}). Remove the skip, or raise _MAX_SKIP deliberately "
            "in check_test_budget.py and test_quality_gate_pins.py in the "
            "same commit."
        )
    return ok, "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} <pytest_output_file>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"ERROR: cannot read {path}: {exc}", file=sys.stderr)
        return 1
    ok, report = check_budgets(text)
    print(report)
    if not ok:
        return 1
    print("budget gate OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

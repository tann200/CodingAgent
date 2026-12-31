"""Q7: `codingagent quality` — the one-page health report of a project's
tests.  Read only: it scans the test files, it never writes and it never
runs a test.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def run_quality(args: argparse.Namespace) -> int:
    from src.core.quality.health import quality_page

    target = str(getattr(args, "target", None) or getattr(args, "workdir", None) or ".")
    folder = Path(target)
    if not folder.is_dir():
        print(f"{target} is not a folder.", file=sys.stderr)
        return 2
    print(quality_page(folder))
    return 0

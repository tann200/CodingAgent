"""``codingagent ci report PATH`` — the same overview a person sees.

The agent gets the ``test_report`` tool (CI-3); a person gets this command.
It reads a CI test report from a folder, one file or a zip and prints the
overview: every total, the failure groups largest first, and what to do
now.  ``--json`` gives the data as JSON instead.

Written from the public pattern of the other ``codingagent`` subcommands
(``skill``, ``doctor``, ``context-report``); the report itself is read by
``src.core.ci`` so the command and the tool can never disagree.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict


def run_ci(args: argparse.Namespace) -> int:
    """Run the ``ci`` subcommand.  Returns the process exit code."""
    action = getattr(args, "ci_action", None)
    if action is None:
        print(
            "Usage: codingagent ci report PATH [--json]\n"
            "\n"
            "  PATH  a folder, one junit*.xml file, or a zip of a CI test report.",
            file=sys.stderr,
        )
        return 2
    if action != "report":
        print(
            f"Unknown ci action {action!r}. Run: codingagent ci report PATH [--json]",
            file=sys.stderr,
        )
        return 2

    path = getattr(args, "path", None)
    if not path:
        print(
            "Usage: codingagent ci report PATH [--json]\n"
            "\n"
            "  PATH  a folder, one junit*.xml file, or a zip of a CI test report.",
            file=sys.stderr,
        )
        return 2

    from src.tools.ci_tools import render_overview, test_report

    result: Dict[str, Any] = test_report(str(path))
    if result.get("status") == "error":
        print(result.get("error", "The report could not be read."), file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_overview(result))
    return 0

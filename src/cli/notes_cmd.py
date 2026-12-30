"""``codingagent notes`` — show the test notes of the last run (S4).

The notes are written after every run with changed source, in
``.codingAgent/test-notes/<task>.md``; this command shows the last one, in
its own words or in the format of Jira.  It mirrors the TUI ``/notes``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from src.cli._helpers import resolve_workdir


def run_notes(args: Any) -> int:
    workdir = resolve_workdir(getattr(args, "workdir", None))
    as_jira = getattr(args, "jira", False)

    from src.core.security.change_review.test_notes import jira_text, read_latest

    text = read_latest(Path(workdir))
    if text is None:
        print(
            "No test notes yet: run a task that changes source in this project first.",
            file=sys.stderr,
        )
        return 1
    print(jira_text(text) if as_jira else text)
    return 0

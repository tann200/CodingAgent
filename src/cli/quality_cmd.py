"""Q7: `codingagent quality` — the one-page health report of a project's
tests.  Read only: it scans the test files and reads the CI report, it
never writes and it never runs a test.

The target is a project folder (default: the current one) or the address of
one Jenkins build; ``--report`` points the report side at a CI report — a
folder, a junit*.xml file, a zip — and ``--history`` at a folder of earlier
builds to compare it with (CI-6).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.core.ci.jenkins_reader import JenkinsSettings

_ADDRESS = ("http://", "https://")


def _settings_or_stop() -> JenkinsSettings | None:
    """The Jenkins settings, or the message of a missing server (ci_cmd's words)."""
    from src.core.ci.jenkins_reader import load_jenkins_settings

    settings = load_jenkins_settings()
    if not settings.address and not settings.token:
        print(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment.",
            file=sys.stderr,
        )
        return None
    return settings


def run_quality(args: argparse.Namespace) -> int:
    from src.core.quality.health import quality_page

    target = str(getattr(args, "target", None) or getattr(args, "workdir", None) or ".")
    report = str(getattr(args, "report", None) or "").strip() or None
    history = str(getattr(args, "history", None) or "").strip() or None
    folder = Path(target)

    if target.lower().startswith(_ADDRESS):
        # The address of one Jenkins build: read the build, then the report
        # it caches; the test files are the current project's.
        settings = _settings_or_stop()
        if settings is None:
            return 1
        from src.core.ci.jenkins_reader import read_build

        build = read_build(target, settings)
        if build.get("status") != "ok":
            print(str(build.get("error") or "The build could not be read."), file=sys.stderr)
            return 1
        cache = str(build.get("cache_dir") or "")
        if cache and report is None:
            report = cache
        folder = Path(".")
    elif not folder.is_dir():
        print(f"{target} is not a folder.", file=sys.stderr)
        return 2

    print(quality_page(folder, report=report, history=history))
    return 0

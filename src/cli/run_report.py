"""A short report that a headless run leaves for the ticket loop.

The loop does not capture the output of its runs.  It names a file in the
environment instead, and the run writes its answer and changed files there.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Mapping

from src.core.security.redaction import redact_data
from src.tools.tools_config import agent_context_path

RUN_REPORT_ENV = "CODINGAGENT_RUN_REPORT"


def run_report_path(workdir: str) -> Path:
    return agent_context_path(Path(workdir)) / "ticket_run_report.json"


def write_run_report(payload: Mapping[str, Any]) -> None:
    """Write the report when a caller asked for one; never fail the run over it."""
    target = os.environ.pop(RUN_REPORT_ENV, "")
    if not target:
        return
    receipt = payload.get("receipt")
    files = receipt.get("files") if isinstance(receipt, Mapping) else None
    report = {
        "status": str(payload.get("status") or ""),
        "result": str(payload.get("result") or ""),
        "files": [str(name) for name in files] if isinstance(files, list) else [],
    }
    try:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(redact_data(report), ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def take_run_report(workdir: str) -> Dict[str, Any]:
    """Return the report of the last run and remove it; ``{}`` when there is none."""
    path = run_report_path(workdir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    path.unlink(missing_ok=True)
    return data if isinstance(data, dict) else {}


__all__ = ["RUN_REPORT_ENV", "run_report_path", "take_run_report", "write_run_report"]

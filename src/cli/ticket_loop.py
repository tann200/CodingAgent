"""``codingagent ticket-loop`` — the CLI boundary of the ticketing driver.

AU-4 moved the driver to the plugin (``src.plugins.ticketing.driver``).
This module is now the dispatch boundary: it gates the subcommand on the
ticketing plugin being loaded — without it, guidance + exit 1; with it,
the driver runs exactly as before — and re-exports the historical import
paths so existing callers and tests keep working.  The gate is the same
config-level ``plugin_tools`` check the AU-3 seam uses (one config
decides both the tool vocabulary and the driver).
"""

from __future__ import annotations

import os  # noqa: F401 -- re-exported: callers reach ``ticket_loop.os``
import sys
from typing import Any

from src.plugins.ticketing.driver import (  # noqa: F401 -- historical import paths
    _build_run_cmd,
    _default_spawn,
    _ensure_utf8_stdio,
    _repo_root,
    _restore_after_hard_kill,
    build_planning_prompt,
    build_ticket_prompt,
    derive_bash_allowlist,
    run_ticket_loop as _run_driver,
)
from src.tools._todo_tickets import ticketing_plugin_enabled

_GUIDANCE = (
    "ticket-loop requires the ticketing plugin: add "
    "\"src.plugins.ticketing\" to the \"plugin_tools\" config key "
    "(e.g. in .codingAgent/config.json), then re-run."
)


def run_ticket_loop(args: Any, **kwargs: Any) -> int:
    """Gated entry point: the ticketing plugin must be loaded (AU-4).

    Without the plugin the driver's ticket vocabulary does not exist
    (AU-3's plain-string-only mode), so the subcommand explains the gate
    instead of running against a ledger it cannot validate.  ``kwargs``
    (e.g. the test seam ``spawn_fn``) forward to the driver untouched.
    """
    if not ticketing_plugin_enabled():
        print(_GUIDANCE, file=sys.stderr)
        return 1
    return _run_driver(args, **kwargs)

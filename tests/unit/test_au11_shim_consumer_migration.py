"""tests/unit/test_au11_shim_consumer_migration.py — AU-11: the last CLI shim
consumer moves to the plugin surface.

AU-2 kept a PEP 562 deprecation shim in ``_todo_tickets`` for the CLI
consumers until AU-4 (driver migration + CLI gate); AU-4 closed, and the
last remaining production consumer was ``src/cli/ticket_plan.py``'s
``validate_ticket_schema`` import (the AU-2 deferral note named
``ticket_plan.py`` — ``ticket_loop.py`` and ``ticket_progress.py`` import
native names only).  This slice switches it to the plugin surface — the
shim's own warning message: "import from the plugin surface instead" — and
pins that no production module imports a moved name from ``_todo_tickets``
any more.  The shim itself stays for its intended purpose (external/test
consumers): AU-2's identity and deprecation tests in
``test_plugins_ticketing_schema.py`` keep it pinned.
"""

from __future__ import annotations

import ast
import importlib
import warnings
from pathlib import Path

# The six names the AU-2 shim resolves through PEP 562 ``__getattr__``.
SHIMMED_NAMES = frozenset(
    {
        "VALID_RESEARCH_MODES",
        "assign_ticket_ids",
        "normalize_ticket_step",
        "validate_ticket_schema",
        "_parse_lenient_ticket_json",
        "_repair_corrupted_ticket",
    }
)


def test_ticket_plan_schema_validator_resolves_to_plugin_without_warning() -> None:
    import src.cli.ticket_plan as ticket_plan

    from src.plugins.ticketing.schema import validate_ticket_schema as plugin_validator

    # Identity: the CLI must use the plugin function (the shim resolves to
    # the same object, so identity alone is not the discriminator — the
    # warning capture below is).
    assert ticket_plan.validate_ticket_schema is plugin_validator

    # A fresh import of the CLI module must not trigger the shim's
    # ``__getattr__`` (which warns).  Before the migration, ticket_plan.py
    # imported ``validate_ticket_schema`` from ``_todo_tickets`` and this
    # reload captured the DeprecationWarning.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        importlib.reload(ticket_plan)
    deprecations = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert not deprecations, (
        "ticket_plan still resolves a moved name via the shim: "
        f"{[str(w.message) for w in deprecations]}"
    )


def test_no_production_module_imports_shimmed_names() -> None:
    # Static (AST) scan: no module under src/ or tui/tui_src/ — the shim
    # module itself excluded — may import one of the six moved names from
    # ``src.tools._todo_tickets``.  Consumers must use the plugin surface
    # (``src.plugins.ticketing.schema`` / ``.repair``) or the ``src.tools``
    # public re-export.
    repo_root = Path(__file__).resolve().parents[2]
    offenders: list[tuple[str, list[str]]] = []
    for root_name in ("src", "tui/tui_src"):
        root = repo_root / root_name
        for path in sorted(root.rglob("*.py")):
            if path.name == "_todo_tickets.py":
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, OSError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom):
                    continue
                if node.module != "src.tools._todo_tickets":
                    continue
                hit = sorted({alias.name for alias in node.names} & SHIMMED_NAMES)
                if hit:
                    offenders.append((f"{root_name}/{path.relative_to(root)}", hit))
    assert not offenders, f"shim consumers remain: {offenders}"

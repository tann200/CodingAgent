"""Config manifest for the ticketing plugin (AU-1).

The manifest is the plugin's self-description: the config key that loads
it, its entry point, and the permissions its tools declare at definition
time.  ``tests/unit/test_plugins_ticketing_skeleton.py`` pins the
manifest against the loader contract, so a manifest that drifts from the
registry fails the suite, not a run.
"""

from __future__ import annotations

from typing import Any, Dict

#: The plugin's self-description.  ``permissions`` maps tool name to the
#: ``PermissionKind`` value the tool declares; the skeleton test checks
#: the two stay in sync with the registry after a config load.
PLUGIN_MANIFEST: Dict[str, Any] = {
    "name": "ticketing",
    "version": 1,
    "config_key": "plugin_tools",
    "entry": "src.plugins.ticketing",
    "description": (
        "Ticket-surface plugin: read-only access to the workspace todo "
        "ledger.  The schema/repair migration (AU-2), the todo_tools "
        "import seam (AU-3), and the driver migration (AU-4) build on "
        "this surface."
    ),
    "permissions": {
        "ticket_status": "ReadFile",
    },
}

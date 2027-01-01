"""Ticketing plugin entry point (AU-1).

Exposes the plugin surface: the config manifest and the ``@tool``-decorated
functions the registry discovers with ``origin="plugin"`` when the
``plugin_tools`` config names this module.
"""

from src.plugins.ticketing.manifest import PLUGIN_MANIFEST
from src.plugins.ticketing.tools import ticket_status

__all__ = ["PLUGIN_MANIFEST", "ticket_status"]

"""In-repo plugins (AU-1).

A plugin is a package under this directory that the tool registry loads
through the ``plugin_tools`` config key: each dotted module path named
there is discovered with ``origin="plugin"`` at startup
(``ToolRegistry.discover_module_name``), subject to the plugin-tool cap
and the builtin-conflict rejection.

Contract:

- entry point: the package ``__init__`` exposes the plugin surface —
  ``PLUGIN_MANIFEST`` and the ``@tool``-decorated functions;
- permissions: every tool declares ``permission_kind`` at definition
  time (public ``src.tools`` surface); the registry records it at
  discovery — permission registration at load;
- no private cross-boundary imports: a plugin imports the public
  ``src.tools`` surface, never another subsystem's underscore modules
  (AU-4 pins this rule for the driver migration).
"""

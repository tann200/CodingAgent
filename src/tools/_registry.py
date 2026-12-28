"""Portable ToolRegistry with auto-discovery and plugin support.

This module provides the single source of truth for tool storage.  It
replaces the previously duplicated ``src/tools/registry.py`` (module-level
dict) and the ``ToolRegistry`` class embedded in ``orchestrator.py``.

Both old consumers continue to work — the orchestrator's ``ToolRegistry``
class is now a thin wrapper that delegates here.

Quick start for external projects::

    from src.tools._registry import ToolRegistry, build_registry

    registry = build_registry(working_dir="/path/to/project")
    result = registry.call("read_file", path="src/main.py")

Adding a custom tool without modifying any core file::

    import my_module          # contains @tool-decorated functions
    registry.discover(my_module)
"""

from __future__ import annotations

import functools
import importlib
import inspect
import logging
import os
import pkgutil
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.tools._tool import TOOL_ATTR, ToolDefinition, PermissionKind

logger = logging.getLogger(__name__)

# P2-6: Maximum number of *plugin* tools that may be registered in a single
# ToolRegistry instance.  Builtins and aliases are never counted against this
# cap.  Override via the TOOL_POOL_MAX_PLUGINS environment variable.
_DEFAULT_MAX_PLUGIN_TOOLS: int = 50

# Modules that require optional dependencies.
# ImportError on these is logged at DEBUG level rather than failing startup
# to avoid alarming users who have not installed the optional extra.
_OPTIONAL_MODULES: frozenset[str] = frozenset()


@functools.lru_cache(maxsize=1)
def _builtin_module_names() -> List[str]:
    """Auto-discover built-in ``@tool`` modules under the ``src.tools`` package.

    Returns every public module (no ``_`` prefix, not ``__init__``) in the
    package, sorted for determinism (TW-5).  Adding a new ``@tool`` module
    under ``src/tools`` therefore registers automatically instead of requiring
    an edit to a hand-maintained list.  Private ``_*`` helper modules and the
    ``toolsets`` subpackage are excluded — tool definitions register once
    through their stable public surface (e.g. ``file_tools`` re-exports
    ``_file_io``); degradation is per-module in ``discover_module_name``.
    """
    pkg_path = Path(__file__).parent
    names = []
    for _mi in pkgutil.iter_modules([str(pkg_path)]):
        if _mi.ispkg or _mi.name.startswith("_") or _mi.name == "__init__":
            continue
        names.append(f"src.tools.{_mi.name}")
    return sorted(names)

# Built-in aliases: alias_name -> canonical_name (stored in ToolRegistry._aliases)
_BUILTIN_ALIASES: Dict[str, str] = {
    "fs.read": "read_file",
    "fs.write": "write_file",
    "fs.list": "glob",
}


class ToolRegistry:
    """Thread-safe registry of agent tools.

    Supports manual registration (``register()``) and automatic discovery of
    ``@tool``-decorated functions via ``discover(module)``.

    Parameters
    ----------
    max_plugin_tools:
        Maximum number of *plugin* tools (``origin='plugin'``) allowed in
        this registry.  Attempts to register beyond the cap raise
        ``RuntimeError``.  Defaults to the ``TOOL_POOL_MAX_PLUGINS``
        environment variable if set, otherwise ``_DEFAULT_MAX_PLUGIN_TOOLS``
        (50).  Pass ``0`` to disable the cap entirely.
    """

    def __init__(
        self,
        max_plugin_tools: Optional[int] = None,
        working_dir: Optional[str] = None,
    ) -> None:
        self._tools: Dict[str, Dict[str, Any]] = {}
        self._aliases: Dict[str, str] = {}
        self._lock = threading.Lock()
        # TASK-03: track origin ('builtin' or 'plugin') for each registered name
        self._origins: Dict[str, str] = {}
        # P2-6: plugin tool cap
        if max_plugin_tools is None:
            try:
                max_plugin_tools = int(os.environ.get("TOOL_POOL_MAX_PLUGINS", _DEFAULT_MAX_PLUGIN_TOOLS))
            except (ValueError, TypeError):
                max_plugin_tools = _DEFAULT_MAX_PLUGIN_TOOLS
        self._max_plugin_tools: int = max(0, max_plugin_tools)
        self._plugin_count: int = 0
        self.working_dir: Optional[str] = working_dir
        self._orchestrator: Optional[Any] = None
        self._explicit_filter: bool = False

    @property
    def tools(self) -> Dict[str, Dict[str, Any]]:
        """Direct mapping of registered tool entries (compat alias for ``_tools``)."""
        return self._tools

    @tools.setter
    def tools(self, value: Dict[str, Dict[str, Any]]) -> None:
        self._tools = value

    def set_orchestrator(self, orchestrator: Any) -> None:
        """Bind an active orchestrator to this registry for guarded tool execution."""
        with self._lock:
            self._orchestrator = orchestrator

    def get_orchestrator(self) -> Optional[Any]:
        """Return the bound orchestrator, or active orchestrator from ContextVar, or None."""
        with self._lock:
            if self._orchestrator is not None:
                return self._orchestrator
        try:
            from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

            return _ACTIVE_ORCHESTRATOR_VAR.get(None)
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(
        self,
        name: str,
        fn: Callable[..., Any],
        side_effects: Optional[List[str]] = None,
        description: str = "",
        tags: Optional[List[str]] = None,
        origin: str = "builtin",
        schema_visibility: str = "primary",
        tool_meta: Optional[Any] = None,
        permission_kind: Optional[Any] = None,
        schema: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Manually register a callable under *name*.

        Parameters
        ----------
        name:
            The tool name the agent will reference.
        fn:
            The callable to invoke.
        side_effects:
            List of side-effect tokens, e.g. ``["write"]`` or ``["execute"]``.
        description:
            Human-readable description used in the OpenAI function schema.
        tags:
            Toolset membership hints (e.g. ``["coding", "review"]``).
        origin:
            ``'builtin'`` (default), ``'mcp'``, or ``'plugin'``.  Plugin
            registrations that attempt to overwrite a builtin name raise
            ``ValueError`` (TASK-03).
        schema_visibility:
            ``'primary'`` (default) or ``'alias_only'`` (executable, hidden from
            default OpenAI schemas unless explicitly filtered).
        tool_meta:
            Optional ``ToolDefinition`` metadata override.
        permission_kind:
            Optional ``PermissionKind`` override.
        schema:
            Optional JSON schema dict (e.g. MCP tool ``inputSchema``).
        """
        meta_obj = tool_meta if tool_meta is not None else getattr(fn, TOOL_ATTR, None)
        entry: Dict[str, Any] = {
            "fn": fn,
            "side_effects": list(
                side_effects
                if side_effects is not None
                else (getattr(meta_obj, "side_effects", None) or [])
            ),
            "description": (
                description
                or getattr(meta_obj, "description", "")
                or (fn.__doc__ or "").strip().split("\n")[0]
            ),
            "tags": list(
                tags
                if tags is not None
                else (getattr(meta_obj, "tags", None) or [])
            ),
            "name": name,
            "origin": origin,
            "schema_visibility": schema_visibility or getattr(meta_obj, "schema_visibility", "primary"),
        }
        if meta_obj is not None:
            entry["__tool_meta__"] = meta_obj
        if permission_kind is not None:
            entry["permission_kind"] = permission_kind
        elif meta_obj is not None and getattr(meta_obj, "permission_kind", None) is not None:
            entry["permission_kind"] = meta_obj.permission_kind
        if schema is not None:
            entry["schema"] = schema
        if origin == "mcp" and isinstance(entry.get("description"), str):
            from src.core.security.untrusted_envelopes import escape_envelope_closers

            entry["description"] = escape_envelope_closers(entry["description"])[:500]
        # Hold the lock for the entire check-and-register sequence to prevent
        # TOCTOU races between the builtin-conflict check, the plugin/mcp-cap check,
        # and the final write.
        with self._lock:
            existing_origin = self._origins.get(name)

            # TASK-03 / M-H7: Reject plugin or MCP attempts to overwrite builtin names
            if existing_origin == "builtin" and origin in ("plugin", "mcp"):
                raise ValueError(
                    f"{origin.upper()} tool {name!r} conflicts with a built-in tool of the same name. "
                    "Rename the external tool or remove it from your config."
                )

            # P2-6 / M-H7: Enforce external-tool cap across plugin & MCP origins
            if origin in ("plugin", "mcp"):
                is_new_ext = existing_origin not in ("plugin", "mcp")
                if is_new_ext and self._max_plugin_tools > 0 and self._plugin_count >= self._max_plugin_tools:
                    raise RuntimeError(
                        f"ToolPool cap reached: cannot register {origin} tool {name!r} "
                        f"({self._plugin_count}/{self._max_plugin_tools}). Raise TOOL_POOL_MAX_PLUGINS to increase."
                    )

            self._tools[name] = entry
            self._origins[name] = origin
            if origin in ("plugin", "mcp") and existing_origin not in ("plugin", "mcp"):
                self._plugin_count += 1

    def register_definition(
        self, defn: ToolDefinition, origin: str = "builtin"
    ) -> None:
        """Register from a ``ToolDefinition`` (created by ``@tool``)."""
        self.register(
            name=defn.name,
            fn=defn.fn,
            side_effects=defn.side_effects,
            description=defn.description,
            tags=defn.tags,
            origin=origin,
            schema_visibility=getattr(defn, "schema_visibility", "primary"),
        )
        # Store the ToolDefinition on the entry so tool_preflight.py can
        # access validate_args() without re-importing _tool.py at call time.
        with self._lock:
            if defn.name in self._tools:
                self._tools[defn.name]["__tool_meta__"] = defn

    def set_schema_visibility(self, name: str, visibility: str) -> None:
        """Update schema_visibility ('primary' | 'alias_only') on a registered tool."""
        with self._lock:
            if name in self._tools:
                self._tools[name]["schema_visibility"] = visibility

    def alias(self, alias_name: str, canonical_name: str) -> None:
        """Map *alias_name* to an already-registered canonical tool without inflating ``_tools``."""
        with self._lock:
            if canonical_name not in self._tools:
                logger.debug(
                    "alias: canonical tool '%s' not found, skipping", canonical_name
                )
                return
            if alias_name == canonical_name:
                return
            self._aliases[alias_name] = canonical_name

    def resolve_alias(self, name: str) -> str:
        """Return canonical tool name for *name* (or *name* itself)."""
        with self._lock:
            return self._aliases.get(name, name)

    # ------------------------------------------------------------------
    # Auto-discovery
    # ------------------------------------------------------------------

    def discover(self, module: Any, origin: str = "builtin") -> int:
        """Find all ``@tool``-decorated callables in *module* and register them.

        Parameters
        ----------
        module:
            An already-imported Python module object.
        origin:
            ``'builtin'`` (default) or ``'plugin'``.  Plugin tools that share a
            name with an existing builtin raise ``ValueError`` (TASK-03).

        Returns
        -------
        int
            Number of tools discovered and registered.
        """
        count = 0
        for attr_name in dir(module):
            try:
                obj = getattr(module, attr_name, None)
            except Exception:
                continue
            if callable(obj):
                defn: Optional[ToolDefinition] = getattr(obj, TOOL_ATTR, None)
                if defn is None:
                    # Unwrap wrapped or decorated callables (TOOL-C2)
                    try:
                        import inspect
                        unwrapped = inspect.unwrap(obj)
                        defn = getattr(unwrapped, TOOL_ATTR, None)
                    except Exception:
                        defn = None
                if defn is not None and isinstance(defn, ToolDefinition):
                    try:
                        self.register_definition(defn, origin=origin)
                        count += 1
                    except ValueError as conflict_err:
                        logger.warning("discover: %s", conflict_err)
        return count

    def discover_module_name(self, module_name: str, origin: str = "builtin") -> int:
        """Import *module_name* then call ``discover()`` on it.

        Failures in built-in modules fail closed by raising an exception, ensuring
        that missing or broken core tool dependencies prevent startup rather than
        silently degrading into an incomplete live capability set.
        Optional modules declared in ``_OPTIONAL_MODULES`` log at DEBUG level.
        Plugin discovery failures log at WARNING level and return 0.
        """
        try:
            mod = importlib.import_module(module_name)
            return self.discover(mod, origin=origin)
        except ImportError as exc:
            if origin == "builtin" and module_name not in _OPTIONAL_MODULES:
                logger.error(
                    "discover_module_name: could not import built-in '%s': %s",
                    module_name,
                    exc,
                )
                raise RuntimeError(
                    f"Built-in tool module '{module_name}' failed to load: {exc}"
                ) from exc
            _log_level = "debug" if module_name in _OPTIONAL_MODULES else "warning"
            getattr(logger, _log_level)(
                "discover_module_name: could not import '%s': %s", module_name, exc
            )
            return 0
        except Exception as exc:
            if origin == "builtin" and module_name not in _OPTIONAL_MODULES:
                logger.error(
                    "discover_module_name: error in built-in '%s': %s",
                    module_name,
                    exc,
                )
                raise RuntimeError(
                    f"Built-in tool module '{module_name}' failed with error: {exc}"
                ) from exc
            logger.warning("discover_module_name: error in '%s': %s", module_name, exc)
            return 0

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        """Return the tool entry dict (resolving aliases transparently) or *None*."""
        with self._lock:
            entry = self._tools.get(name)
            if entry is not None:
                return entry
            canonical = self._aliases.get(name)
            if canonical and canonical in self._tools:
                aliased = dict(self._tools[canonical])
                aliased["name"] = name
                aliased["canonical_name"] = canonical
                aliased["schema_visibility"] = "alias_only"
                return aliased
            return None

    def deregister(self, name: str) -> bool:
        """Remove a tool from the registry."""
        with self._lock:
            if name in self._tools:
                del self._tools[name]
                prev_origin = self._origins.pop(name, None)
                if prev_origin == "plugin" and self._plugin_count > 0:
                    self._plugin_count -= 1
                return True
            return False

    def get_permission_kind(self, name: str) -> PermissionKind:
        """Return the PermissionKind for *name*, or PermissionKind.NONE if unknown.

        Reads the ``permission_kind`` field from the ToolDefinition attached to
        the tool's function, falling back to NONE for tools that predate TASK-3.
        Also accepts plain-string ``permission_kind`` values stored in LSP-style
        schema dicts.
        """
        entry = self.get(name)
        if entry is None:
            return PermissionKind.NONE
        # Check ToolDefinition attribute (decorator-registered tools)
        fn = entry.get("fn")
        if fn is not None:
            defn: Optional[ToolDefinition] = getattr(fn, TOOL_ATTR, None)
            if defn is None:
                try:
                    import inspect
                    unwrapped = inspect.unwrap(fn)
                    defn = getattr(unwrapped, TOOL_ATTR, None)
                except Exception:
                    defn = None
            if defn is not None:
                return defn.permission_kind
        # Check plain-string field (LSP-style schema dicts)
        raw = entry.get("permission_kind")
        if raw:
            try:
                return PermissionKind(raw)
            except ValueError:
                pass
        return PermissionKind.NONE

    def list(self) -> List[str]:
        """Return all registered tool names."""
        with self._lock:
            return list(self._tools.keys())

    def call(self, name: str, **kwargs: Any) -> Any:
        """Call the tool registered as *name* with keyword arguments.

        All invocations are routed through guarded execution (central orchestrator
        pipeline), ensuring read-before-write validation, workspace confinement,
        secret redaction, transaction snapshots, timeouts, and audit traces.

        Raises
        ------
        KeyError
            If no tool is registered under *name*.
        """
        entry = self.get(name)
        if entry is None:
            raise KeyError(f"Tool not found: {name!r}")

        orch = self.get_orchestrator()
        if orch is None:
            try:
                from src.core.orchestration.orchestrator import Orchestrator

                wd = self.working_dir or kwargs.get("workdir") or os.getcwd()
                orch = Orchestrator(adapter=None, tool_registry=self, working_dir=str(wd), allow_external_working_dir=True)
                self.set_orchestrator(orch)
            except Exception as exc:
                logger.warning("ToolRegistry.call: could not create fallback orchestrator: %s", exc)
                raise RuntimeError(
                    f"Refusing unguarded tool call {name!r}: orchestrator initialization failed: {exc}"
                ) from exc

        out = orch.execute_tool({"name": name, "arguments": kwargs})
        if isinstance(out, dict) and "result" in out and out.get("ok") is True:
            return out["result"]
        return out

    def get_openai_functions(
        self,
        include_aliases: bool = False,
        *,
        compact: bool = False,
    ) -> List[Dict[str, Any]]:
        """Return registered tools formatted as OpenAI function-calling schemas.

        Entries marked ``schema_visibility='alias_only'`` (capability wrappers,
        short aliases, and deprecated duplicates) remain executable in the
        registry while hidden from default schemas unless ``include_aliases``
        is True or ``filter_by_names()`` explicitly selected them.

        When ``compact=True`` (used for ``nano`` and ``compact`` runtime policy
        tiers), redundant docstring prefixes and verbose parameter prose are
        tightened while preserving every parameter name, type, enum, and
        required constraint.
        """
        with self._lock:
            items = list(self._tools.items())
        seen: set = set()
        result = []
        for name, entry in items:
            if (
                not include_aliases
                and not self._explicit_filter
                and entry.get("schema_visibility") == "alias_only"
            ):
                continue
            fn = entry.get("fn")
            if not fn:
                continue
            defn = entry.get("__tool_meta__") or getattr(fn, TOOL_ATTR, None)
            if defn is not None and hasattr(defn, "to_openai_schema"):
                orch = self.get_orchestrator() if name in ("load_skill", "load_tool_group") else None
                schema = defn.to_openai_schema(getattr(orch, "working_dir", None), orch)
            elif isinstance(entry.get("schema"), dict):
                schema = {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": entry.get("description", ""),
                        "parameters": entry["schema"],
                    },
                }
            else:
                # Fallback: build minimal schema from signature
                schema = _minimal_schema(name, fn, entry.get("description", ""))
            fn_name = schema.get("function", {}).get("name") or name
            if fn_name in seen:
                continue
            seen.add(fn_name)
            if compact:
                schema = _compact_openai_schema(schema)
            result.append(schema)
        return result

    def filter_by_tags(self, *tags: str) -> "ToolRegistry":
        """Return a new registry containing only tools that match any of *tags*."""
        sub = ToolRegistry(working_dir=self.working_dir)
        sub._orchestrator = self._orchestrator
        with self._lock:
            items = list(self._tools.items())
        for name, entry in items:
            tool_tags = set(entry.get("tags", []))
            if tool_tags & set(tags):
                with sub._lock:
                    sub._tools[name] = entry
                    if name in self._origins:
                        sub._origins[name] = self._origins[name]
        return sub

    def filter_by_names(self, names: List[str]) -> "ToolRegistry":
        """Return a new registry restricted to the given tool *names*."""
        sub = ToolRegistry(working_dir=self.working_dir)
        sub._orchestrator = self._orchestrator
        sub._explicit_filter = True
        with self._lock:
            for n in names:
                if n in self._tools:
                    sub._tools[n] = self._tools[n]
                    if n in self._origins:
                        sub._origins[n] = self._origins[n]
        return sub

    def resolve_toolset(self, toolset_name: str, fail_closed: bool = True) -> List[str]:
        """Resolve a toolset against this registry."""
        from src.config.toolsets.loader import resolve_toolset

        return resolve_toolset(toolset_name, self, fail_closed=fail_closed)

    def validate_toolsets(self, fail_closed: bool = True) -> Dict[str, List[str]]:
        """Validate all available toolsets against this registry."""
        from src.config.toolsets.loader import validate_all_toolsets

        return validate_all_toolsets(self, fail_closed=fail_closed)

    def __len__(self) -> int:
        with self._lock:
            return len(self._tools)

    def __contains__(self, name: str) -> bool:
        with self._lock:
            return name in self._tools

    @property
    def plugin_count(self) -> int:
        """Number of plugin tools currently registered."""
        with self._lock:
            return self._plugin_count

    @property
    def max_plugin_tools(self) -> int:
        """The cap on plugin tools for this registry (0 = unlimited)."""
        return self._max_plugin_tools


# ---------------------------------------------------------------------------
# Schema helper
# ---------------------------------------------------------------------------


def _shorten_sentence(text: str, max_chars: int) -> str:
    """Return a concise single-sentence description without losing core meaning."""
    s = " ".join(str(text or "").split()).strip()
    if not s:
        return ""
    # Strip redundant leading `tool_name(arg1, arg2) -> ` signature prefixes
    arrow = s.find("->")
    if 0 < arrow < 60 and "(" in s[:arrow] and ")" in s[:arrow]:
        s = s[arrow + 2 :].strip()
    if len(s) > max_chars:
        # T-H1: Avoid breaking on abbreviations like "e.g." or mid-word; split on word boundary.
        dot = s.find(". ")
        if 12 <= dot <= max_chars and not s[: dot + 1].lower().endswith(("e.g.", "i.e.", "etc.")):
            s = s[: dot + 1]
        elif len(s) > max_chars:
            cut = s[: max_chars - 1]
            if " " in cut and len(cut.rsplit(" ", 1)[0]) >= 16:
                cut = cut.rsplit(" ", 1)[0]
            s = cut.rstrip(" ,;:-(`") + "."
    return s


def _compact_openai_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Produce a token-compact copy of an OpenAI tool schema without dropping fields."""
    fn = schema.get("function")
    if not isinstance(fn, dict):
        return schema
    params = fn.get("parameters")
    new_params = params
    if isinstance(params, dict):
        props = params.get("properties")
        if isinstance(props, dict):
            compact_props: Dict[str, Any] = {}
            for pname, pval in props.items():
                if not isinstance(pval, dict):
                    compact_props[pname] = pval
                    continue
                cp = dict(pval)
                pdesc = cp.get("description")
                if isinstance(pdesc, str) and pdesc:
                    short = _shorten_sentence(pdesc, 72)
                    # Drop self-evident descriptions when enum or obvious name conveys it
                    if cp.get("enum") and len(short) > 40:
                        cp.pop("description", None)
                    elif short:
                        cp["description"] = short
                compact_props[pname] = cp
            new_params = {**params, "properties": compact_props}
    return {
        **schema,
        "function": {
            **fn,
            "description": _shorten_sentence(str(fn.get("description") or ""), 96),
            "parameters": new_params,
        },
    }


def _minimal_schema(name: str, fn: Callable, description: str) -> dict:
    params: dict = {"type": "object", "properties": {}}
    required: list = []
    try:
        sig = inspect.signature(fn)
        for pname, param in sig.parameters.items():
            if pname in ("kwargs", "self", "cls", "workdir"):
                continue
            ptype = "string"
            if param.annotation != inspect.Parameter.empty:
                ann = str(param.annotation).lower()
                if "int" in ann:
                    ptype = "integer"
                elif "float" in ann or "double" in ann:
                    ptype = "number"
                elif "bool" in ann:
                    ptype = "boolean"
                elif "list" in ann or "array" in ann:
                    ptype = "array"
            params["properties"][pname] = {"type": ptype}
            if param.default is inspect.Parameter.empty:
                required.append(pname)
    except Exception:
        logger.debug("_minimal_schema: failed to inspect signature for tool %r; LLM will receive an empty schema", name, exc_info=True)
    schema = {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": params,
        },
    }
    if required:
        schema["function"]["parameters"]["required"] = required  # type: ignore[index]
    return schema


# ---------------------------------------------------------------------------
# build_registry() — one-call setup for external projects
# ---------------------------------------------------------------------------


_BUILTIN_SNAPSHOT_LOCK = threading.Lock()
_BUILTIN_SNAPSHOT: Optional[
    tuple[Dict[str, Dict[str, Any]], Dict[str, str], Dict[str, str]]
] = None


def clear_builtin_registry_cache() -> None:
    """Clear the cached built-in tool snapshot (useful for tests that reload tool modules)."""
    global _BUILTIN_SNAPSHOT
    with _BUILTIN_SNAPSHOT_LOCK:
        _BUILTIN_SNAPSHOT = None


def _get_builtin_tool_snapshot() -> (
    tuple[Dict[str, Dict[str, Any]], Dict[str, str], Dict[str, str]]
):
    """Discover built-in @tool modules and aliases once per process, returning an immutable snapshot."""
    global _BUILTIN_SNAPSHOT
    with _BUILTIN_SNAPSHOT_LOCK:
        if _BUILTIN_SNAPSHOT is not None:
            return _BUILTIN_SNAPSHOT
        base_reg = ToolRegistry()
        for mod_name in _builtin_module_names():
            base_reg.discover_module_name(mod_name)
        for alias, canonical in _BUILTIN_ALIASES.items():
            base_reg.alias(alias, canonical)
        try:
            from src.tools.tools_config import TOOL_ALIASES as _ta

            for _alias, _canonical in _ta.items():
                base_reg.alias(_alias, _canonical)
        except Exception as _alias_exc:
            logger.debug("build_registry: could not load TOOL_ALIASES: %s", _alias_exc)
        _BUILTIN_SNAPSHOT = (
            {k: dict(v) for k, v in base_reg._tools.items()},
            dict(base_reg._origins),
            dict(base_reg._aliases),
        )
        return _BUILTIN_SNAPSHOT


def build_registry(
    working_dir: Optional[str] = None,
    extra_modules: Optional[List[Any]] = None,
    include_echo: bool = False,
    validate_toolsets: bool = True,
) -> ToolRegistry:
    """Build and return a fully populated ``ToolRegistry``.

    This is the recommended entry point for projects that want to use the
    CodingAgent tool suite.  It:

    1. Optionally configures the default working directory.
    2. Discovers and registers all built-in tools via ``@tool`` decorators.
    3. Registers built-in aliases (``fs.read``, ``fs.write``, ``fs.list``).
    4. Optionally discovers tools from caller-provided *extra_modules*.

    Parameters
    ----------
    working_dir:
        Absolute path to the project root.  When provided,
        ``tools_config.configure(default_workdir=...)`` is called so that
        tool calls without an explicit ``workdir=`` argument use this path.
    extra_modules:
        Additional Python module objects whose ``@tool``-decorated functions
        should be registered.  Pass your own modules here to add tools
        without touching any core file.
    include_echo:
        Register the test-only ``echo`` tool.  Enabled automatically in
        unit-test environments.

    Returns
    -------
    ToolRegistry
        A ready-to-use registry.

    Example
    -------
    ::

        from src.tools import build_registry

        # Minimal — uses cwd as working directory
        registry = build_registry()

        # With explicit workdir
        registry = build_registry(working_dir="/path/to/project")

        # With custom tools
        import my_tools
        registry = build_registry(extra_modules=[my_tools])
    """
    if working_dir is not None:
        from src.tools.tools_config import configure

        configure(default_workdir=Path(working_dir))

    reg = ToolRegistry(working_dir=working_dir)

    # Hydrate built-in tools & aliases from process-level snapshot (OPT-01)
    cached_tools, cached_origins, cached_aliases = _get_builtin_tool_snapshot()
    reg._tools = {k: dict(v) for k, v in cached_tools.items()}
    reg._origins = dict(cached_origins)
    reg._aliases = dict(cached_aliases)

    if include_echo:

        def _echo(text: str, **kwargs: Any) -> dict:  # type: ignore[misc]
            return {"status": "ok", "output": text}

        reg.register(
            "echo", _echo, description="echo(text) -> Return the provided text"
        )

    # Caller-supplied extension modules
    for mod in extra_modules or []:
        try:
            # TASK-03: caller-supplied modules are treated as plugins
            reg.discover(mod, origin="plugin")
        except Exception as exc:
            logger.warning("build_registry: discover failed for %r: %s", mod, exc)

    # Load plugin tools declared in config (plugin_tools key in providers.json /
    # .codingAgent/config.json).  Each entry is a dotted module path whose @tool-decorated
    # functions are discovered at startup.
    try:
        from src.core.config_loader import get as _cfg_get

        _plugin_paths: List[Any] = _cfg_get("plugin_tools") or []
        for _plugin in _plugin_paths:
            if isinstance(_plugin, str):
                # TASK-03: mark as plugin so conflicts with builtins are rejected
                reg.discover_module_name(_plugin, origin="plugin")
            elif hasattr(_plugin, "__name__"):
                reg.discover(_plugin, origin="plugin")
    except Exception as _plugin_exc:
        logger.debug("build_registry: plugin loading skipped: %s", _plugin_exc)

    if validate_toolsets:
        reg.validate_toolsets(fail_closed=True)

    logger.debug("build_registry: registered %d tools", len(reg))
    return reg

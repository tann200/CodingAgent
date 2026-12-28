"""Tool definition and registration decorator.

The ``@tool`` decorator marks a plain function as an agent tool, attaching
metadata (name, side_effects, tags) without changing its behaviour.  The
decorated function is returned unchanged so existing code that calls it
directly continues to work.

Usage::

    from src.tools._tool import tool

    @tool(side_effects=["write"], tags=["coding"])
    def write_file(path: str, content: str, workdir: Path = ...) -> dict:
        ...

    # Or with no arguments (uses function name, empty side_effects/tags):
    @tool
    def read_file(path: str, workdir: Path = ...) -> dict:
        ...

The metadata is stored as ``fn.__tool_meta__`` (a ``ToolDefinition``
instance).  ``ToolRegistry.discover()`` reads this attribute to
auto-register decorated functions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, List, Optional

# Attribute name stored on decorated functions
TOOL_ATTR = "__tool_meta__"

# Registry of @tool-decorated definitions keyed by tool name (populated at import time).
DECORATED_TOOL_DEFINITIONS: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# PermissionKind — TASK-3
# ---------------------------------------------------------------------------


class PermissionKind(str, Enum):
    """Semantic permission category for a tool call.

    Mirrors claw-code's ``PermissionKind`` enum from ``tools/src/lib.rs``.
    Used by ``PermissionGateway`` (TASK-4) and the ``@tool`` decorator so
    each tool's required privilege is declared at definition time rather than
    inferred from ``side_effects``.

    ``side_effects`` is kept for backward compatibility with code that reads
    it (preflight path-containment check, MODIFYING_TOOLS sets, etc.).
    ``permission_kind`` is the authoritative, semantically richer field.
    """

    READ_FILE = "ReadFile"  # read file contents, list dirs, glob
    WRITE_FILE = "WriteFile"  # create / overwrite / edit files
    EXECUTE_BASH = "ExecuteBash"  # run arbitrary shell commands
    NETWORK = "NetworkFetch"  # fetch URLs, web search
    GIT_READ = "GitRead"  # git status / log / diff (no state change)
    GIT_WRITE = "GitWrite"  # git commit / stash / restore (state change)
    MEMORY = "MemoryWrite"  # update persistent vector memory
    DELEGATE = "Delegate"  # spawn a sub-agent session
    LSP_READ = "LSP"  # LSP queries (diagnostics, refs, hover)
    LSP_WRITE = "LSPWrite"  # LSP rename (modifies files via language server)
    PLAN = "Plan"  # toggle plan mode (meta-control)
    NONE = "None"  # read-only, no side effects


_PERMISSION_KIND_TO_TABLE_KIND: dict[PermissionKind, str] = {
    PermissionKind.READ_FILE: "read",
    PermissionKind.WRITE_FILE: "write",
    PermissionKind.EXECUTE_BASH: "bash",
    PermissionKind.NETWORK: "webfetch",
    PermissionKind.GIT_READ: "read",
    PermissionKind.GIT_WRITE: "write",
    PermissionKind.MEMORY: "write",
    PermissionKind.DELEGATE: "delegate_task",
    PermissionKind.LSP_READ: "read",
    PermissionKind.LSP_WRITE: "edit",
    PermissionKind.PLAN: "plan",
    PermissionKind.NONE: "none",
}


def permission_kind_to_table_kind(permission_kind: PermissionKind) -> str:
    """Map a PermissionKind enum to the permission-table kind string."""
    return _PERMISSION_KIND_TO_TABLE_KIND.get(permission_kind, "none")


# ---------------------------------------------------------------------------
# ToolDefinition
# ---------------------------------------------------------------------------


@dataclass
class ToolDefinition:
    """All metadata the registry needs for one tool."""

    name: str
    fn: Callable[..., Any]
    description: str = ""
    side_effects: List[str] = field(default_factory=list)
    # Toolset tags — hints about which role-toolsets include this tool.
    # The authoritative membership is the YAML files; tags are for
    # documentation and potential auto-generation.
    tags: List[str] = field(default_factory=list)
    # TASK-3: explicit semantic permission category (supercedes side_effects
    # for permission-policy evaluation).
    permission_kind: PermissionKind = PermissionKind.NONE
    # PHASE-4 item 4.7: True when permission_kind was passed explicitly to the
    # @tool decorator (as opposed to the side_effects-implied default).  All
    # built-in tools declare it explicitly; contract tests enforce that.
    permission_kind_explicit: bool = False
    # Controls whether default LLM schema generation exposes this tool directly
    # ("primary") or keeps it hidden as an execution-only alias ("alias_only").
    schema_visibility: str = "primary"

    def to_openai_schema(self, workdir: Any = None, orchestrator: Any = None) -> dict:
        """Return an OpenAI function-calling schema dict for this tool."""
        import inspect
        import re

        params: dict = {"type": "object", "properties": {}, "additionalProperties": False}
        required: list[str] = []
        has_var_keyword = False

        try:
            import typing as _typing

            try:
                resolved_hints = _typing.get_type_hints(self.fn)
            except Exception:
                resolved_hints = {}
            sig = inspect.signature(self.fn)
            for pname, param in sig.parameters.items():
                if param.kind == inspect.Parameter.VAR_KEYWORD:
                    has_var_keyword = True
                    continue
                # Skip *args (by kind) and internal non-LLM params by name
                if param.kind == inspect.Parameter.VAR_POSITIONAL:
                    continue
                if pname in ("self", "cls", "workdir", "working_dir", "user_approved"):
                    continue
                ptype = "string"
                enum_vals: Optional[list] = None
                items_schema: Optional[dict] = None
                ann_obj = resolved_hints.get(pname, param.annotation)
                if ann_obj != inspect.Parameter.empty:
                    origin = _typing.get_origin(ann_obj)
                    if origin is _typing.Union or str(type(ann_obj).__name__) == "UnionType":
                        non_none = [a for a in _typing.get_args(ann_obj) if a is not type(None)]
                        if non_none:
                            ann_obj = non_none[0]
                            origin = _typing.get_origin(ann_obj)
                    if origin is _typing.Literal:
                        lit_args = list(_typing.get_args(ann_obj))
                        if lit_args:
                            enum_vals = lit_args
                            first_val = lit_args[0]
                            if isinstance(first_val, bool):
                                ptype = "boolean"
                            elif isinstance(first_val, int):
                                ptype = "integer"
                            elif isinstance(first_val, float):
                                ptype = "number"
                            else:
                                ptype = "string"
                    elif ann_obj is bool:
                        ptype = "boolean"
                    elif ann_obj is int:
                        ptype = "integer"
                    elif ann_obj is float:
                        ptype = "number"
                    elif ann_obj is list or origin in (list, tuple, set, frozenset):
                        ptype = "array"
                        t_args = _typing.get_args(ann_obj)
                        elem_t = t_args[0] if t_args else str
                        elem_origin = _typing.get_origin(elem_t)
                        if elem_t is int:
                            items_schema = {"type": "integer"}
                        elif elem_t is float:
                            items_schema = {"type": "number"}
                        elif elem_t is bool:
                            items_schema = {"type": "boolean"}
                        elif elem_t is dict or elem_origin is dict:
                            items_schema = {"type": "object"}
                        elif elem_t is list or elem_origin in (list, tuple):
                            items_schema = {"type": "array", "items": {"type": "integer"}}
                        else:
                            items_schema = {"type": "string"}
                    elif ann_obj is dict or origin in (dict,):
                        ptype = "object"
                    else:
                        ann = str(ann_obj).lower()
                        if "bool" in ann:
                            ptype = "boolean"
                        elif "int" in ann:
                            ptype = "integer"
                        elif "float" in ann or "double" in ann:
                            ptype = "number"
                        elif "list" in ann or "array" in ann or "sequence" in ann:
                            ptype = "array"
                            items_schema = {"type": "string"}
                        elif "dict" in ann or "mapping" in ann:
                            ptype = "object"
                prop: dict = {"type": ptype}
                if enum_vals is not None:
                    prop["enum"] = enum_vals
                if ptype == "array":
                    prop["items"] = items_schema or {"type": "string"}
                # Pull per-param description from docstring
                doc = self.fn.__doc__ or ""
                m = re.search(rf"{re.escape(pname)}\s*[:\-]\s*(.+?)(?:\n|$)", doc)
                if m:
                    prop["description"] = m.group(1).strip()
                params["properties"][pname] = prop
                if param.default is inspect.Parameter.empty:
                    required.append(pname)
            params["additionalProperties"] = has_var_keyword
        except Exception:
            pass

        # Post-process: add dynamic enums for well-known parameters.
        # Example: for the load_skill tool we can enumerate available skill names
        # so function-calling LLMs can present a concrete set of choices.
        offered: list = []
        if self.name == "load_skill":
            self._populate_skill_enum(params, workdir)
        elif self.name == "load_tool_group":
            # PK-13: the offered groups come from the orchestrator's MCP manager.
            offered = self._populate_tool_group_enum(params, orchestrator)
        self._populate_toolset_enum(params)

        description = self.description or (self.fn.__doc__ or "").strip().split("\n")[0]
        if offered:
            description = f"{description} Offered groups: {', '.join(offered)}."
        schema = {
            "type": "function",
            "function": {
                "name": self.name,
                "description": description,
                "parameters": params,
            },
        }
        if required:
            schema["function"]["parameters"]["required"] = required  # type: ignore[index]
        return schema

    def validate_args(self, args: dict) -> list[str]:
        """Validate *args* against this tool's generated JSON Schema.

        Returns a (possibly empty) list of human-readable error strings.
        Never raises — schema generation failures are silently skipped.

        Checks:
        - Required fields are present.
        - Field types match the schema (string, integer, number, boolean,
          array, object).  ``None`` values are allowed for optional fields.
        - Undeclared fields are rejected when additionalProperties is False.
        """
        errors: list[str] = []
        try:
            schema = self.to_openai_schema()
            params = schema.get("function", {}).get("parameters", {})
            properties: dict = params.get("properties", {})
            required: list[str] = params.get("required", [])

            # 1. Required field presence
            for field_name in required:
                if field_name not in args or args[field_name] is None:
                    errors.append(f"missing required field '{field_name}'")

            # 2. Type checking for provided fields
            _TYPE_MAP: dict[str, type | tuple[type, ...]] = {
                "string": str,
                "integer": int,
                "number": (int, float),
                "boolean": bool,
                "array": list,
                "object": dict,
            }
            for field_name, prop in properties.items():
                if field_name not in args or args[field_name] is None:
                    continue  # optional field absent — already handled above
                expected_type_name = prop.get("type", "string")
                expected_type = _TYPE_MAP.get(expected_type_name)
                if expected_type is None:
                    continue
                val = args[field_name]
                # booleans are ints in Python — exclude bool for integer/number
                if isinstance(val, bool) and expected_type_name in ("integer", "number"):
                    errors.append(
                        f"field '{field_name}' expected {expected_type_name}, got boolean"
                    )
                elif not isinstance(val, expected_type):
                    errors.append(
                        f"field '{field_name}' expected {expected_type_name},"
                        f" got {type(val).__name__}"
                    )
                elif (self.name, field_name) in (("load_skill", "name"),
                                                 ("load_tool_group", "group")):
                    # The tool knows the project and answers with the names that exist.
                    continue
                elif prop.get("enum") is not None and val not in prop["enum"]:
                    errors.append(
                        f"field '{field_name}' value {val!r} is not one of the"
                        f" allowed values {list(prop['enum'])!r}"
                    )

            # 3. Reject undeclared fields when additionalProperties is False
            if not params.get("additionalProperties", False):
                for field_name in args:
                    if field_name not in properties and field_name not in ("self", "cls"):
                        errors.append(f"unexpected undeclared field '{field_name}'")
        except Exception:
            # Schema generation can fail for complex signatures; skip validation
            pass
        return errors

    def _populate_skill_enum(self, params: dict, workdir: Any = None) -> None:
        """Populate 'name' enum from available skills."""
        try:
            # Import lazily to avoid import-time cycles
            from src.tools.skill_tools import _list_skill_names

            names = _list_skill_names(workdir)
            if names and "name" in params["properties"]:
                params["properties"]["name"]["enum"] = names
        except Exception:
            # Fail softly: schema generation should never raise
            pass

    def _populate_tool_group_enum(self, params: dict, orchestrator: Any) -> list:
        """Populate the 'group' enum with the groups offered right now.

        PK-13: the built-ins plus the pack groups whose MCP server the
        orchestrator reports connected; with no orchestrator the built-ins
        are the floor.  Never raises.
        """
        try:
            from src.tools.tool_group_tools import offered_groups

            names = offered_groups(orchestrator)
            if names and "group" in params["properties"]:
                params["properties"]["group"]["enum"] = list(names)
            return list(names)
        except Exception:
            # Fail softly: schema generation should never raise
            return []

    def _populate_toolset_enum(self, params: dict) -> None:
        """Populate toolset/toolset_name enums from available YAMLs."""
        try:
            for pname in ("toolset", "toolset_name"):
                if pname in params["properties"]:
                    try:
                        from src.config.toolsets.loader import (
                            list_available_toolsets,
                        )

                        tnames = list_available_toolsets()
                        if tnames:
                            params["properties"][pname]["enum"] = tnames
                    except Exception:
                        # Fail softly — do not raise during schema generation
                        pass
        except Exception:
            pass


def tool(
    _fn: Optional[Callable] = None,
    *,
    name: Optional[str] = None,
    side_effects: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    description: Optional[str] = None,
    permission_kind: Optional[PermissionKind] = None,  # TASK-3
    schema_visibility: str = "primary",
) -> Any:
    """Decorator that marks a function as an agent tool.

    Can be used with or without arguments::

        @tool
        def my_tool(...): ...

        @tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)
        def my_tool(...): ...

    Parameters
    ----------
    permission_kind:
        Explicit semantic permission category (TASK-3).  When omitted the
        decorator infers a sensible default from ``side_effects``:
        ``["write"]`` → ``WRITE_FILE``, ``["execute"]`` → ``EXECUTE_BASH``,
        ``["network"]`` → ``NETWORK``, otherwise ``NONE``.
    """

    def _wrap(fn: Callable) -> Callable:
        _name = name or fn.__name__
        _desc = description or (fn.__doc__ or "").strip().split("\n")[0]
        # Infer permission_kind from side_effects when not explicitly set
        _perm = permission_kind
        if _perm is None:
            _se = [s.lower() for s in (side_effects or [])]
            if "execute" in _se:
                _perm = PermissionKind.EXECUTE_BASH
            elif "network" in _se:
                _perm = PermissionKind.NETWORK
            elif "write" in _se:
                _perm = PermissionKind.WRITE_FILE
            else:
                _perm = PermissionKind.NONE
        defn = ToolDefinition(
            name=_name,
            fn=fn,
            description=_desc,
            side_effects=list(side_effects or []),
            tags=list(tags or []),
            permission_kind=_perm,
            permission_kind_explicit=permission_kind is not None,
            schema_visibility=schema_visibility,
        )
        setattr(fn, TOOL_ATTR, defn)
        DECORATED_TOOL_DEFINITIONS[_name] = defn
        return fn

    # Support both @tool and @tool(...) usage
    if _fn is not None:
        return _wrap(_fn)
    return _wrap


def ok(output: str = "", **kwargs: Any) -> dict:
    """Return a standardised success response.

    Accepts an optional positional *output* (convenience for callers that
    pass a bare message string) as well as ``**kwargs``.
    """
    result: dict = {"ok": True, "status": "ok"}
    if output:
        result["output"] = output
    result.update(kwargs)
    return result


def err(msg: str, **kwargs: Any) -> dict:
    """Return a standardised error response."""
    return {"status": "error", "error": msg, **kwargs}


def partial(**kwargs: Any) -> dict:
    """Return a standardised partial (timeout-truncated) response."""
    return {"status": "partial", **kwargs}

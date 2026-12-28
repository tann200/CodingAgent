"""PK-13: a pack's tool groups are offered on demand and replace each other.

A pack with groups names an MCP server and up to eight tools per group.  The
model sees only the group it loaded; a second load replaces the first; a
group whose server is not connected is not offered.  The connected servers
come from the orchestrator's ``mcp_manager.status_snapshot()``; with no
orchestrator, no manager or any error only the built-in groups are offered.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import patch

import pytest

from src.core.orchestration.graph import runtime_policy as rp
from src.core.mcp.tool_names import model_facing_tool_name, register_mcp_tool
from src.tools._registry import build_registry
from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

_EMPTY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}

GROUP_MODEL = {
    "name": "fake-model",
    "description": "model building tools",
    "server": "fakesrv",
    "tools": ["tool-1", "tool-2", "tool-3"],
}
GROUP_RENDER = {
    "name": "fake-render",
    "description": "render tools",
    "server": "fakesrv",
    "tools": ["tool-40"],
}
GROUP_GHOST = {
    "name": "fake-ghost",
    "description": "tools of a server that never connected",
    "server": "ghostsrv",
    "tools": ["tool-99"],
}


def _noop(**_kwargs: Any) -> Dict[str, Any]:
    return {"ok": True}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated pack roots, a matching project, and clean group state."""
    from src.core.packs import pack_file
    from src.tools.tool_group_tools import reset_pack_group_state

    reset_pack_group_state()
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    monkeypatch.setattr(pack_file, "_BUNDLED", bundled)
    data = tmp_path / "data"
    (data / "packs").mkdir(parents=True)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data))
    project = tmp_path / "project"
    project.mkdir()
    (project / "scene.blend").write_text("", encoding="utf-8")
    monkeypatch.setattr(rp, "_is_lsp_available", lambda _wd=None: False)
    yield data, project
    reset_pack_group_state()


def _write_pack(data_dir: Path, name: str, detect: list, groups: list) -> None:
    folder = data_dir / "packs" / name
    folder.mkdir(parents=True, exist_ok=True)
    pack = {
        "name": name,
        "description": f"{name} test pack",
        "detect": detect,
        "sources": [],
        "checks": [],
        "tools": groups,
        "visual": False,
    }
    (folder / "pack.json").write_text(json.dumps(pack), encoding="utf-8")


def _register_server_tools(reg: Any, count: int = 40, server: str = "fakesrv") -> None:
    """Register *count* model-visible tools of one MCP server."""
    for index in range(1, count + 1):
        tool = f"tool-{index}"
        register_mcp_tool(
            reg,
            server=server,
            tool=tool,
            fn=_noop,
            description=f"Fake tool {index}",
            input_schema=_EMPTY_SCHEMA,
            policy={"exposure": "direct", "tools": [tool]},
        )


def _manager(connected: list) -> Any:
    """A stand-in MCP manager whose snapshot lists the connected servers."""
    return SimpleNamespace(
        status_snapshot=lambda: {"server_names": list(connected)},
    )


def _orchestrator(reg: Any, project: Path, connected: tuple = ("fakesrv",)) -> Any:
    return SimpleNamespace(
        tool_registry=reg,
        working_dir=str(project),
        mcp_manager=_manager(list(connected)),
        explore_mode=False,
        execute_tool=lambda _args: {"ok": True},
        _loaded_tool_groups=set(),
    )


def _schemas(orch: Any, policy: Any) -> list:
    reg = orch.tool_registry
    reg.set_orchestrator(orch)
    return rp.resolve_effective_tool_schemas(orch, policy)


def _schema_names(orch: Any, policy: Any) -> set:
    return {str(schema["function"]["name"]) for schema in _schemas(orch, policy)}


def _group_schema(orch: Any, policy: Any) -> Dict[str, Any]:
    for schema in _schemas(orch, policy):
        if schema["function"]["name"] == "load_tool_group":
            return schema
    raise AssertionError("load_tool_group is missing from the schema path")


def _group_enum(orch: Any, policy: Any) -> set:
    prop = _group_schema(orch, policy)["function"]["parameters"]["properties"]["group"]
    return set(prop.get("enum", []))


def _call_load_group(orch: Any, group: str) -> Dict[str, Any]:
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        from src.tools.tool_group_tools import load_tool_group

        return load_tool_group(group=group)
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)


# ── pack_file.py: the manifest shape ────────────────────────────────────────


def test_manifest_groups_are_parsed(env):
    from src.core.packs import pack_file

    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL, GROUP_RENDER])
    pack, = pack_file.load_packs(project)
    assert [(g.name, g.server, g.tools) for g in pack.groups] == [
        ("fake-model", "fakesrv", ("tool-1", "tool-2", "tool-3")),
        ("fake-render", "fakesrv", ("tool-40",)),
    ]
    # The flat tools list stays the union of the group tools, in order.
    assert pack.tools == ("tool-1", "tool-2", "tool-3", "tool-40")


@pytest.mark.parametrize(
    "mutate",
    [
        lambda g: g.update(description="two\nlines"),
        lambda g: g.update(server=""),
        lambda g: g.pop("server"),
        lambda g: g.update(extra=True),
        lambda g: g.update(tools=[f"tool-{i}" for i in range(9)]),
        lambda g: g.update(tools="tool-1"),
        lambda g: g.update(tools=[]),
    ],
)
def test_invalid_group_shapes_are_rejected(env, mutate):
    from src.core.packs import pack_file

    data, project = env
    bad = dict(GROUP_MODEL)
    mutate(bad)
    _write_pack(data, "fakepack", ["*.blend"], [bad])
    with patch.object(pack_file.logger, "warning"):
        assert pack_file.load_packs(project) == []


def test_duplicate_group_names_are_rejected(env):
    from src.core.packs import pack_file

    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL, dict(GROUP_MODEL)])
    with patch.object(pack_file.logger, "warning"):
        assert pack_file.load_packs(project) == []


# ── offered_groups: the manager snapshot is the only source ─────────────────


def test_offered_groups_without_an_orchestrator_are_builtin_only(env):
    from src.tools.tool_group_tools import offered_groups

    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL, GROUP_GHOST])

    def boom():
        raise RuntimeError("manager is down")

    assert offered_groups(None) == ["git-write", "security"]
    assert offered_groups(SimpleNamespace()) == ["git-write", "security"]
    assert offered_groups(
        SimpleNamespace(mcp_manager=SimpleNamespace(status_snapshot=boom))
    ) == ["git-write", "security"]


def test_offered_groups_list_the_connected_servers_pack_groups(env):
    from src.tools.tool_group_tools import offered_groups

    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL, GROUP_RENDER, GROUP_GHOST])
    reg = build_registry(working_dir=str(project))
    orch = _orchestrator(reg, project)

    assert offered_groups(orch) == ["git-write", "security", "fake-model", "fake-render"]
    # ghostsrv never connected: its group is not offered.
    assert "fake-ghost" not in offered_groups(orch)


# ── the on-demand surface ───────────────────────────────────────────────────


def test_only_the_loaded_group_is_visible(env):
    """With a fake server of 40 tools the model sees only the loaded group."""
    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL, GROUP_RENDER])
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg)
    orch = _orchestrator(reg, project)

    # Nothing loaded: no tool of the managed server is visible, yet both of
    # its groups are offered because their server is connected.
    names = _schema_names(orch, rp.FRONTIER_RUNTIME_POLICY)
    assert not [n for n in names if n.startswith("mcp__fakesrv__")]
    assert {"fake-model", "fake-render"} <= _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)

    res = _call_load_group(orch, "fake-model")
    assert res["status"] == "ok"
    assert res["group"] == "fake-model"

    wanted = {model_facing_tool_name("fakesrv", f"tool-{i}") for i in (1, 2, 3)}
    names = _schema_names(orch, rp.FRONTIER_RUNTIME_POLICY)
    assert wanted <= names
    # The other 37 tools — other groups and ungrouped ones — stay hidden.
    assert not [n for n in names if n.startswith("mcp__fakesrv__") and n not in wanted]


def test_second_group_replaces_the_first(env):
    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL, GROUP_RENDER])
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg)
    orch = _orchestrator(reg, project)
    _schema_names(orch, rp.FRONTIER_RUNTIME_POLICY)

    assert _call_load_group(orch, "fake-model")["status"] == "ok"
    res = _call_load_group(orch, "fake-render")
    assert res["status"] == "ok"
    assert res["already_loaded"] is False
    assert orch._loaded_tool_groups == {"fake-render"}

    names = _schema_names(orch, rp.FRONTIER_RUNTIME_POLICY)
    assert model_facing_tool_name("fakesrv", "tool-40") in names
    assert not [
        n for n in names
        if n in {model_facing_tool_name("fakesrv", f"tool-{i}") for i in (1, 2, 3)}
    ]
    # Loading the same group twice reports it was already loaded.
    assert _call_load_group(orch, "fake-render")["already_loaded"] is True


def test_group_of_disconnected_server_is_not_offered(env):
    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL, GROUP_GHOST])
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg)  # only fakesrv ever connects
    orch = _orchestrator(reg, project)

    enum = _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)
    assert "fake-model" in enum
    assert "fake-ghost" not in enum

    res = _call_load_group(orch, "fake-ghost")
    assert res["status"] == "error"
    assert "not connected" in res["error"]
    # A failed load leaves the loaded state untouched.
    assert orch._loaded_tool_groups == set()


def test_server_gone_between_offer_and_load_fails_clearly(env):
    """The connection is checked again when the group is loaded."""
    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL])
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg)
    orch = _orchestrator(reg, project)
    assert "fake-model" in _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)

    # The server disconnects before the model loads the group.
    orch.mcp_manager = _manager([])
    res = _call_load_group(orch, "fake-model")
    assert res["status"] == "error"
    assert "not connected" in res["error"]
    assert orch._loaded_tool_groups == set()


def test_builtin_groups_keep_working(env):
    """The built-in groups and the unknown-group error are unchanged."""
    from src.tools.tool_group_tools import get_tools_for_group

    data, project = env
    reg = build_registry(working_dir=str(project))
    orch = _orchestrator(reg, project)

    assert get_tools_for_group("git-write") == ("git_commit", "git_stash", "git_restore")
    res = _call_load_group(orch, "git-write")
    assert res["status"] == "ok"
    assert "git_commit" in res["tools"]
    bad = _call_load_group(orch, "memory")
    assert bad["status"] == "error"
    assert "unknown tool group" in bad["error"].lower()
    # The enum still offers the built-ins without any pack.
    assert {"git-write", "security"} <= _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)


def test_groups_need_a_matching_pack(env):
    """Groups of a pack that does not match the project are not offered."""
    data, project = env
    _write_pack(data, "fakepack", ["*.nomatch"], [GROUP_MODEL])
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg)
    orch = _orchestrator(reg, project)

    # The server's tools are visible again: no pack manages it …
    names = _schema_names(orch, rp.FRONTIER_RUNTIME_POLICY)
    assert model_facing_tool_name("fakesrv", "tool-1") in names
    # … and its group is not offered nor loadable.
    assert "fake-model" not in _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)
    res = _call_load_group(orch, "fake-model")
    assert res["status"] == "error"
    assert "unknown tool group" in res["error"].lower()


# ── the schema path and the permissions ─────────────────────────────────────


def test_schema_description_lists_the_offered_groups(env):
    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL])
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg)
    orch = _orchestrator(reg, project)

    schema = _group_schema(orch, rp.FRONTIER_RUNTIME_POLICY)
    description = schema["function"]["description"]
    assert "fake-model" in description, "the description names the offered groups"
    # Without an orchestrator the description lists only the built-ins.
    bare_reg = build_registry(working_dir=str(project))
    plain = next(s for s in bare_reg.get_openai_functions()
                 if s["function"]["name"] == "load_tool_group")
    assert "git-write" in plain["function"]["description"]
    assert "fake-model" not in plain["function"]["description"]


def test_validate_args_accepts_a_pack_group_name(env):
    from src.tools.tool_group_tools import load_tool_group

    meta = getattr(load_tool_group, "__tool_meta__", None)
    assert meta is not None
    # The enum of a schema built without an orchestrator lists only the
    # built-ins; the tool itself knows the pack groups and answers.
    assert meta.validate_args({"group": "fake-model"}) == []
    assert meta.validate_args({"group": 5}) != []


def test_loading_approves_nothing(env):
    """The permission questions of MCP tools stay as they are."""
    from src.tools._tool import PermissionKind
    from src.tools.tool_group_tools import load_tool_group

    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL])
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg)
    orch = _orchestrator(reg, project)

    meta = load_tool_group.__tool_meta__
    assert meta.permission_kind == PermissionKind.NONE, "loading itself needs no approval"

    before = dict(vars(orch))
    assert _call_load_group(orch, "fake-model")["status"] == "ok"
    after = dict(vars(orch))
    changed = {key for key in after if before.get(key) != after.get(key)}
    assert changed == {"_loaded_tool_groups"}, "loading changes nothing else"


def test_pack_groups_use_the_canonical_mcp_names(env):
    from src.tools.tool_group_tools import get_tools_for_group

    data, project = env
    _write_pack(data, "fakepack", ["*.blend"], [GROUP_MODEL])
    reg = build_registry(working_dir=str(project))
    orch = _orchestrator(reg, project)

    assert get_tools_for_group("fake-model") == (
        "mcp__fakesrv__tool_1",
        "mcp__fakesrv__tool_2",
        "mcp__fakesrv__tool_3",
    )
    assert get_tools_for_group("nosuchgroup") == ()

"""MCP-4 (day D8): choose the tools of a server; many servers must not make
a task that does not use them slow.

An added server becomes a tool group without a pack: one line for the model,
its tools when it asks.  Tools that only read are selected first, by the mark
of the server and by name.  The trap holds: the mark "only reads" comes from
the server and is not proof, so a name that says change overrides the mark,
an unknown name is treated as a change, and the asking before a change stays.
A long result is shortened and the whole result is kept in a file that
``read_file`` can open.  Ten added servers cost a task that does not use them
less than 500 tokens, measured with the counter the code uses
(``estimate_tokens``).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple

import pytest

from src.core.orchestration.graph import runtime_policy as rp
from src.core.mcp.tool_names import model_facing_tool_name, register_mcp_tool
from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

_EMPTY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}

SERVER = "fakesrv"

# A fabricated token for the redaction test; it is not a real key.  A
# hyphenated phrase on purpose (D9b item 3): a long run of letters and
# digits looks like a real key to the secret scan.
_FAKE_TOKEN = "a-fake-token-for-the-redaction-test"


def _noop(**_kwargs: Any) -> Dict[str, Any]:
    return {"ok": True}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated pack roots and a clean project, as in the PK-13 tests."""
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


def _register_server_tools(
    reg: Any, server: str, tools: List[Tuple[str, Any]]
) -> None:
    """Register the server's tools; each entry is ``(name, read_only_hint)``.

    The servers are added the way ``mcp add`` writes them: hidden exposure,
    so the tools reach the model only through their group.
    """
    for tool_name, _hint in tools:
        register_mcp_tool(
            reg,
            server=server,
            tool=tool_name,
            fn=_noop,
            description=f"Fake {tool_name}",
            input_schema=_EMPTY_SCHEMA,
            policy={"exposure": "hidden", "tools": [tool_name]},
        )


def _manager(connected: list) -> Any:
    return SimpleNamespace(status_snapshot=lambda: {"server_names": list(connected)})


def _orchestrator(reg: Any, project: Path, connected: tuple = (SERVER,)) -> Any:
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


# ── item 1: the choice at add time, by the mark and by name ─────────────────


def test_a_read_mark_and_a_read_name_select_the_tool():
    from src.core.mcp.tool_choice import classify_read_only

    assert classify_read_only("list_issues", True) is True
    assert classify_read_only("fetch_logs", None) is True
    assert classify_read_only("get_status", None) is True
    # The server says it changes: the warning is believed.
    assert classify_read_only("list_issues", False) is False


def test_a_change_name_overrides_the_read_mark():
    from src.core.mcp.tool_choice import classify_read_only

    # The trap: the mark comes from the server and is not proof.
    assert classify_read_only("delete_everything", True) is False
    assert classify_read_only("write_file", True) is False
    assert classify_read_only("list_and_delete", True) is False
    assert classify_read_only("search_and_replace", True) is False
    assert classify_read_only("get_or_create", True) is False


def test_an_unknown_name_is_treated_as_a_change():
    from src.core.mcp.tool_choice import classify_read_only

    assert classify_read_only("process_data", None) is False
    assert classify_read_only("widget", None) is False
    # A mark is believed when the name does not contradict it.
    assert classify_read_only("widget", True) is True


def test_read_only_tools_come_first():
    from src.core.mcp.tool_choice import order_read_only_first

    pairs = [("b", False), ("a", True), ("c", True), ("d", False)]
    assert order_read_only_first(pairs) == ["a", "c", "b", "d"]


def test_camel_case_and_kebab_tool_names_are_classified_by_words():
    """A real user meets server tool names that are not snake_case."""
    from src.core.mcp.tool_choice import classify_read_only

    assert classify_read_only("listIssues", None) is True
    assert classify_read_only("getOrCreateThing", None) is False
    assert classify_read_only("my-tool-status", None) is True
    assert classify_read_only("deleteAll", True) is False


def test_the_manager_stamps_the_choice_on_the_registered_tools(env):
    """At add time the manager records which of the server's tools only read."""
    import asyncio

    from src.core.mcp.manager import McpServerManager
    from src.core.mcp.mcp_client import McpToolDefinition
    from src.tools._registry import build_registry

    _data, project = env
    reg = build_registry(working_dir=str(project))
    bus = SimpleNamespace(publish=lambda *a, **k: None, publish_typed=lambda e: None)

    defs = [
        McpToolDefinition(
            name="read_report", description="", input_schema={}, server_name=SERVER,
            read_only_hint=True,
        ),
        McpToolDefinition(
            name="delete_row", description="", input_schema={}, server_name=SERVER,
            read_only_hint=True,  # the mark says read; the name says change
        ),
    ]

    class _ChoiceClient:
        name = SERVER

        def __init__(self, name: str, cmd: list, **_kwargs: Any) -> None:
            self.tools = list(defs)

        def add_notification_handler(self, handler: Any) -> None:
            pass

        async def connect(self) -> None:
            pass

        async def register_tools(self, registry: Any, policy: Any = None) -> int:
            for tool_def in self.tools:
                register_mcp_tool(
                    registry,
                    server=SERVER,
                    tool=tool_def.name,
                    fn=_noop,
                    description=tool_def.description,
                    input_schema=tool_def.input_schema,
                    policy=policy,
                )
            return len(self.tools)

        async def disconnect(self) -> None:
            pass

    def _factory(name: str, cmd: list, **kwargs: Any) -> Any:
        return _ChoiceClient(name, cmd)

    import unittest.mock as mock

    manager = McpServerManager(registry=reg, event_bus=bus, working_dir=project)
    with mock.patch("src.core.mcp.manager.McpStdioClient", _factory):
        asyncio.run(
            manager.start_from_servers(
                [{"name": SERVER, "cmd": ["dummy-mcp"], "transport": "stdio"}],
                auto_register_default=True,
            )
        )

    read_entry = reg.get(model_facing_tool_name(SERVER, "read_report"))
    change_entry = reg.get(model_facing_tool_name(SERVER, "delete_row"))
    assert read_entry is not None and change_entry is not None
    assert read_entry.get("mcp_read_only") is True
    assert change_entry.get("mcp_read_only") is False


# ── item 2: an added server becomes a tool group without a pack ─────────────


def test_an_added_server_becomes_an_offered_group(env):
    from src.tools._registry import build_registry
    from src.tools.tool_group_tools import offered_groups

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(
        reg, SERVER, [("read_report", None), ("delete_row", None)]
    )
    orch = _orchestrator(reg, project)

    offered = offered_groups(orch)
    assert SERVER in offered
    assert {"git-write", "security"} <= set(offered)

    # A server that is not connected has no group.
    off = _orchestrator(reg, project, connected=())
    assert SERVER not in offered_groups(off)


def test_the_server_group_resolves_to_its_tools_read_only_first(env):
    from src.tools._registry import build_registry
    from src.tools.tool_group_tools import get_tools_for_group

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(
        reg,
        SERVER,
        [("read_report", None), ("delete_row", None), ("list_issues", None)],
    )
    orch = _orchestrator(reg, project)

    assert get_tools_for_group(SERVER, orch) == (
        model_facing_tool_name(SERVER, "read_report"),
        model_facing_tool_name(SERVER, "list_issues"),
        model_facing_tool_name(SERVER, "delete_row"),
    )
    # An unknown group still resolves to nothing.
    assert get_tools_for_group("nosuchgroup", orch) == ()


def test_the_server_costs_one_line_for_the_model(env):
    from src.tools._registry import build_registry

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(
        reg,
        SERVER,
        [("read_report", None), ("delete_row", None), ("list_issues", None)],
    )
    orch = _orchestrator(reg, project)

    schema = _group_schema(orch, rp.FRONTIER_RUNTIME_POLICY)
    description = str(schema["function"].get("description") or "")
    enum = _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)
    assert SERVER in enum
    assert SERVER in description

    # The tools themselves are not in the schema until the model asks.
    visible = {
        str(s["function"]["name"]) for s in _schemas(orch, rp.FRONTIER_RUNTIME_POLICY)
    }
    for tool in ("read_report", "delete_row", "list_issues"):
        assert model_facing_tool_name(SERVER, tool) not in visible


def test_loading_a_server_group_exposes_its_tools_on_the_next_turn(env):
    from src.tools._registry import build_registry

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(
        reg,
        SERVER,
        [("read_report", None), ("delete_row", None), ("list_issues", None)],
    )
    orch = _orchestrator(reg, project)

    before = dict(vars(orch))
    res = _call_load_group(orch, SERVER)
    after = dict(vars(orch))
    assert res["status"] == "ok"
    assert res["tools"] == [
        model_facing_tool_name(SERVER, "read_report"),
        model_facing_tool_name(SERVER, "list_issues"),
        model_facing_tool_name(SERVER, "delete_row"),
    ]
    changed = {key for key in after if before.get(key) != after.get(key)}
    assert changed == {"_loaded_tool_groups"}, "loading changes nothing else"

    visible = {
        str(s["function"]["name"]) for s in _schemas(orch, rp.FRONTIER_RUNTIME_POLICY)
    }
    assert model_facing_tool_name(SERVER, "read_report") in visible
    assert model_facing_tool_name(SERVER, "delete_row") in visible


def test_confirmation_before_a_change_stays(env):
    """The choice orders the tools; it does not approve any of them."""
    from src.tools._registry import build_registry
    from src.tools._tool import PermissionKind
    from src.tools.tool_group_tools import load_tool_group
    from src.tools.tools_config import PermissionLevel, get_tool_permission

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg, SERVER, [("read_report", None), ("delete_row", None)])

    # Every MCP tool asks before it runs, read-only or not.
    assert (
        get_tool_permission(model_facing_tool_name(SERVER, "read_report"))
        == PermissionLevel.PROMPT
    )
    assert (
        get_tool_permission(model_facing_tool_name(SERVER, "delete_row"))
        == PermissionLevel.PROMPT
    )
    # Loading the group itself needs no approval.
    assert load_tool_group.__tool_meta__.permission_kind == PermissionKind.NONE


def test_a_pack_managed_server_does_not_get_a_second_group(env):
    from src.tools._registry import build_registry
    from src.tools.tool_group_tools import offered_groups

    data, project = env
    _write_pack(
        data,
        "fakepack",
        ["*.blend"],
        [{"name": "fake-model", "description": "m", "server": SERVER, "tools": ["tool-1"]}],
    )
    (project / "scene.blend").write_text("", encoding="utf-8")
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg, SERVER, [("read_report", None)])
    orch = _orchestrator(reg, project)

    offered = offered_groups(orch)
    assert "fake-model" in offered
    assert offered.count(SERVER) == 0, "the pack group already covers the server"


def test_a_server_never_duplicates_a_builtin_group_name(env):
    from src.tools._registry import build_registry
    from src.tools.tool_group_tools import get_tools_for_group, offered_groups

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg, "security", [("read_report", None)])
    orch = _orchestrator(reg, project, connected=("security",))

    offered = offered_groups(orch)
    assert offered.count("security") == 1
    # The built-in group keeps its own tools.
    assert get_tools_for_group("security", orch) == ("security_scan",)


def test_the_compact_tier_can_load_groups(env):
    """PK-13 item 4: 9B and 12B models see the tool that loads groups."""
    from src.config.toolsets.loader import get_tools_for_toolset
    from src.tools._registry import build_registry

    _data, project = env
    assert "load_tool_group" in get_tools_for_toolset("compact-flat")
    assert "load_tool_group" in get_tools_for_toolset("standard-flat")

    reg = build_registry(working_dir=str(project))
    orch = _orchestrator(reg, project, connected=())
    for policy in (rp.COMPACT_RUNTIME_POLICY, rp.STANDARD_RUNTIME_POLICY):
        visible = {
            str(s["function"]["name"]) for s in _schemas(orch, policy)
        }
        assert "load_tool_group" in visible, policy.policy_tier


# ── the done-when: ten servers, a task that does not use them ───────────────


def test_ten_added_servers_cost_a_task_that_does_not_use_them_less_than_500_tokens(env):
    from src.core.orchestration.graph.tool_budget import estimate_tokens
    from src.tools._registry import build_registry

    _data, project = env
    servers = [f"srv{i}" for i in range(10)]
    # Four tools each: ten servers stay inside the 50-slot external-tool pool.
    tools = [
        ("read_report", None),
        ("list_issues", None),
        ("delete_row", None),
        ("write_note", None),
    ]

    reg = build_registry(working_dir=str(project))
    for server in servers:
        _register_server_tools(reg, server, tools)
    # The baseline: the same task with no server added at all.
    base_reg = build_registry(working_dir=str(project))
    base_orch = _orchestrator(base_reg, project, connected=())
    base_schemas = _schemas(base_orch, rp.FRONTIER_RUNTIME_POLICY)

    orch = _orchestrator(reg, project, connected=tuple(servers))
    schemas = _schemas(orch, rp.FRONTIER_RUNTIME_POLICY)

    # Each added server is one line: its group name, never its tools.
    enum = _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)
    for server in servers:
        assert server in enum
    visible = {str(s["function"]["name"]) for s in schemas}
    for server in servers:
        for tool_name, _hint in tools:
            assert model_facing_tool_name(server, tool_name) not in visible

    base_tokens = estimate_tokens(json.dumps(base_schemas, ensure_ascii=False))
    with_tokens = estimate_tokens(json.dumps(schemas, ensure_ascii=False))
    added_cost = with_tokens - base_tokens
    assert added_cost < 500, (
        f"ten added servers cost {added_cost} tokens "
        f"({base_tokens} -> {with_tokens}) for a task that does not use them"
    )


# ── item 3: long results, shortened, the whole result in a file ─────────────


def _stored_files(project: Path) -> List[Path]:
    folder = project / ".codingAgent" / "tool-output"
    return sorted(folder.iterdir()) if folder.is_dir() else []


def test_a_long_mcp_result_is_shortened_and_the_file_opens_with_read_file(env):
    from src.core.mcp.mcp_content import store_long_output
    from src.tools._file_io import read_file

    _data, project = env
    # Many short lines: read_file truncates one very long line, which is not
    # what this test is about.
    whole = "\n".join(["x" * 1_000] * 20)
    assert len(whole) > 8_000
    result = {"ok": True, "output": whole}

    shortened = store_long_output(project, "mcp__srv__big", result)

    assert shortened is not result
    assert result["output"] == whole, "the caller's result is not mutated"
    output = str(shortened["output"])
    assert len(output) < 8_000
    assert "read_file" in output, "the answer says what to do now"
    assert "..." in output

    files = _stored_files(project)
    assert len(files) == 1
    assert files[0].read_text(encoding="utf-8") == whole

    opened = read_file(str(files[0].relative_to(project)), workdir=project)
    assert opened["status"] == "ok"
    assert opened["content"] == whole


def test_a_short_mcp_result_is_untouched(env):
    from src.core.mcp.mcp_content import MCP_OUTPUT_MAX_CHARS, store_long_output

    _data, project = env
    at_limit = "x" * MCP_OUTPUT_MAX_CHARS
    just_over = "x" * (MCP_OUTPUT_MAX_CHARS + 1)

    same = store_long_output(project, "mcp__srv__small", {"ok": True, "output": at_limit})
    assert same["output"] == at_limit
    assert _stored_files(project) == []

    shortened = store_long_output(project, "mcp__srv__big", {"ok": True, "output": just_over})
    assert len(str(shortened["output"])) < len(just_over)
    assert len(_stored_files(project)) == 1


def test_a_structured_result_is_left_alone(env):
    from src.core.mcp.mcp_content import store_long_output

    _data, project = env
    result = {"ok": True, "output": {"rows": list(range(5_000))}}
    assert store_long_output(project, "mcp__srv__dump", result) == result
    assert _stored_files(project) == []


def test_a_long_result_with_pictures_keeps_the_pictures(env):
    from src.core.mcp.mcp_content import PICTURES, Picture, store_long_output

    _data, project = env
    picture = Picture(media_type="image/png", width=2, height=3, data=b"png-bytes")
    result = {"ok": True, "output": "x" * 20_000, PICTURES: [picture]}

    shortened = store_long_output(project, "mcp__srv__big", result)

    assert shortened.get(PICTURES) == [picture]
    assert len(str(shortened["output"])) < 8_000
    assert len(_stored_files(project)) == 1


def test_the_file_holds_the_whole_result_and_reading_it_redacts(env):
    from src.core.mcp.mcp_content import store_long_output
    from src.core.security.redaction import REDACTED_PLACEHOLDER
    from src.tools._file_io import read_file

    _data, project = env
    secret_part = f"Authorization: Bearer {_FAKE_TOKEN}"
    whole = ("head line\n" * 3_000) + secret_part + ("\ntail line" * 3_000)
    assert len(whole) > 8_000

    store_long_output(project, "mcp__srv__leaky", {"ok": True, "output": whole})

    files = _stored_files(project)
    assert len(files) == 1
    assert _FAKE_TOKEN in files[0].read_text(encoding="utf-8"), "the file keeps the whole result"

    opened = read_file(str(files[0].relative_to(project)), workdir=project)
    assert opened["status"] == "ok"
    assert _FAKE_TOKEN not in str(opened["content"]), "reading it does not leak the secret"
    assert REDACTED_PLACEHOLDER in str(opened["content"])


# ── break inputs a real user meets that the ticket does not name ────────────


def test_a_server_with_no_tools_offers_a_group_that_says_so(env):
    from src.tools._registry import build_registry
    from src.tools.tool_group_tools import offered_groups

    _data, project = env
    reg = build_registry(working_dir=str(project))
    orch = _orchestrator(reg, project)

    assert SERVER in offered_groups(orch)
    res = _call_load_group(orch, SERVER)
    assert res["status"] == "ok"
    assert res["tools"] == []
    assert "no tools" in res["message"]


def test_two_servers_whose_names_normalize_alike_share_one_group(env):
    from src.tools._registry import build_registry
    from src.tools.tool_group_tools import get_tools_for_group, offered_groups

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg, "My-Server", [("read_one", None)])
    _register_server_tools(reg, "my_server", [("read_two", None)])
    orch = _orchestrator(reg, project, connected=("My-Server", "my_server"))

    offered = offered_groups(orch)
    assert offered.count("my_server") == 1
    tools = get_tools_for_group("my_server", orch)
    assert model_facing_tool_name("My-Server", "read_one") in tools
    assert model_facing_tool_name("my_server", "read_two") in tools


def test_a_server_that_dropped_between_offer_and_load_is_reported(env):
    from src.tools._registry import build_registry

    _data, project = env
    reg = build_registry(working_dir=str(project))
    _register_server_tools(reg, SERVER, [("read_report", None)])
    orch = _orchestrator(reg, project)
    assert SERVER in _group_enum(orch, rp.FRONTIER_RUNTIME_POLICY)

    # The server disconnects before the model loads the group.
    orch.mcp_manager = _manager([])
    res = _call_load_group(orch, SERVER)
    assert res["status"] == "error"
    assert "not connected" in res["error"]
    assert orch._loaded_tool_groups == set()


def test_a_server_with_many_tools_keeps_the_read_ones_first(env):
    """A 40-tool server: the budget may cut, but the read tools survive."""
    from src.tools._registry import build_registry
    from src.tools.tool_group_tools import get_tools_for_group

    _data, project = env
    reg = build_registry(working_dir=str(project))
    tools = [("mutate_{:02d}".format(i), None) for i in range(20)]
    tools += [("read_{:02d}".format(i), None) for i in range(20)]
    _register_server_tools(reg, SERVER, tools)
    orch = _orchestrator(reg, project)

    resolved = get_tools_for_group(SERVER, orch)
    assert len(resolved) == 40
    first_20 = resolved[:20]
    assert all(name.endswith(tuple(f"read_{i:02d}" for i in range(20))) for name in first_20)

from src.core.orchestration.role_config import (
    CANONICAL_ROLES,
    get_role_config,
    is_tool_allowed_for_role,
    get_allowed_tools,
    get_denied_tools,
)


def test_canonical_roles_defined():
    assert "strategic" in CANONICAL_ROLES
    assert "operational" in CANONICAL_ROLES
    assert "reviewer" in CANONICAL_ROLES
    assert "analyst" in CANONICAL_ROLES
    assert "general" in CANONICAL_ROLES


def test_get_role_config():
    planner_config = get_role_config("planner")
    assert planner_config is not None
    assert "description" in planner_config
    assert "allowed_tools" in planner_config
    assert "denied_tools" in planner_config


def test_planner_role_blocks_writes():
    assert not is_tool_allowed_for_role("write_file", "planner")
    assert not is_tool_allowed_for_role("edit_file", "planner")
    assert is_tool_allowed_for_role("read_file", "planner")
    assert is_tool_allowed_for_role("grep", "planner")


def test_coder_role_allows_writes():
    # legacy name 'coder' should map to canonical 'operational'
    assert is_tool_allowed_for_role("write_file", "coder")
    assert is_tool_allowed_for_role("edit_file", "coder")
    assert is_tool_allowed_for_role("read_file", "coder")


def test_reviewer_role_denies_writes():
    assert not is_tool_allowed_for_role("write_file", "reviewer")
    assert not is_tool_allowed_for_role("edit_file", "reviewer")
    assert is_tool_allowed_for_role("run_tests", "reviewer")
    assert is_tool_allowed_for_role("run_linter", "reviewer")


def test_researcher_role_allows_search():
    # legacy 'researcher' maps to 'analyst'
    assert is_tool_allowed_for_role("grep", "researcher")
    assert is_tool_allowed_for_role("find_symbol", "researcher")
    assert not is_tool_allowed_for_role("write_file", "researcher")
    assert not is_tool_allowed_for_role("run_tests", "researcher")


def test_get_allowed_tools():
    planner_tools = get_allowed_tools("planner")
    assert "read_file" in planner_tools
    assert "grep" in planner_tools
    assert "write_file" not in planner_tools


def test_get_denied_tools():
    planner_denied = get_denied_tools("planner")
    assert "write_file" in planner_denied
    assert "edit_file" in planner_denied

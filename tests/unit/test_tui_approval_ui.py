import pytest

from tui.tui_src.ui.approval_ui import approval_button_id_for_item, is_handled_approval_button_id, parse_approval_button


def test_approval_button_id_for_item_maps_decisions() -> None:
    assert approval_button_id_for_item("bash", "allow", "abc") == "btn_bash_allow_abc"
    assert approval_button_id_for_item("bash", "deny", "abc") == "btn_bash_deny_abc"
    assert approval_button_id_for_item("tool", "allow", "abc") == "btn_tool_perm_allow_abc"
    assert approval_button_id_for_item("tool", "always", "abc") == "btn_tool_perm_always_abc"
    assert approval_button_id_for_item("tool", "deny", "abc") == "btn_tool_perm_deny_abc"


def test_is_handled_approval_button_id() -> None:
    assert is_handled_approval_button_id("btn_approve_plan")
    assert is_handled_approval_button_id("btn_doom_deny_1")
    assert not is_handled_approval_button_id("btn_random")


def test_parse_approval_button() -> None:
    assert parse_approval_button("btn_bash_allow_x") == ("bash_allow", "x")
    assert parse_approval_button("btn_tool_perm_always_t1") == ("tool_always", "t1")
    assert parse_approval_button("btn_approve_plan") == ("approve_plan", "")
    assert parse_approval_button("btn_nope") is None


@pytest.mark.parametrize(
    ("prefix", "action"),
    [
        ("btn_bash_allow_", "bash_allow"),
        ("btn_bash_deny_", "bash_deny"),
        ("btn_tool_perm_allow_", "tool_allow"),
        ("btn_tool_perm_deny_", "tool_deny"),
        ("btn_tool_perm_always_", "tool_always"),
        ("btn_deny_fb_send_", "deny_feedback_send"),
        ("btn_deny_fb_skip_", "deny_feedback_skip"),
        ("btn_doom_allow_", "doom_allow"),
        ("btn_doom_deny_", "doom_deny"),
    ],
)
def test_approval_parser_preserves_entire_suffix(prefix: str, action: str) -> None:
    suffix = "tool_with_underscores_123"
    assert parse_approval_button(prefix + suffix) == (action, suffix)
    assert is_handled_approval_button_id(prefix + suffix)

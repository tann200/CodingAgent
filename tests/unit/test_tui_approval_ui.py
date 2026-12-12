from tui.tui_src.ui.approval_ui import approval_button_id_for_item, is_handled_approval_button_id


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

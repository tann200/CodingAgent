from tui.tui_src.ui.tool_formatting import fmt_args, plan_bar, render_question_block


def test_fmt_args_truncates_long_values_and_redacts_content() -> None:
    out = fmt_args({"path": "a.py", "content": "hello", "query": "x" * 130})
    assert 'path="a.py"' in out
    assert "content=<5 chars>" in out
    assert "…" in out


def test_plan_bar_renders_progress() -> None:
    assert plan_bar(3, 10) == "▓▓▓▒▒▒▒▒▒▒"
    assert plan_bar(0, 0) == ""


def test_render_question_block_handles_question_and_result() -> None:
    block = render_question_block({"question": "Proceed?"}, '{"answer":"yes"}')
    assert "# Questions" in block
    assert "Proceed?" in block
    assert "yes" in block

from tui.tui_src.ui.tool_formatting import safe_dom_id


def test_safe_dom_id_preserves_valid_ids_and_handles_numeric_ids() -> None:
    assert safe_dom_id("tool_123") == "tool_123"
    assert safe_dom_id("123").startswith("id_123_")
    assert safe_dom_id("").startswith("id__")
    assert safe_dom_id("a:b") != safe_dom_id("a/b")


def test_safe_dom_id_is_stable_and_dom_safe() -> None:
    raw = "tool:123/abc?x=1"
    dom = safe_dom_id(raw)
    assert dom == safe_dom_id(raw)
    assert dom != raw
    assert all(ch.isalnum() or ch in "-_" for ch in dom)

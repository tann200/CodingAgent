"""FA26-69: messages that say what to do next; each case cost several turns on 2026-12-28."""

from src.tools._bash_steps import parse_steps
from src.tools._edit_matcher import _find_closest_block_hint as hint
from src.tools._security import needs_approval

LINE = '        throw new Error(`Unexpected closing tag "{{/${t.kind}}}" without an open block`);'
FILE = f"  if (a) {{\n{LINE}\n  }}\n"


def test_one_missing_brace_is_shown():
    text = hint(FILE, FILE.replace("}}}", "}}"))
    first = text.splitlines()[0]
    assert first.startswith("First difference, line 2: the file has ") and "}}}\"" in first
    assert text.count("Closest match near lines 1-3") == 1


def test_a_line_that_ends_early_and_one_that_is_longer():
    assert "First difference, line 2" in hint(FILE, FILE.replace(";", ""))
    assert "First difference, line 2" in hint(FILE, FILE.replace(");", ");;"))


def test_little_in_common_names_no_difference():
    assert "First difference" not in hint(FILE, "  if (a) {\n  something_else_entirely();\n  }\n")


def test_a_refused_command_names_the_tool():
    assert "delete_file" in needs_approval("rm") and "glob" in needs_approval("find")
    assert "pip" in needs_approval("curl")


def test_cat_at_the_end_changes_nothing():
    assert parse_steps("node a.js | cat")[0].filters[0](["x"]) == ["x"]
    assert parse_steps("node a.js | cat b.txt") is None

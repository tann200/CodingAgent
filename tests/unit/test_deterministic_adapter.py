"""The DeterministicAdapter's exhaustion contract (the nudge's turn economy).

The loop's append-only nudge contract: "sent once per run, the model may
finish again — the second declaration is accepted."  A scripted model
asked to go on must therefore produce a second declaration.  When its
scenario is exhausted:

* a last step that was a **declaration** is re-said (the model repeats
  its completion — the loop accepts it; the TUI system e2e saw the
  meta-response land in the bridge history instead of the declaration
  when the nudge started riding the continue path, 2027-01-01);
* a last step that was a **tool call** has nothing to re-say: the
  meta-response ends the loop as before, rather than repeating the tool
  call until the turn cap.

The e2e smoke's ScriptedLocalModelAdapter already uses the repeat-the-last
convention; this unifies the deterministic mock toward it for the
declaration case.
"""

from __future__ import annotations

from tests.integration.mocks.deterministic_adapter import DeterministicAdapter

TOOL_CALL = (
    "```yaml\nname: write_file\narguments:\n"
    "  path: note.txt\n  content: hello\n```"
)
DECLARATION = "Created note.txt in the workspace."


def _text(adapter: DeterministicAdapter) -> str:
    return str(adapter.generate([])["choices"][0]["message"]["content"])


def test_steps_are_served_in_order() -> None:
    adapter = DeterministicAdapter(scenarios={"s": [TOOL_CALL, DECLARATION]})
    adapter.set_scenario("s")
    assert _text(adapter) == TOOL_CALL
    assert _text(adapter) == DECLARATION


def test_exhaustion_after_a_declaration_repeats_it() -> None:
    """The model re-declares: the loop's second-declaration contract."""
    adapter = DeterministicAdapter(scenarios={"s": [TOOL_CALL, DECLARATION]})
    adapter.set_scenario("s")
    _text(adapter)
    _text(adapter)
    assert _text(adapter) == DECLARATION


def test_exhaustion_after_a_tool_call_keeps_the_meta_response() -> None:
    """Nothing to re-say: the meta-response ends the loop as before."""
    adapter = DeterministicAdapter(scenarios={"s": [TOOL_CALL]})
    adapter.set_scenario("s")
    _text(adapter)
    assert _text(adapter) == "Scenario completed."

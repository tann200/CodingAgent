"""SM-7 / TG-35: output discipline on the operational role — red-first pins.

Measurement first (the SM-7 card: "measure first on the SM-3 data"): the
SM-3 rerun data (22 of 25 CA cells with traces) splits CA output into
tool payloads (write_file 4.0%, edit 4.7%, other tool args 4.9%) and a
prose+reasoning residual of 86.3% — the rerun artifacts cannot separate
reasoning from prose (no Basalt log for the rerun window), and the
per-turn arithmetic says reasoning dominates.  The card's candidates
targeting the smaller parts (full-file writes, edit hints) are therefore
not the work; the one the measurement licenses is the card's "shorten
the final report": a hard cap on the final answer in the role file the
MEDIUM tier receives (``operational.md`` — qwen4-35b classifies MEDIUM
and takes the base role; the frontier variant is left for a later
ticket, one change at a time).

The word-for-word rule (the SM-7 trap): the file shrinks — the cap
replaces the soft "reply concisely" sentence and the duplicated
"say in your answer what you ran" instruction goes with the cap owning
it.
"""

from __future__ import annotations

from pathlib import Path

ROLE_FILE = (
    Path(__file__).resolve().parents[2] / "src" / "config" / "agent-brain" / "roles" / "operational.md"
)

#: The word-for-word ratchet: the file was 421 words before SM-7; the
#: final-report cap replaces the soft sentence and the duplicated
#: "say in your answer" instruction goes — the file must not grow.
MAX_WORDS = 421


def test_the_final_report_has_a_hard_cap():
    text = ROLE_FILE.read_text(encoding="utf-8")
    assert "at most eight lines" in text
    assert "what changed (file:line), checks run, what is left" in text


def test_the_soft_conciseness_sentence_is_replaced():
    text = ROLE_FILE.read_text(encoding="utf-8")
    assert "Reply concisely with what changed" not in text


def test_the_duplicated_say_what_you_ran_is_gone():
    text = ROLE_FILE.read_text(encoding="utf-8")
    assert "say in your answer what you ran" not in text
    # The checks instruction survives — the Completion cap owns it.
    assert "checks run" in text


def test_the_role_file_does_not_grow():
    text = ROLE_FILE.read_text(encoding="utf-8")
    words = len(text.split())
    assert words <= MAX_WORDS, f"operational.md grew to {words} words (ratchet {MAX_WORDS})"

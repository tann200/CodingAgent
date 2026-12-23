"""tool_result_safety.py — production-path sanitization for tool results.

P1.1 (audit CRITICAL-1): ``detect_prompt_injection`` existed and was unit-tested,
but its only call sites were ``execution_node`` and ``execution_lifecycle`` —
both legacy-only nodes that neither the frontier nor the lite production graph
contains.  Untrusted content (file reads, web fetches, grep over third-party
code) therefore reached the model context completely unannotated on the path
that actually runs.

``sanitize_tool_result`` is the single choke point every production tool result
passes through.  It is kept separate from the node so the policy is testable
without constructing a graph, and so the node file stays within its size guard.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from src.core.orchestration.graph.nodes.tool_output_truncation import (
    detect_prompt_injection,
    truncate_tool_output,
)
from src.core.security.redaction import redact_data
from src.core.security.untrusted_envelopes import wrap_untrusted
from src.tools.tools_config import resolve_tool_alias

logger = logging.getLogger(__name__)

# SEC23-M3: high-risk read tools whose *content-bearing* fields carry untrusted
# material (file bytes, grep hits, shell output).  Keys are canonical names;
# aliases (read/cat/open/fs.read, search/rg, shell/run/cmd, ...) are resolved
# via TOOL_ALIASES so newly added aliases are covered automatically.  Fields
# deliberately excluded: grep's structured ``matches`` list (paths only),
# bash's ``command`` (model-authored), read_file's ``nested_instructions``
# (already fenced upstream as <project_instructions>).  Web/MCP tools are
# wrapped upstream (web_content/mcp_result) and mutating-tool outputs stay
# outside the fence.
_ENVELOPE_FIELDS: dict[str, tuple[str, ...]] = {
    "read_file": ("content",),
    "read_file_chunk": ("content",),
    "read_file_bytes": ("content",),
    "grep": ("output",),
    "bash": ("stdout", "stderr"),
}


def sanitize_tool_result(
    result: Mapping[str, Any],
    *,
    marker_label: str = "frontier_loop",
    log: Any = None,
) -> dict:
    """Scan *result* for prompt injection, then cap its large text fields.

    Detection runs **before** truncation on purpose.  Truncation keeps the head
    of each large field, so scanning afterwards would miss an injection sitting
    in the truncated tail — precisely the case where untrusted content is most
    likely to be smuggled in (a long file with a late instruction).

    The ``_prompt_injection_detected`` flag is a dict key rather than body text,
    so it survives truncation and always reaches the model in the serialized
    ``tool_execution_result`` even when the inline warning is itself cut off by
    the byte cap.

    Args:
        result:       Raw tool result.  Non-dict mappings are coerced to dict.
        marker_label: Label used in the truncation marker.
        log:          Optional logger; defaults to this module's logger.

    Returns:
        A dict carrying the (possibly annotated) result.  Never raises: a failed
        scan keeps the tool output but marks it untrusted so the model cannot
        mistake it for vetted content.
    """
    _log = log or logger
    try:
        scanned: Any = detect_prompt_injection(result, logger=_log)
    except Exception:
        _log.warning(
            "sanitize_tool_result: prompt-injection scan failed; "
            "annotating result as untrusted",
            exc_info=True,
        )
        scanned = dict(result)
        scanned["_prompt_injection_detected"] = True
        scanned["_prompt_injection_scan_failed"] = True
    scanned = redact_data(scanned)
    return truncate_tool_output(scanned, marker_label=marker_label)


def envelope_untrusted_reads(tool_name: Any, result: Any) -> Any:
    """Wrap high-risk read outputs in nonce-fenced ``<untrusted_content>`` envelopes.

    SEC23-M3: the injection heuristic (``detect_prompt_injection``) is an
    *additional signal*, not a containment boundary — 17 regexes miss novel
    phrasings.  This fence makes the trust boundary structural: whatever a
    read tool returns is explicitly marked untrusted before it reaches model
    context.  ``wrap_untrusted`` escapes forged closers (case, whitespace and
    nonce variants, including this tag's own), strips invisible Unicode, and
    neutralizes forged structural openers, so the payload cannot break out of
    its container.

    Called from the dispatch loop AFTER ``sanitize_tool_result`` so that
    detection runs on raw content and the appended detection warning lands
    inside the fence.  The input dict is never mutated (a copy is returned
    when something is wrapped), so the read-dedup cache keeps storing raw
    results and re-wrapping a cached hit cannot nest envelopes.

    Never raises: on any internal error the result is returned unwrapped —
    detection and redaction already ran — with a warning logged.
    """
    try:
        if not isinstance(result, dict):
            return result
        try:
            canonical = resolve_tool_alias(str(tool_name))
        except Exception:
            canonical = str(tool_name)
        fields = _ENVELOPE_FIELDS.get(canonical)
        if not fields:
            return result
        out = dict(result)
        wrapped = False
        for field in fields:
            value = out.get(field)
            if isinstance(value, str) and value:
                out[field] = wrap_untrusted(
                    "untrusted_content", value, attrs={"tool": canonical}
                )
                wrapped = True
        return out if wrapped else result
    except Exception:
        logger.warning(
            "envelope_untrusted_reads: envelope wrap failed for %r; "
            "returning result unwrapped",
            tool_name,
            exc_info=True,
        )
        return result

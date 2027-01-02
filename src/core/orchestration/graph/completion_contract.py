"""Evidence-based completion contracts for agent tasks (audit Phase 1 Item 1).

Distinguishes between:
1. Mutating tasks: require side-effect evidence (e.g. modified files, successful file/shell mutations).
2. Inspection/read-only tasks: require read actions or inspection findings.
3. Informational tasks: require non-empty answer content.

Rejects false completion when:
- Model output is empty / whitespace with no tools called.
- A mutating task produces only text without any files modified or mutation tools executed.
- Modifying tools or shell commands reported failure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Set

from src.tools.constants import MODIFYING_TOOLS


#: A planning run of the ticket loop writes tickets, not the files that they name.
PLANNING_MARK = "[TICKET-LOOP PLANNING]"
_BACKGROUND_RE = re.compile(r"<task_background>.*?</task_background>", re.DOTALL)

#: The nudge rejections of the append-only nudges (SM-3 candidate 1, SM-3
#: candidate 3, SM-6 finish check).  A nudge rejection is a "keep going"
#: signal, not a failed mutation: the loop stores it as last_result, and
#: the next completion declaration re-evaluates the contract with it.
#: Without the exemption below, the nudge's own error replays as
#: mutation_failed on every following declaration -- the "sent once, the
#: second declaration is accepted" design collapses (the 2027-01-01 full
#: run caught it: six rejections from one nudge).
_NUDGE_REJECTION_CODES = frozenset({
    "repo_test_check_sent", "zero_net_change_sent", "finish_check_sent",
})


def as_background(text: str) -> str:
    """Mark text that a run needs to know but is not asked to do.

    The ticket loop tells each run the whole goal and the other tickets.  Without the
    mark the files named there counted as deliverables of this run, which then failed
    and lost its correct edits.
    """
    inner = re.sub(r"(?i)<(/?)task_background>", r"[\1task_background]", text)
    return f"<task_background>\n{inner}\n</task_background>"


def without_background(task: str) -> str:
    """Return the part of *task* that is the request itself."""
    text = (task or "").strip()
    if text.startswith(PLANNING_MARK):
        return text.split("\n", 1)[0]
    return _BACKGROUND_RE.sub("", text).strip() or text


class TaskType(str, Enum):
    MUTATING = "mutating"
    READ_ONLY = "read_only"
    INFORMATIONAL = "informational"


_MUTATION_REGEX = re.compile(
    r"\b(?:"
    r"create|creating|write|writing|edit|editing|modify|modifying|update|updating|patch|patching|"
    r"delete|deleting|remove|removing|fix|fixing|refactor|refactoring|implement|implementing|"
    r"add|adding|replace|replacing|rename|renaming|"
    r"make|change|set|convert|revert|restore|format|upgrade|downgrade|install|move|wrap|extract|inline"
    r")\b.*?(?:"
    r"\.(?:py|ts|js|json|md|txt|ya?ml|html|css|sh|rs|go|java|c|cpp)|"
    r"\b(?:file|files|code|function|class|method|test|tests|module|endpoint|bug|script|directory|folder|package|repo|dependency|dependencies|config|configuration)\b"
    r")|"
    r"\b(?:fix|resolve|repair)\s+(?:the\s+)?(?:bug|issue|error|failure|test|typo|crash)\b|"
    r"\b(?:implement|build|develop|create)\s+(?:a\s+|the\s+)?(?:feature|function|class|endpoint|component|api|module)\b|"
    r"\b(?:add|insert)\s+(?:a\s+|the\s+)?(?:function|class|method|test|endpoint|import|line)\b",
    re.IGNORECASE | re.DOTALL,
)

_READ_ONLY_REGEX = re.compile(
    r"\b(?:"
    r"find|search|grep|locate|where\s+is|inspect|look\s+at|show\s+me|list|read|view|check\s+if"
    r")\b",
    re.IGNORECASE,
)

_READ_ONLY_OVERRIDE_REGEX = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you)\s+)?(?:how\s+(?:to|does|do|can)|explain|why\b|what\s+(?:is|are)|describe|summarize|tell\s+me\s+about|walk\s+me\s+through)\b",
    re.IGNORECASE,
)

_COMPOUND_IMPERATIVE_MUTATION_REGEX = re.compile(
    r"\b(?:and|then)\s+(?:please\s+)?(?:fix|update|edit|create|write|add|remove|delete|modify|implement|refactor|patch|rename)\b",
    re.IGNORECASE,
)

_SHELL_TOOL_NAMES = frozenset(
    {"bash", "run_bash", "execute_bash", "run_command", "execute_command"}
)

_MODIFYING_TOOL_NAMES = frozenset(
    MODIFYING_TOOLS
    | {
        "write_file",
        "edit_file",
        "create_file",
        "delete_file",
        "rename_file",
        "apply_patch",
        "patch",
        "bash",
        "run_bash",
        "execute_bash",
        "run_command",
        "execute_command",
    }
)

_FILE_MUTATING_TOOL_NAMES = _MODIFYING_TOOL_NAMES - _SHELL_TOOL_NAMES


@dataclass
class CompletionContractVerdict:
    is_complete: bool
    task_type: TaskType
    failure_reason: Optional[str] = None
    error_code: Optional[str] = None
    evidence: Optional[Dict[str, Any]] = None


def classify_task(
    task: str,
    current_plan: Optional[List[Dict[str, Any]]] = None,
    affected_files: Optional[List[str]] = None,
) -> TaskType:
    """Classify a task into MUTATING, READ_ONLY, or INFORMATIONAL."""
    if affected_files and len(affected_files) > 0:
        return TaskType.MUTATING

    if current_plan:
        for step in current_plan:
            action = step.get("action") or step.get("tool") or ""
            desc = step.get("description") or ""
            if action in _MODIFYING_TOOL_NAMES:
                return TaskType.MUTATING
            if _MUTATION_REGEX.search(desc) or _MUTATION_REGEX.search(action):
                return TaskType.MUTATING

    cleaned_task = (task or "").strip()
    if _READ_ONLY_OVERRIDE_REGEX.search(cleaned_task):
        # Compound prompts like "Explain why auth.py fails and fix the bug" still request mutations.
        if _COMPOUND_IMPERATIVE_MUTATION_REGEX.search(cleaned_task) and _MUTATION_REGEX.search(
            cleaned_task
        ):
            return TaskType.MUTATING
        if _READ_ONLY_REGEX.search(cleaned_task):
            return TaskType.READ_ONLY
        return TaskType.INFORMATIONAL

    if _MUTATION_REGEX.search(cleaned_task):
        return TaskType.MUTATING

    if _READ_ONLY_REGEX.search(cleaned_task):
        return TaskType.READ_ONLY

    return TaskType.INFORMATIONAL


_NAMED_CREATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # "create a file called hello.py", "writing a README.md", "create a test file test_math.py"
    re.compile(
        r"\b(?:create|creating|write|writing|add|adding)\s+(?:a\s+)?(?:new\s+)?(?:test\s+|python\s+|config\s+|shared\s+)?(?:file|module)?\s*(?:called|named)?\s*`?([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})`?",
        re.IGNORECASE,
    ),
    # "into a new file user_validator.py", "into constants.py"
    re.compile(
        r"\binto\s+(?:a\s+)?(?:new\s+)?(?:shared\s+)?(?:file|module)?\s*`?([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})`?",
        re.IGNORECASE,
    ),
    # "split X into two files: math_utils.py (...) and string_utils.py (...)"
    re.compile(
        r"\bsplit\b[^\n]*?\binto\s+(?:two|three|multiple|\d+)\s+(?:separate\s+)?(?:files|modules)\s*[:\-]\s*(.+?)(?:\.\s+[A-Z]|\.$|\n|$)",
        re.IGNORECASE,
    ),
    # "writing comprehensive unit tests in test_math_ops.py"
    re.compile(
        r"\b(?:write|writing|create|creating|add|adding)\b[^\n]{0,60}?\b(?:tests?|specs?|documentation|readme)\s+in\s+(?:a\s+)?(?:new\s+)?(?:file\s+)?`?([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})`?",
        re.IGNORECASE,
    ),
)

_FILENAME_TOKEN_RE = re.compile(r"`?([A-Za-z0-9_./-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|rb|json|yaml|yml|toml|md|txt|sh))`?")


_KNOWN_FILE_EXTENSIONS: frozenset[str] = frozenset(
    {
        "py", "pyi", "pyw", "js", "jsx", "ts", "tsx", "mjs", "cjs",
        "go", "rs", "java", "kt", "rb", "php", "c", "cc", "cpp", "h", "hpp",
        "cs", "swift", "scala", "sh", "bash", "zsh", "ps1", "sql",
        "json", "yaml", "yml", "toml", "ini", "cfg", "conf", "xml",
        "html", "htm", "css", "scss", "sass", "less", "md", "rst", "txt",
        "csv", "tsv", "env", "lock", "dockerfile", "makefile",
    }
)


def extract_requested_new_files(task: str) -> List[str]:
    """Conservatively extract explicitly requested target filenames to create."""
    cleaned = (task or "").strip()
    if not cleaned:
        return []
    found: List[str] = []
    seen: Set[str] = set()
    for idx, pat in enumerate(_NAMED_CREATE_PATTERNS):
        for m in pat.finditer(cleaned):
            raw = m.group(1) or ""
            candidates = _FILENAME_TOKEN_RE.findall(raw) if idx == 2 else [raw]
            for cand in candidates:
                norm = cand.strip("`\"'.,;:()[]{}").lstrip("./")
                if not norm or ("/" in norm and norm.startswith("http")):
                    continue
                if "." not in norm:
                    continue
                ext = norm.rsplit(".", 1)[-1].lower()
                # O-C3: Require a known file extension so Python dotted identifiers
                # (e.g. `self.cache`, `os.environ`) are never flagged as missing files.
                if ext not in _KNOWN_FILE_EXTENSIONS:
                    continue
                if norm not in seen:
                    seen.add(norm)
                    found.append(norm)
    return found


def _find_missing_deliverables(
    task: str,
    modified_files: Set[str],
    working_dir: Optional[str],
) -> List[str]:
    """Return explicitly requested new filenames that are neither modified nor present on disk."""
    requested = extract_requested_new_files(task)
    if not requested:
        return []
    from pathlib import Path as _Path

    mod_norm = {str(m).replace("\\", "/").lstrip("./") for m in modified_files}
    mod_basenames = {_Path(m).name for m in mod_norm}
    wd = _Path(working_dir) if working_dir else None

    missing: List[str] = []
    for req in requested:
        req_norm = req.replace("\\", "/").lstrip("./")
        if req_norm in mod_norm or _Path(req_norm).name in mod_basenames:
            continue
        if wd is not None and (wd / req_norm).exists():
            continue
        missing.append(req_norm)
    return missing


def evaluate_completion_contract(
    task: str,
    content_text: Optional[str] = None,
    tool_calls_count: int = 0,
    modified_files: Optional[Set[str] | List[str]] = None,
    current_plan: Optional[List[Dict[str, Any]]] = None,
    affected_files: Optional[List[str]] = None,
    last_result: Optional[Mapping[str, Any]] = None,
    errors: Optional[List[str]] = None,
    last_tool_name: Optional[str] = None,
    mutating_tool_calls_count: int = 0,
    working_dir: Optional[str] = None,
    unpaid_validation_debt: Optional[List[str]] = None,
) -> CompletionContractVerdict:
    """Evaluate whether completion criteria are genuinely satisfied by concrete evidence."""
    cleaned_task = without_background(task)
    if not cleaned_task:
        return CompletionContractVerdict(
            is_complete=True,
            task_type=TaskType.INFORMATIONAL,
        )

    task_type = classify_task(
        task=cleaned_task,
        current_plan=current_plan,
        affected_files=affected_files,
    )

    # 1. Reject empty response when no actions were taken
    text_content = (content_text or "").strip()
    has_completed_plan = bool(current_plan and all(step.get("completed", False) for step in current_plan))
    if content_text is not None and not text_content and tool_calls_count == 0 and not has_completed_plan:
        return CompletionContractVerdict(
            is_complete=False,
            task_type=task_type,
            failure_reason="Model returned empty response without tool calls or explanation",
            error_code="empty_response",
        )

    # 2. Mutating tasks require evidence of successful modification
    if task_type == TaskType.MUTATING:
        mod_set = set(modified_files or [])
        has_modified_files = len(mod_set) > 0

        # Check last result status if present
        last_ok: Optional[bool] = None
        last_status: Optional[str] = None
        if isinstance(last_result, Mapping):
            last_ok = last_result.get("ok")
            last_status = last_result.get("status")
            res_inner = last_result.get("result")
            if last_ok is None and isinstance(res_inner, Mapping):
                last_ok = res_inner.get("ok")
                last_status = res_inner.get("status")

        # A nudge rejection (see _NUDGE_REJECTION_CODES) is not a failed
        # mutation: it asked the model to go on, and the declaration that
        # follows it must be able to stand.
        last_error_code = (
            str(last_result.get("error_code") or "")
            if isinstance(last_result, Mapping) else ""
        )
        last_is_nudge_rejection = last_error_code in _NUDGE_REJECTION_CODES

        last_failed = (
            (last_ok is False or last_status in ("error", "failed"))
            and not last_is_nudge_rejection
        )
        if last_failed:
            err_msg = ""
            if isinstance(last_result, Mapping):
                _nested_res = last_result.get("result")
                _nested_err = _nested_res.get("error") if isinstance(_nested_res, Mapping) else None
                err_msg = str(last_result.get("error") or _nested_err or "Mutation action failed")
            return CompletionContractVerdict(
                is_complete=False,
                task_type=TaskType.MUTATING,
                failure_reason=err_msg or "Mutation action failed",
                error_code="mutation_failed",
            )

        missing_hint = ""
        # AU-9 (F-1): when nothing was modified, the acceptance criteria may
        # already be met by existing artifacts.  Computed once: the O-C4
        # failure path below accepts on this evidence, and every
        # zero-change acceptance records it.  Fail-closed: a deliverable
        # that was never created keeps the hint and still rejects.
        already_satisfied: List[str] = []
        if working_dir is not None and not has_modified_files:
            _missing_initial = _find_missing_deliverables(cleaned_task, set(), working_dir)
            if _missing_initial:
                missing_hint = (
                    " Missing requested file(s): "
                    + ", ".join(_missing_initial)
                    + " — call write_file to create them."
                )
            else:
                already_satisfied = extract_requested_new_files(cleaned_task)

        if tool_calls_count == 0:
            return CompletionContractVerdict(
                is_complete=False,
                task_type=TaskType.MUTATING,
                failure_reason=(
                    "Task requested code or file modifications, but no mutating tools were executed (text-only response)."
                    + missing_hint
                ),
                error_code="unverified_text_only_completion",
            )

        if not has_modified_files:
            # O-C4: Bare shell commands (e.g. bash("ls")) followed by read_file must NOT
            # satisfy a MUTATING task; require a real file-mutating tool call.
            is_file_mutating_tool = (
                last_tool_name is not None and last_tool_name in _FILE_MUTATING_TOOL_NAMES
            ) or (
                mutating_tool_calls_count > 0
                and (last_tool_name is None or last_tool_name not in _SHELL_TOOL_NAMES)
            )
            if not (is_file_mutating_tool and (last_ok is True or last_status == "ok")):
                if not already_satisfied:
                    return CompletionContractVerdict(
                        is_complete=False,
                        task_type=TaskType.MUTATING,
                        failure_reason=(
                            "Task requested code or file modifications, but no files were modified."
                            + missing_hint
                        ),
                        error_code="unverified_mutation_missing",
                    )
                # AU-9 (F-1): the criteria are already met by existing
                # artifacts — fall through; the checks below (REM-02, the
                # SM-5 audit, the debt) still apply, and the acceptance
                # records the existing artifacts as evidence.

        # REM-02 (CRIT-03): Always enforce named deliverables and red->green debt
        # before accepting completion — no tool shortcut may bypass these checks.
        audit_open: List[Dict[str, Any]] = []
        audit_symbol: List[Dict[str, Any]] = []
        if working_dir is not None:
            missing_files = _find_missing_deliverables(cleaned_task, mod_set, working_dir)
            if missing_files:
                return CompletionContractVerdict(
                    is_complete=False,
                    task_type=TaskType.MUTATING,
                    failure_reason=(
                        "Requested deliverable file(s) not created yet: "
                        + ", ".join(missing_files)
                    ),
                    error_code="missing_named_deliverable",
                    evidence={"modified_files": list(mod_set), "missing_files": missing_files},
                )

            # SM-5 / TG-34 (V1): numbered-requirement completion audit.  The
            # never-created case is already covered above; the audit catches
            # the item whose file exists but was never touched.  Log-only by
            # default (recorded on the success evidence, never blocking);
            # the hard block ships after the dev-set false-alarm check.
            from src.core.orchestration.graph.requirement_audit import (
                NUMBERED_REQUIREMENT_ERROR_CODE,
                audit_numbered_requirements,
                blocking_enabled,
                describe_open_requirements,
            )

            audit = audit_numbered_requirements(cleaned_task, mod_set, working_dir)
            audit_open = [item.to_evidence() for item in audit.open_items]
            audit_symbol = [item.to_evidence() for item in audit.symbol_only]
            if audit_open and blocking_enabled():
                return CompletionContractVerdict(
                    is_complete=False,
                    task_type=TaskType.MUTATING,
                    failure_reason=describe_open_requirements(audit),
                    error_code=NUMBERED_REQUIREMENT_ERROR_CODE,
                    evidence={"modified_files": list(mod_set), "open_requirements": audit_open},
                )

        if unpaid_validation_debt:
            return CompletionContractVerdict(
                is_complete=False,
                task_type=TaskType.MUTATING,
                failure_reason=(
                    "Opportunistic red->green validation debt unpaid — re-run failing validation "
                    "command(s) after your edits: " + ", ".join(unpaid_validation_debt)
                ),
                error_code="unpaid_red_green_validation_debt",
                evidence={"modified_files": list(mod_set), "unpaid_validation_debt": list(unpaid_validation_debt)},
            )

        evidence: Dict[str, Any] = (
            {"modified_files": list(mod_set)}
            if has_modified_files
            else {"last_result": last_result, "last_tool_name": last_tool_name}
        )
        if already_satisfied:
            # AU-9 (F-1): the settlement says why a zero-change run is
            # complete — the artifacts already existed.
            evidence["already_satisfied_by_existing_artifacts"] = already_satisfied
        if audit_open:
            # Log-only rollout: the open items are recorded, never blocking.
            evidence["open_numbered_requirements"] = audit_open
        if audit_symbol:
            evidence["symbol_only_requirements"] = audit_symbol
        return CompletionContractVerdict(
            is_complete=True,
            task_type=TaskType.MUTATING,
            evidence=evidence,
        )

    # 3. Read-only tasks
    if task_type == TaskType.READ_ONLY:
        if not text_content and tool_calls_count == 0:
            return CompletionContractVerdict(
                is_complete=False,
                task_type=TaskType.READ_ONLY,
                failure_reason="No inspection output or results returned",
                error_code="empty_inspection",
            )
        return CompletionContractVerdict(
            is_complete=True,
            task_type=TaskType.READ_ONLY,
            evidence={"text_length": len(text_content), "tool_calls_count": tool_calls_count},
        )

    # 4. Informational tasks
    if content_text is None or text_content or has_completed_plan or tool_calls_count > 0:
        return CompletionContractVerdict(
            is_complete=True,
            task_type=TaskType.INFORMATIONAL,
            evidence={"text_length": len(text_content), "has_completed_plan": has_completed_plan},
        )

    return CompletionContractVerdict(
        is_complete=False,
        task_type=TaskType.INFORMATIONAL,
        failure_reason="Empty response for informational query",
        error_code="empty_response",
    )


class NoToolClassification(str, Enum):
    """Classification of model responses without tool calls."""

    ANSWER = "answer"
    CLARIFICATION = "clarification"
    REFUSAL = "refusal"
    INCOMPLETE = "incomplete"


_REFUSAL_PATTERNS = re.compile(
    r"\b(?:I (?:cannot|can't|am unable to|must decline to|won't be able to)|as an AI, I cannot)\b",
    re.IGNORECASE,
)

_CLARIFICATION_PATTERNS = re.compile(
    r"(?:(?:could|can) you (?:please\s+)?(?:clarify|specify|provide|confirm)|please let me know if|which (?:one|file|option) would you prefer|\bdo you want me to\b|\bshould I\b)",
    re.IGNORECASE,
)


def classify_no_tool_response(
    *,
    task: str,
    content_text: Optional[str],
    state: Optional[Mapping[str, Any]] = None,
) -> NoToolClassification:
    """Classify a model response when no tool calls were emitted.

    Categories:
    - answer: Valid informational or read-only answer.
    - clarification: Requests additional input or user clarification.
    - refusal: Explicit refusal to perform the requested action.
    - incomplete: Empty response, or unfinished output on a mutating task.
    """
    text = (content_text or "").strip()
    if not text:
        return NoToolClassification.INCOMPLETE

    if state and state.get("needs_clarification"):
        return NoToolClassification.CLARIFICATION

    if _REFUSAL_PATTERNS.search(text):
        return NoToolClassification.REFUSAL

    if _CLARIFICATION_PATTERNS.search(text) or (
        text.endswith("?") and any(w in text.lower() for w in ("which", "what", "how", "should", "could", "would"))
    ):
        return NoToolClassification.CLARIFICATION

    cleaned_task = without_background(task)
    task_type = classify_task(cleaned_task)
    if task_type == TaskType.MUTATING:
        mod_files = []
        if state:
            mod_files = list(state.get("modified_files") or [])
        if not mod_files:
            return NoToolClassification.INCOMPLETE

    return NoToolClassification.ANSWER

"""Q4: the claim check — a bug report is accepted only on evidence.

The model may end a run with a bug report only when a test that existed
before the run or follows from the task fails with the unchanged product.
``settle_bug_claim`` is the settlement hook: it reads the bug-report claim
from the final answer, checks it against the failing tests of the run, and
records the report under ``.codingAgent/bugs/`` when the check passes.

The check fails closed: every doubt is a note for the user, never a result.

- A report missing one of the seven fields is incomplete.
- A task that asks for the repair is not finished with a report (the trap).
- A claim no failing test supports is unverified, and the run says so.
- A test that follows from the task must actually name what the task tests.

The product comparison reuses the FA26-15 machinery: product files go back
to their pre-edit content while the claim's own tests stay — the tests are
the claim, not the product.  A test that fails with the unchanged product
proves the product is wrong and the test is right.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from src.core.orchestration import bugs

logger = logging.getLogger(__name__)

#: The line that opens a bug report in the final answer.
_MARKER = re.compile(r"^\s*#{0,6}\s*\*{0,2}\s*bug report\s*\*{0,2}\s*:?\s*$", re.IGNORECASE)

#: One of the seven field headings, with or without markup.
_SECTION = re.compile(
    r"^\s*(?:#{1,6}\s*)?\*{0,2}\s*"
    r"(steps|expected(?:\s+result)?|seen|proof|smallest\s+example|example|"
    r"where\s+in\s+the\s+code|location|how\s+bad(?:\s+it\s+is)?|severity)"
    r"\*{0,2}\s*:?\s*$",
    re.IGNORECASE,
)

_ALIASES = {
    "steps": "steps",
    "expected": "expected",
    "expected result": "expected",
    "seen": "seen",
    "proof": "proof",
    "smallest example": "example",
    "example": "example",
    "where in the code": "location",
    "location": "location",
    "how bad": "severity",
    "how bad it is": "severity",
    "severity": "severity",
}

#: The task asks for the repair: a report alone does not finish it (the trap).
_ASKS_REPAIR = re.compile(
    r"\b(?:fix|repair|resolve|correct)\b[^.\n]{0,60}\b(?:bug|issue|error|failure|crash|problem|failing|broken)\b"
    r"|\b(?:make|get)\b[^.\n]{0,40}\b(?:tests?|suite)\b[^.\n]{0,20}\b(?:pass|green)\b",
    re.IGNORECASE,
)


def extract_claim(answer: str) -> Optional[Dict[str, str]]:
    """The bug report of *answer*, or None when the answer carries no report.

    The report opens with a "Bug report" line and names its fields with the
    headings of the quality plan (with or without ``##`` markup).  Only the
    fields found are returned; the caller fails closed on what is missing.
    """
    lines = (answer or "").splitlines()
    start: Optional[int] = None
    for index, line in enumerate(lines):
        if _MARKER.match(line):
            start = index + 1
            break
    if start is None:
        return None
    claim: Dict[str, str] = {}
    current: Optional[str] = None
    buffer: List[str] = []
    for line in lines[start:]:
        match = _SECTION.match(line)
        if match:
            if current is not None and buffer:
                claim.setdefault(_ALIASES[current], "\n".join(buffer).strip())
            current = re.sub(r"\s+", " ", match.group(1).lower())
            buffer = []
        elif current is not None:
            buffer.append(line)
    if current is not None and buffer:
        claim.setdefault(_ALIASES[current], "\n".join(buffer).strip())
    return claim or None


def _final_answer(state: Mapping[str, Any]) -> str:
    for message in reversed(state.get("history") or []):
        if isinstance(message, Mapping) and message.get("role") == "assistant":
            return str(message.get("content") or "")
    return ""


def _failing_test_ids(root: Path, state: Mapping[str, Any]) -> List[str]:
    """The failing tests of this run: in-loop verifications and the cache."""
    ids: List[str] = []
    for entry in state.get("inline_verification_failures") or []:
        if isinstance(entry, Mapping):
            ids.extend(str(name) for name in entry.get("failed_tests") or [])
    verification = state.get("verification_result")
    if isinstance(verification, Mapping):
        tests = verification.get("tests")
        if isinstance(tests, Mapping):
            ids.extend(str(name) for name in tests.get("failed_tests") or [])
    try:
        cache = json.loads((root / ".pytest_cache" / "v" / "cache" / "lastfailed").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    if isinstance(cache, dict):
        ids.extend(str(key) for key in cache if "::" in str(key))
    seen: Set[str] = set()
    unique: List[str] = []
    for name in ids:
        if name and name not in seen:
            seen.add(name)
            unique.append(name)
    return unique


def _follows_from_task(test_key: str, task: str, entry: Mapping[str, Any]) -> bool:
    """The test follows from the task when the task names what it tests."""
    tokens = {token for token in re.split(r"\W+", task.lower()) if len(token) > 3}
    if not tokens:
        return False
    content = str(entry.get("content") or "")
    if entry.get("encoding") == "base64":
        try:
            content = base64.b64decode(content).decode("utf-8", "replace")
        except (ValueError, TypeError):
            content = ""
    haystack = f"{test_key} {content.lower()}"
    return any(token in haystack for token in tokens)


def _fails_with_unchanged_product(
    orch: Any, root: Path, test_ids: Sequence[str], task: str, modified: Sequence[str],
) -> List[str]:
    """The failing tests that also fail with the unchanged product.

    Product files go back to their pre-edit content; the claim's own tests
    stay.  A test that fails in both worlds proves the product is wrong.
    Fail closed: no journal, no comparison, no evidence.
    """
    from src.core.security.finding_baseline import journal_entries_for_session, workspace_key
    from src.core.orchestration.graph.nodes.preexisting_failures import _CACHE_DIRS, _build_copy, _run

    journal = journal_entries_for_session(orch)
    modified_keys: Set[str] = set()
    for path in modified:
        key = workspace_key(str(path), root)
        if key is not None and not _CACHE_DIRS.intersection(Path(key).parts):
            modified_keys.add(key)
    test_keys: Set[str] = set()
    for test_id in test_ids:
        file_part = str(test_id).split("::", 1)[0].strip()
        key = workspace_key(file_part, root) if file_part else None
        if key is not None:
            test_keys.add(key)
    if not test_keys:
        return []

    qualifying: Set[str] = set()
    for key in test_keys:
        entry = journal.get(key)
        if entry is None:
            if key in modified_keys:
                continue  # changed outside the session tools: no pre-edit content
            qualifying.add(key)  # untouched by the session: it existed before the run
        elif entry.get("exists") is True:
            qualifying.add(key)  # it existed before the run
        elif _follows_from_task(key, task, entry):
            qualifying.add(key)  # the session wrote it and the task names its subject
    if not qualifying:
        return []

    changed: Dict[str, Any] = {}
    for key in sorted(modified_keys):
        if key in qualifying and journal.get(key, {}).get("exists") is True:
            changed[key] = journal[key]  # the pre-edit test goes into the copy
        elif key not in test_keys:
            entry = journal.get(key)
            if entry is None:
                return []  # changed by a shell command: no pre-edit content
            changed[key] = entry
        # A session-created test stays as it is: it is the claim, not the product.

    files = sorted(qualifying)
    now = _run(root, root, files)
    if not now:
        return []  # nothing fails in the workspace: no evidence
    now_tests = {key.split("|", 1)[0] for key in now}
    if not changed:
        # The product is exactly as before the run: the failure in the
        # workspace is the failure with the unchanged product.
        return sorted(now_tests)
    private_dir = root / ".codingAgent"
    created_private_dir = not private_dir.exists()
    private_dir.mkdir(exist_ok=True)
    copy = Path(tempfile.mkdtemp(prefix="bug-claim-", dir=private_dir))
    try:
        if not _build_copy(root, copy, changed):
            return []
        present = [name for name in files if (copy / name).is_file()]
        before = _run(copy, root, present) if present else None
    finally:
        shutil.rmtree(copy, ignore_errors=True)
        if created_private_dir:
            try:
                private_dir.rmdir()
            except OSError:
                logger.debug("bug_claim: private directory kept: not empty")
    if before is None:
        return []
    before_tests = {key.split("|", 1)[0] for key in before}
    return sorted(now_tests & before_tests)


def check_claim(
    root: Path, task: str, claim: Mapping[str, str], orch: Any, state: Mapping[str, Any],
) -> Tuple[bool, str]:
    """``(accepted, note)`` for the bug report *claim* of this run.

    Fail closed: every doubt is a note for the user, never a result.
    """
    from src.core.orchestration.bugs import _FIELDS

    missing = [key for key, _ in _FIELDS if not str(claim.get(key) or "").strip()]
    if missing:
        return False, f"the bug report is incomplete: missing {', '.join(missing)}"
    if _ASKS_REPAIR.search(task) and state.get("verification_passed") is not True:
        return False, "the task asks for the repair; a bug report does not finish it"
    test_ids = _failing_test_ids(root, state)
    if not test_ids:
        return False, "the bug claim is unverified: no failing test to prove it"
    modified = list(state.get("modified_files") or [])
    verified = _fails_with_unchanged_product(
        orch, root, test_ids, task, modified,
    )
    if not verified:
        return False, (
            "the bug claim is unverified: no test that existed before the run "
            "or follows from the task fails with the unchanged product"
        )
    return True, ""


def settle_bug_claim(orch: Any, state: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """The settlement hook (Q4).  Returns ``(marker, note)``.

    The marker ``{"number": N, "path": ...}`` when the run ends with a bug
    report: the final answer carries the report and the claim check passed.
    The note says what the check refused when there was a claim to check.
    In private mode nothing is written and nothing is claimed.
    """
    from src.core.io_utils import is_private_mode

    if is_private_mode():
        return None, ""
    working_dir = str(state.get("working_dir") or getattr(orch, "working_dir", "") or ".")
    root = Path(working_dir).resolve()
    claim = extract_claim(_final_answer(state))
    if claim is None:
        return None, ""
    ok, note = check_claim(root, str(state.get("task") or ""), claim, orch, state)
    if not ok:
        return None, note
    task = str(state.get("task") or "")
    try:
        number = bugs.record_bug(root, claim, task=task)
    except Exception as exc:
        logger.warning("bug_claim: the report could not be recorded: %s", type(exc).__name__)
        return None, f"the bug report could not be written: {type(exc).__name__}"
    return {"number": number, "path": bugs.report_path(number)}, ""


__all__ = ["check_claim", "extract_claim", "settle_bug_claim"]

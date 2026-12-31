"""S9: the enforcement of the rules of a project — the steps, the import, the proposal.

The other half of ``rules``: how a sentence becomes a check with one call to
the model (``propose_rule``), how ``AGENTS.md`` and the like are counted and
taken over only after a yes with a hash of the file (``found_rules``,
``import_rules``, ``pending_rules``), and how the enforced rules become the
``rules`` step of ``quality_steps`` (``rule_steps``): an open one ends as
**Not finished**, and a run with a broken rule never says "done".
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.security.change_review.rules import (
    ADVICE,
    COMMAND_PASSES,
    ENFORCED_KINDS,
    NEVER_CHANGE,
    NEW_ADDRESS_NEEDS_TEST,
    NO_NEW_PACKAGE,
    NO_NEW_TEXT,
    SIZE,
    _entry,
    _path_matches,
    _stored_rules,
    has_exception,
    rules_of,
    shown_line,
    validate_check,
)

logger = logging.getLogger(__name__)

#: The instruction files whose rules can be taken over after a yes.
_RULE_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".clinerules")

_RULE_LINE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.+)$")
_RULE_WORDS = re.compile(
    r"\b(never|must|always|don'?t|do not|no\b|avoid|forbidden|require[sd]?|at most|only|should not|shall not)\b",
    re.IGNORECASE,
)
_PERMISSIVE = re.compile(
    r"\b(may|might|can|could|feel free|consider|prefer|it is fine|it'?s ok|it is ok|good to|welcome to)\b",
    re.IGNORECASE,
)
_NEVER_CHANGE_RE = re.compile(
    r"\b(never|don'?t|do not|must not|no)\b[^.\n]{0,60}\b(change[sd]?|modif\w*|edit\w*|touch\w*|delet\w*|writ\w*|alter\w*)\b",
    re.IGNORECASE,
)
_NO_NEW_PACKAGE_RE = re.compile(
    r"\bno new (?:packages?|dependencies?|libraries?)\b"
    r"|\b(?:without|before)\b[^.\n]{0,30}\basking\b[^.\n]{0,40}\b(?:package|dependenc|librar)"
    r"|\bdon'?t add\b[^.\n]{0,40}\b(?:package|dependenc)",
    re.IGNORECASE,
)
_COMMAND_PASSES_RE = re.compile(
    r"\b(?:run|runs?|running|execute|pass(?:es)?|passed|green)\b[^.\n]{0,60}\bbefore\b[^.\n]{0,30}\b(?:done|finish\w*|complete|the end)\b"
    r"|\bmust pass\b[^.\n]{0,40}\bbefore\b"
    r"|\bbefore\b[^.\n]{0,30}\b(?:done|finish\w*)\b[^.\n]{0,50}\b(?:run|pass\w*|green)\b",
    re.IGNORECASE,
)
_NO_NEW_TEXT_RE = re.compile(
    r"\bno\b[^.\n]{0,40}\bin new\b"
    r"|\bnot allowed in\b"
    r"|\bnever (?:use|write|add|include|contain)\b"
    r"|\bforbidden\b"
    r"|\bavoid\b[^.\n]{0,40}\bin\b",
    re.IGNORECASE,
)
_NEW_ADDRESS_RE = re.compile(
    r"\b(?:new|added|every|each)\b[^.\n]{0,50}\b(?:address|url|endpoint|route|api path)\b[^.\n]{0,50}\btest"
    r"|\b(?:address|endpoint|route)\b[^.\n]{0,40}\bneeds? a test\b",
    re.IGNORECASE,
)
_SIZE_RE = re.compile(
    r"\b(?:at most|maximum|no more than|longer than|more than|over)\b[^.\n]{0,30}\d+\b[^.\n]{0,25}\b(?:lines?|loc)\b"
    r"|\bmost lines\b"
    r"|\b\w+ (?:files?|functions?)\b[^.\n]{0,30}\b(?:at most|maximum|longer|over)\b[^.\n]{0,20}\d+",
    re.IGNORECASE,
)
_INSTALL_RE = re.compile(
    r"\b(?:pip\d?\s+install|npm\s+(?:install|i|add)|yarn\s+(?:add|install)|pnpm\s+(?:add|install)|cargo\s+add|go\s+get|gem\s+install|dotnet\s+add\s+package|nuget\s+install|poetry\s+add|uv\s+(?:add|pip\s+install))\b",
    re.IGNORECASE,
)
_ADDRESS_IN_LINE = re.compile(
    r"https?://[^\s'\"()<>]+|@(?:app|router|bp|blueprint)\.(?:route|get|post|put|delete|patch)\(\s*[\"']([^\"']+)[\"']"
    r"|@\w+\.(?:route|get|post|put|delete|patch)\(\s*[\"']([^\"']+)[\"']"
)
_MANIFESTS = ("pyproject.toml", "requirements.txt", "requirements.in", "package.json", "Cargo.toml", "go.mod", "Gemfile", "pom.xml", "build.gradle", "build.gradle.kts")
_DEP_LINE = re.compile(r"^\s*[\"']?[A-Za-z0-9_.\-]{2,}([=<>~!@^ ]|$)")
_PY_DEF = re.compile(r"^(\s*)(?:async\s+def|def|class)\s+(\w+)")
_JS_DEF = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)|^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\(")

# ---------------------------------------------------------------------------
# A sentence becomes a check with one call to the model.
# ---------------------------------------------------------------------------


async def _ask_once(orchestrator: Any, prompt: str) -> str:
    """One call to the model; ``""`` when no model is set or the call fails.
    The failure of the call never takes the run with it."""
    try:
        from src.core.inference import llm_manager
        from src.core.orchestration.graph.nodes.frontier_messages import _extract_content_text
        from src.core.orchestration.task_receipt import await_with_cancel

        context = llm_manager.get_active_runtime_context() or {}
        model = context.get("model")
        if not model:
            return ""
        response = await await_with_cancel(
            llm_manager.call_model(
                messages=[{"role": "user", "content": prompt}],
                provider=context.get("provider"),
                model=model,
                max_tokens=400,
                timeout=60,
            ),
            timeout=60,
            cancel_event=getattr(orchestrator, "cancel_event", None),
        )
        if isinstance(response, Mapping) and response.get("ok") is False:
            return ""
        return str(_extract_content_text(response) or "").strip()
    except Exception as exc:
        logger.warning("rules: no model call for a rule: %s", type(exc).__name__)
        return ""


_PROPOSE_PROMPT = (
    "Fit this project rule to one kind and write its check as JSON.\n"
    "Kinds: never_change {\"paths\": [\"folder/\"]}; no_new_package {}; "
    "command_passes {\"command\": \"...\"}; no_new_text {\"pattern\": \"...\"}; "
    "new_address_needs_test {}; size {\"max_file_lines\": 200, \"max_function_lines\": 50}; "
    "advice {} (when nothing fits).\n"
    'Answer with one JSON object: {"kind": "...", "check": {...}}. Nothing else.\n'
    "Rule: {sentence}"
)


def _parse_proposal(raw: str, sentence: str) -> Dict[str, Any]:
    """The answer of the model as a proposal.  What cannot be read or does not
    fit stays advice — nothing is forced into a kind."""
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text.strip())
    proposal: Any = None
    try:
        import json as _json

        proposal = _json.loads(text)
    except ValueError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                import json as _json

                proposal = _json.loads(match.group(0))
            except ValueError:
                proposal = None
    kind = str(proposal.get("kind") or ADVICE) if isinstance(proposal, dict) else ADVICE
    if kind not in ENFORCED_KINDS and kind != ADVICE:
        kind = ADVICE
    check = proposal.get("check") if isinstance(proposal, dict) and isinstance(proposal.get("check"), dict) else {}
    if kind != ADVICE and validate_check(kind, check):
        kind = ADVICE  # a check that does not hold is not an enforced kind
    return {"text": sentence, "kind": kind, "check": check, "enforced": kind in ENFORCED_KINDS, "shown": shown_line({"text": sentence, "kind": kind, "check": check})}


async def propose_rule(orchestrator: Any, sentence: str) -> Dict[str, Any]:
    """One call to the model turns the sentence into a kind and a check.  The
    result carries the line the user sees before the rule counts
    (``shown``); nothing is stored until the user says yes."""
    text = str(sentence or "").strip()[:400]
    if not text:
        return {"text": "", "kind": ADVICE, "check": {}, "enforced": False, "shown": "A rule is a sentence."}
    raw = await _ask_once(orchestrator, _PROPOSE_PROMPT.replace("{sentence}", text))
    return _parse_proposal(raw, text)


# ---------------------------------------------------------------------------
# AGENTS.md and the like — only after a yes, with a hash of the file.
# ---------------------------------------------------------------------------


def fit_kind(sentence: str) -> str:
    """The kind a sentence fits, without a model.  A permissive sentence is
    advice — a rule can only forbid more, never allow.  What fits nothing
    stays advice; nothing is forced into a kind."""
    text = str(sentence or "").strip()
    if not text or _PERMISSIVE.search(text):
        return ADVICE
    for pattern, kind in (
        (_NEVER_CHANGE_RE, NEVER_CHANGE),
        (_NO_NEW_PACKAGE_RE, NO_NEW_PACKAGE),
        (_COMMAND_PASSES_RE, COMMAND_PASSES),
        (_NO_NEW_TEXT_RE, NO_NEW_TEXT),
        (_NEW_ADDRESS_RE, NEW_ADDRESS_NEEDS_TEST),
        (_SIZE_RE, SIZE),
    ):
        if pattern.search(text):
            return kind
    return ADVICE


def _quoted(text: str) -> List[str]:
    found = re.findall(r"`([^`]+)`", text)
    found += re.findall(r'"([^"]+)"', text)
    found += re.findall(r"'([^']+)'", text)
    return [one.strip() for one in found if one.strip()]


def _looks_like_path(token: str) -> bool:
    return ("/" in token or "." in token or token.endswith(("/", "\\"))) and " " not in token


def _looks_like_command(token: str) -> bool:
    return " " in token.strip() and not _looks_like_path(token)


def _check_for(kind: str, sentence: str) -> Dict[str, Any]:
    quoted = _quoted(sentence)
    if kind == NEVER_CHANGE:
        paths = [one for one in quoted if _looks_like_path(one)]
        return {"paths": paths[:10]} if paths else {}
    if kind == COMMAND_PASSES:
        commands = [one for one in quoted if _looks_like_command(one)]
        return {"command": commands[0]} if commands else {}
    if kind == NO_NEW_TEXT:
        return {"pattern": re.escape(quoted[0])} if quoted else {}
    return {}


def _classify(sentence: str) -> Dict[str, Any]:
    """A sentence that names no path, text or command cannot be checked: it is
    advice.  As a broken rule it would refuse each edit of the project."""
    kind = fit_kind(sentence)
    check = _check_for(kind, sentence)
    if validate_check(kind, check):
        kind, check = ADVICE, {}
    return {"text": sentence.strip()[:400], "kind": kind, "check": check}


def _parse_rule_lines(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for line in str(text or "").splitlines():
        match = _RULE_LINE.match(line)
        candidate = match.group(1) if match else (line.strip() if _RULE_WORDS.search(line) and len(line.strip()) <= 300 else "")
        if candidate:
            out.append(_classify(candidate))
    return out


def _file_hash(text: str) -> str:
    return hashlib.sha256("\n".join(line.rstrip() for line in text.splitlines()).encode("utf-8")).hexdigest()


def _found_in_file(root: Any, name: str) -> Optional[Dict[str, Any]]:
    path = Path(str(root or ".")) / name
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None
    if not text.strip():
        return None
    rules = _parse_rule_lines(text)
    if not rules:
        return None
    return {"file": name, "hash": _file_hash(text), "rules": rules}


def found_rules(root: Any) -> Optional[Dict[str, Any]]:
    """The rules the instruction files of the project hold, with the hash of
    each file.  ``enforceable`` counts the ones that fit a kind."""
    found = [one for one in (_found_in_file(root, name) for name in _RULE_FILES) if one is not None]
    if not found:
        return None
    rules: List[Dict[str, Any]] = []
    for one in found:
        rules += [dict(rule, file=one["file"]) for rule in one["rules"]]
    return {
        "file": "+".join(one["file"] for one in found),
        "hashes": {one["file"]: one["hash"] for one in found},
        "rules": rules,
        "enforceable": sum(1 for rule in rules if rule["kind"] in ENFORCED_KINDS),
    }


def import_prompt(found: Optional[Dict[str, Any]]) -> str:
    if found is None:
        return "No rules found in the project files."
    return f"Found {len(found['rules'])} rules, {found['enforceable']} can be enforced. Take them over?"


def import_rules(root: Any, accept: bool = True, commands: Sequence[str] = ()) -> Dict[str, Any]:
    """The rules of the instruction files count only after a yes, with the
    hash of the file.  A rule whose text is already stored is not stored
    twice; import adds, it never removes — a file in the project cannot
    take away what the user stored.  A command needs its own yes: a rule with
    a command that is not in *commands* (whole, as shown) comes in as advice."""
    found = found_rules(root)
    prompt = import_prompt(found)
    if found is None or not accept:
        return {"imported": 0, "prompt": prompt, "enforceable": found["enforceable"] if found else 0}
    from src.core.security.change_review import profiles
    from src.core.user_prefs import update_prefs

    have = {str(one.get("text") or "") for one in rules_of(root)}
    fresh = [
        {**rule, "kind": ADVICE, "check": {}}
        if rule["kind"] == COMMAND_PASSES and str(rule["check"].get("command")) not in commands else rule
        for rule in found["rules"] if str(rule.get("text") or "") not in have
    ]

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(profiles._entry_from_data(data, root))
        stored = _stored_rules(entry)
        seen = {str(one.get("text") or "") for one in stored}
        for rule in fresh:
            text = str(rule.get("text") or "")
            if text in seen:
                continue
            stored.append(
                {
                    "text": text,
                    "kind": rule.get("kind") or ADVICE,
                    "check": rule.get("check") if isinstance(rule.get("check"), dict) else {},
                    "source": str(rule.get("file") or "")[:100],
                    "added": date.today().isoformat(),
                }
            )
            seen.add(text)
        entry["rules"] = stored
        raw_files = entry.get("rule_files")
        files: Dict[str, Any] = raw_files if isinstance(raw_files, dict) else {}
        files.update(found["hashes"])
        entry["rule_files"] = files
        profiles._put_entry_in_data(data, root, entry)
        return data

    update_prefs(_apply, strict=True)
    return {"imported": len(fresh), "prompt": prompt, "enforceable": found["enforceable"]}


def pending_rules(root: Any) -> List[Dict[str, Any]]:
    """What the instruction files hold that was never taken over.  When a
    file changes, only what is new is shown — the rules already stored stay."""
    found = found_rules(root)
    if found is None:
        return []
    entry = _entry(root)
    raw_files = entry.get("rule_files")
    stored_hashes: Dict[str, Any] = raw_files if isinstance(raw_files, dict) else {}
    stored = {str(one.get("text") or "") for one in _stored_rules(entry)}
    out: List[Dict[str, Any]] = []
    for name, digest in found["hashes"].items():
        if stored_hashes.get(name) == digest:
            continue  # the file has not changed since it was taken over
        fresh = [rule for rule in found["rules"] if rule.get("file") == name and str(rule.get("text") or "") not in stored]
        if fresh:
            out.append({"file": name, "hash": digest, "rules": fresh})
    return out


# ---------------------------------------------------------------------------
# The steps in quality_steps — an open rule ends as Not finished.
# ---------------------------------------------------------------------------


def _open_for(rule: Mapping[str, Any], orchestrator: Any, history: Sequence[Mapping[str, Any]], root: Path) -> List[str]:
    kind = str(rule.get("kind") or ADVICE)
    text = str(rule.get("text") or "")
    if kind == ADVICE:
        return []
    check_raw = rule.get("check")
    check: Dict[str, Any] = check_raw if isinstance(check_raw, dict) else {}
    broken = validate_check(kind, check)
    if broken:
        return [f'Rule "{text}" is broken: {broken}. Fix it or remove it — a run with a broken rule is not finished.']
    from src.core.orchestration.graph.untried_conditions import files_of_the_run

    changed = files_of_the_run(orchestrator)
    if kind == NEVER_CHANGE:
        hit = [name for name, _before in changed if _path_matches(name, check.get("paths"))]
        return [f'Refused after the fact: "{text}" — {", ".join(hit[:5])} changed in this run (the shell, a rename or a formatter change files too).'] if hit else []
    if kind == NO_NEW_PACKAGE:
        found = _new_packages(changed, root, history)
        return [f'Rule "{text}" — this run added: {", ".join(found[:5])}. Ask the user, or take the exception for this task.'] if found else []
    if kind == COMMAND_PASSES:
        command = str(check.get("command") or "").strip()
        ran = _passed_since_the_last_edit(command, history)
        return [] if ran else [f'Rule "{text}" — "{command}" must pass before the run ends. Run it now.']
    if kind == NO_NEW_TEXT:
        pattern = re.compile(str(check.get("pattern")))
        found_text = _added_text_hit(changed, root, pattern)
        return [f'Rule "{text}" — found in new lines: {found_text}.'] if found_text else []
    if kind == NEW_ADDRESS_NEEDS_TEST:
        return _addresses_needing_tests(changed, root)
    if kind == SIZE:
        return _size_violations(changed, root, check)
    return []


def _passed_since_the_last_edit(command: str, history: Sequence[Mapping[str, Any]]) -> bool:
    """Whether exactly this command ran with success after the last edit.  It
    may stand behind a ``cd``, but not inside of an ``echo`` or before ``|| true``."""
    from src.core.orchestration.graph.quality_steps import _EDITS, _SHELLS, _tool_calls

    wanted = " ".join(command.split()).casefold()
    ran = False
    for name, arguments, reply in _tool_calls(history):
        if name in _EDITS:
            ran = False
        elif name in _SHELLS and wanted:
            inner = reply.get("result")
            result = inner if isinstance(inner, Mapping) else reply
            said = " ".join(str(arguments.get("command") or "").split()).casefold()
            said = re.sub(r"^cd [^&|;]+ && ", "", said)
            if said == wanted or said.startswith(wanted + " && "):
                ran = reply.get("ok") is not False and result.get("returncode") == 0
    return ran


def _new_packages(changed: List[Tuple[str, Optional[str]]], root: Path, history: Sequence[Mapping[str, Any]]) -> List[str]:
    from src.core.orchestration.graph.quality_steps import _SHELLS, _tool_calls
    from src.core.orchestration.graph.untried_conditions import added_lines

    found: List[str] = []
    for name, before in changed:
        if Path(name).name not in _MANIFESTS:
            continue
        path = root / name
        try:
            after = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        numbers = added_lines(before or "", after)
        lines = after.splitlines()
        for number in sorted(numbers):
            line = lines[number - 1] if 0 < number <= len(lines) else ""
            stripped = line.strip()
            if stripped and not stripped.startswith(("#", "//", "[")) and _DEP_LINE.match(stripped):
                found.append(f"{name}:{number}")
    for name, arguments, _reply in _tool_calls(history):
        if name in _SHELLS:
            command = str(arguments.get("command") or "")
            match = _INSTALL_RE.search(command)
            if match:
                rest = re.split(r"[;&|\n]", command[match.end():])[0]
                named = _named_packages(rest.split())
                if named:  # without a name it installs what the project has already
                    found.append(f"{named[0]} (via {match.group(0).strip()})")
    return found


def _named_packages(words: Sequence[str]) -> List[str]:
    named: List[str] = []
    skip = False
    for word in words:
        if skip:
            skip = False
        elif word in ("-r", "--requirement", "-c", "--constraint", "-e", "--editable", "--prefix", "--index-url", "-i"):
            skip = True
        elif not word.startswith("-") and word not in (".", "./") and not word.startswith(".["):
            named.append(word)
    return named


def _added_text_hit(changed: List[Tuple[str, Optional[str]]], root: Path, pattern: "re.Pattern[str]") -> str:
    from src.core.orchestration.graph.untried_conditions import added_lines, is_source

    for name, before in changed:
        if not is_source(name):
            continue
        path = root / name
        try:
            after = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        numbers = added_lines(before or "", after)
        lines = after.splitlines()
        for number in sorted(numbers):
            line = lines[number - 1] if 0 < number <= len(lines) else ""
            if pattern.search(line):
                return f"{name}:{number} ({line.strip()[:80]})"
    return ""


def _addresses_needing_tests(changed: List[Tuple[str, Optional[str]]], root: Path) -> List[str]:
    from src.core.orchestration.graph.untried_conditions import added_lines, is_source, is_test

    found: List[Tuple[str, str]] = []
    for name, before in changed:
        if not is_source(name):
            continue
        path = root / name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        new = added_lines(before or "", text)
        for match in _ADDRESS_IN_LINE.finditer(text):
            if text.count("\n", 0, match.start()) + 1 not in new:
                continue  # it was there before the run
            address = next((group for group in match.groups() if group), match.group(0))
            if address:
                found.append((name, address))
    if not found:
        return []
    test_text = ""
    try:
        for path in sorted(root.rglob("*"))[:400]:
            if path.is_file() and is_test(str(path.relative_to(root)).replace("\\", "/")):
                test_text += path.read_text(encoding="utf-8", errors="replace") + "\n"
    except OSError:
        pass
    return [f'{name} adds "{address}" and no test names it' for name, address in found if address not in test_text]


def _size_violations(changed: List[Tuple[str, Optional[str]]], root: Path, check: Mapping[str, Any]) -> List[str]:
    from src.core.orchestration.graph.untried_conditions import added_lines, is_source

    raw_file = check.get("max_file_lines")
    file_limit = raw_file if isinstance(raw_file, int) else 200
    raw_function = check.get("max_function_lines")
    function_limit = raw_function if isinstance(raw_function, int) else 50
    opened: List[str] = []
    for name, before in changed:
        if not is_source(name):
            continue
        path = root / name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        if before is None and len(lines) > file_limit:
            opened.append(f"{name} is new with {len(lines)} lines (at most {file_limit})")
            continue
        opened += _function_sizes(name, lines, function_limit, added_lines(before or "", text))
    return opened


def _function_sizes(name: str, lines: List[str], limit: int, new: Any) -> List[str]:
    """Only a function whose first line is new: an old long one is not the work of this run."""
    out: List[str] = []
    stack: List[Tuple[int, str, int]] = []
    for index, line in enumerate(lines):
        match = _PY_DEF.match(line)
        if match:
            indent = len(line) - len(line.lstrip())
            label = match.group(2)
        else:
            match = _JS_DEF.match(line)
            if not match:
                continue
            indent = len(line) - len(line.lstrip())
            label = next((one for one in match.groups() if one), "")
        if not label:
            continue
        while stack and stack[-1][0] >= indent:
            _start, previous, begin = stack.pop()
            if index - begin > limit and begin + 1 in new:
                out.append(f"{name}: function {previous} is {index - begin} lines (at most {limit})")
        stack.append((indent, label, index))
    for _indent, label, begin in stack:
        if len(lines) - begin > limit and begin + 1 in new:
            out.append(f"{name}: function {label} is {len(lines) - begin} lines (at most {limit})")
    return out


def open_rule_requests(orchestrator: Any, history: Sequence[Mapping[str, Any]], task: str = "") -> List[str]:
    """Every enforced rule that is still open, in one line each.  A rule that
    cannot be looked at is broken, not silent: a run with it is never
    finished.  The user's exception for this task closes the rule."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    task_key = str(getattr(orchestrator, "_current_task_id", "") or "")
    opened: List[str] = []
    for rule in rules_of(root):
        text = str(rule.get("text") or "")
        if task_key and has_exception(root, text, task_key):
            continue
        try:
            opened += _open_for(rule, orchestrator, history, root)
        except Exception as exc:  # a rule that cannot be looked at is open
            logger.warning("rules: rule %r could not be checked: %s", text[:60], exc)
            opened.append(f'Rule "{text}" could not be checked ({type(exc).__name__}). Fix or remove it.')
    return opened


def rule_steps(orchestrator: Any, history: Sequence[Mapping[str, Any]], task: str = "") -> Optional[str]:
    """The ``rules`` step of ``quality_steps``: the open rules as one request,
    or ``None`` when every enforced rule is satisfied.  This never raises."""
    try:
        opened = open_rule_requests(orchestrator, history, task)
    except Exception as exc:
        logger.warning("rules: the rules could not be looked at: %s", exc)
        opened = ["The rules of this project could not be checked. The run is not finished until they are."]
    if not opened:
        return None
    return "The rules of this project are open:\n" + "\n".join(f"- {one}" for one in opened)




__all__ = [
    "fit_kind",
    "found_rules",
    "import_prompt",
    "import_rules",
    "open_rule_requests",
    "pending_rules",
    "propose_rule",
    "rule_steps",
]
